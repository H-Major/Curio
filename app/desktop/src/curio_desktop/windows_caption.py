"""Share the caption between WebView2, a native drag area and the DWM buttons."""

import ctypes as ct
from contextlib import suppress
from ctypes import wintypes as wt

WM_NCCALCSIZE = 0x83
WM_NCHITTEST = 0x84
WM_NCMOUSELEAVE = 0x2A2
WM_NCDESTROY = 0x82
WM_DPICHANGED = 0x2E0
HTCLIENT, HTCAPTION, HTTOP, HTTOPLEFT, HTTOPRIGHT = 1, 2, 12, 13, 14
CAPTION_HEIGHT = 36
# Three system buttons and a drag target even when the tab list is full.
CAPTION_WIDTH = 200
RESIZE_EDGE = 4
SWP_FRAMECHANGED = 0x20
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35


def caption_hit(
    x: int, y: int, width: int, scale: float, maximized: bool
) -> int | None:
    """Pick a client-area target after DWM has handled its own buttons."""
    edge = round(RESIZE_EDGE * scale)
    if not maximized and y < edge:
        if x < edge:
            return HTTOPLEFT
        if x >= width - edge:
            return HTTOPRIGHT
        return HTTOP
    if 0 <= y < round(CAPTION_HEIGHT * scale) and 0 <= x < width:
        if x >= width - round(CAPTION_WIDTH * scale):
            return HTCAPTION
        # Let WebView2 decide between interactive UI and app-region:drag.
        return HTCLIENT
    return None


def install(form, webview):
    from System.Drawing import Rectangle, Region
    from System.Windows.Forms import SystemInformation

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

    def scale():
        return (user.GetDpiForWindow(hwnd) or 96) / 96

    def clip(*_):
        # A windowed WebView2 has its own HWND. Transparent HTML alone would
        # still cover the DWM buttons and consume their hover/click events.
        bounds = webview.ClientRectangle
        factor = scale()
        width = round(CAPTION_WIDTH * factor)
        height = round(CAPTION_HEIGHT * factor)
        region = Region(bounds)
        region.Exclude(Rectangle(bounds.Width - width, 0, width, height))
        if not user.IsZoomed(hwnd):
            region.Exclude(Rectangle(0, 0, bounds.Width, round(RESIZE_EDGE * factor)))
        # WinForms owns the region and disposes its predecessor.
        webview.Region = region

    def sync_zoom(*_):
        # Device DPI is applied by WebView2 itself. Only page zoom changes
        # the CSS size of the fixed native cutout.
        with suppress(Exception):  # navigating or closing
            zoom = webview.ZoomFactor
            width, height = CAPTION_WIDTH / zoom, CAPTION_HEIGHT / zoom
            webview.ExecuteScriptAsync(
                "(() => {const style = document.documentElement.style;"
                f"style.setProperty('--native-caption-width', '{width:.3f}px');"
                f"style.setProperty('--native-caption-height', '{height:.3f}px');"
                "})()"
            )

    def layout():
        height = round(CAPTION_HEIGHT * scale())
        margins = (ct.c_int * 4)(0, 0, height, 0)
        if dwm.DwmExtendFrameIntoClientArea(hwnd, margins) != 0:
            raise OSError("Cannot extend DWM frame")
        clip()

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
                    area = caption_hit(
                        pt.x, pt.y, bounds.right, scale(), user.IsZoomed(window)
                    )
                    if area is not None:
                        return area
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

    settings = webview.CoreWebView2.Settings
    # A runtime without CSS drag regions keeps the standard title bar.
    settings.IsNonClientRegionSupportEnabled = True
    if not controls.SetWindowSubclass(hwnd, handle, 1, 0):
        settings.IsNonClientRegionSupportEnabled = False
        return None
    try:
        if not reset_frame():
            raise OSError("Cannot update window frame")
        layout()
        webview.Resize += clip
        webview.NavigationCompleted += sync_zoom
        webview.ZoomFactorChanged += sync_zoom
    except Exception:
        controls.RemoveWindowSubclass(hwnd, handle, 1)
        with suppress(Exception):
            webview.Resize -= clip
            webview.NavigationCompleted -= sync_zoom
            webview.ZoomFactorChanged -= sync_zoom
        settings.IsNonClientRegionSupportEnabled = False
        webview.Region = None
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
