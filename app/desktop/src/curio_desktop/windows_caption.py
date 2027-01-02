"""Keep DWM's system buttons and a blank, draggable row above the docked WebView."""

import ctypes as ct
from contextlib import suppress
from ctypes import wintypes as wt

WM_NCCALCSIZE = 0x83
WM_NCHITTEST = 0x84
WM_NCMOUSELEAVE = 0x2A2
WM_NCDESTROY = 0x82
WM_DPICHANGED = 0x2E0
HTCAPTION, HTTOP, HTTOPLEFT, HTTOPRIGHT = 2, 12, 13, 14
CAPTION_HEIGHT = 36
SWP_FRAMECHANGED = 0x20
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35


def install(form):
    from System.Windows.Forms import Padding, SystemInformation

    if SystemInformation.HighContrast:
        return None

    hwnd = wt.HWND(form.Handle.ToInt64())
    user = ct.WinDLL("user32")
    dwm = ct.WinDLL("dwmapi")
    controls = ct.WinDLL("comctl32")
    # Native message parameters and return values are pointer-sized on x64.
    message = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    result = ct.c_ssize_t
    subclass = ct.WINFUNCTYPE(result, *message, ct.c_size_t, ct.c_size_t)
    default = controls.DefSubclassProc
    default.argtypes = message
    default.restype = result
    controls.SetWindowSubclass.argtypes = (wt.HWND, subclass, ct.c_size_t, ct.c_size_t)
    controls.RemoveWindowSubclass.argtypes = (wt.HWND, subclass, ct.c_size_t)
    dwm.DwmDefWindowProc.argtypes = (*message, ct.POINTER(result))
    user.IsZoomed.argtypes = (wt.HWND,)
    user.GetDpiForWindow.argtypes = (wt.HWND,)
    user.ScreenToClient.argtypes = (wt.HWND, ct.POINTER(wt.POINT))
    user.GetClientRect.argtypes = (wt.HWND, ct.POINTER(wt.RECT))

    def layout():
        dpi = user.GetDpiForWindow(hwnd) or 96
        height = round(CAPTION_HEIGHT * dpi / 96)
        margins = (ct.c_int * 4)(0, 0, height, 0)
        if dwm.DwmExtendFrameIntoClientArea(hwnd, margins) != 0:
            raise OSError("Cannot extend DWM frame")
        form.Padding = Padding(0, height, 0, 0)

    original = form.Padding

    @subclass
    def handle(window, msg, wp, lp, identifier, data):
        args = (window, msg, wp, lp)
        if msg == WM_NCCALCSIZE and wp:
            # NCCALCSIZE_PARAMS starts with the proposed RECT. Keep the three
            # standard edges and the off-screen resize margin when maximized.
            rect = wt.RECT.from_address(lp)
            left, top = rect.left, rect.top
            default(*args)
            rect.top = top + (rect.left - left if user.IsZoomed(window) else 0)
            return 0
        if msg == WM_NCHITTEST or msg == WM_NCMOUSELEAVE or 0xA0 <= msg <= 0xAD:
            hit = result()
            if dwm.DwmDefWindowProc(*args, ct.byref(hit)):
                return hit.value
            if msg == WM_NCHITTEST:
                # Screen coordinates can be negative on secondary monitors.
                pt = wt.POINT(ct.c_short(lp).value, ct.c_short(lp >> 16).value)
                bounds = wt.RECT()
                if user.ScreenToClient(window, ct.byref(pt)) and user.GetClientRect(
                    window, ct.byref(bounds)
                ):
                    scale = (user.GetDpiForWindow(window) or 96) / 96
                    if not user.IsZoomed(window) and pt.y < round(6 * scale):
                        if pt.x < round(6 * scale):
                            return HTTOPLEFT
                        if pt.x >= bounds.right - round(6 * scale):
                            return HTTOPRIGHT
                        return HTTOP
                    # Leave the side borders to DefWindowProc.
                    if (
                        pt.y < round(CAPTION_HEIGHT * scale)
                        and 0 <= pt.x < bounds.right
                    ):
                        return HTCAPTION
        if msg == WM_NCDESTROY:
            controls.RemoveWindowSubclass(window, handle, identifier)
        value = default(*args)
        if msg == WM_DPICHANGED:
            # WinForms has applied the suggested bounds. Recompute from logical
            # units instead of compounding rounding on each monitor transition.
            with suppress(Exception):
                layout()
        return value

    def reset_frame():
        # NOMOVE | NOSIZE | NOZORDER | NOACTIVATE
        return user.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED | 0x17)

    if not controls.SetWindowSubclass(hwnd, handle, 1, 0):
        return None
    try:
        layout()
        if not reset_frame():
            raise OSError("Cannot update window frame")
    except Exception:
        controls.RemoveWindowSubclass(hwnd, handle, 1)
        form.Padding = original
        dwm.DwmExtendFrameIntoClientArea(hwnd, (ct.c_int * 4)())
        reset_frame()
        raise
    # WTA_NONCLIENT suppresses the title and icon without losing the taskbar
    # identity, system menu, accessibility name or native caption buttons.
    with suppress(OSError, AttributeError):
        flags = 0x01 | 0x02  # WTNCA_NODRAWCAPTION | WTNCA_NODRAWICON
        options = (wt.DWORD * 2)(flags, flags)
        ct.WinDLL("uxtheme").SetWindowThemeAttribute(
            hwnd, 1, options, ct.sizeof(options)
        )
    # The caller owns the callback until the native window has closed.
    return handle


def set_color(form, rgb):
    from System.Drawing import Color
    from webview.platforms.winforms import DwmSetWindowAttribute

    red, green, blue = bytes.fromhex(rgb)
    form.BackColor = Color.FromArgb(red, green, blue)
    hwnd = form.Handle.ToInt64()
    dark = (299 * red + 587 * green + 114 * blue) < 128000
    DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, int(dark))
    DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, red | green << 8 | blue << 16)
