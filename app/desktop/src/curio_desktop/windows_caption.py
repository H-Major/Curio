"""Paint the Windows caption in the workspace theme and route native window actions."""

import ctypes as ct
from contextlib import suppress
from ctypes import wintypes as wt

WM_WINDOWPOSCHANGING, WM_WINDOWPOSCHANGED = 0x46, 0x47
WM_NCCALCSIZE = 0x83
WM_NCHITTEST = 0x84
WM_NCMOUSEMOVE = 0xA0
WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK = 0xA1, 0xA3
WM_MOUSEMOVE, WM_LBUTTONUP, WM_CAPTURECHANGED = 0x200, 0x202, 0x215
WM_SYSCOMMAND = 0x112
SC_MINIMIZE, SC_MAXIMIZE, SC_CLOSE, SC_RESTORE = 0xF020, 0xF030, 0xF060, 0xF120
WM_NCMOUSELEAVE = 0x2A2
WM_NCDESTROY = 0x82
WM_DPICHANGED = 0x2E0
HTCLIENT, HTCAPTION, HTTOP, HTTOPLEFT, HTTOPRIGHT = 1, 2, 12, 13, 14
HTMINBUTTON, HTMAXBUTTON, HTCLOSE = 8, 9, 20
# From the right edge inwards, shared by painting and WM_NCHITTEST.
BUTTONS = (HTCLOSE, HTMAXBUTTON, HTMINBUTTON)
BUTTON_WIDTH = 46
CAPTION_HEIGHT = 36
# Three system buttons and a drag target even when the tab list is full.
CAPTION_WIDTH = 200
RESIZE_EDGE = 4
SWP_NOSIZE, SWP_NOMOVE, SWP_FRAMECHANGED = 0x01, 0x02, 0x20
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_COLOR_NONE = 0xFFFFFFFE


class WINDOWPOS(ct.Structure):
    _fields_ = [
        ("window", wt.HWND),
        ("after", wt.HWND),
        ("x", ct.c_int),
        ("y", ct.c_int),
        ("cx", ct.c_int),
        ("cy", ct.c_int),
        ("flags", wt.UINT),
    ]


class TRACKMOUSEEVENT(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD),
        ("flags", wt.DWORD),
        ("window", wt.HWND),
        ("hover_time", wt.DWORD),
    ]


def button_bounds(width: int, scale: float):
    right = width
    for index, button in enumerate(BUTTONS, 1):
        left = width - round(index * BUTTON_WIDTH * scale)
        yield button, left, right
        right = left


def caption_hit(
    x: int, y: int, width: int, scale: float, maximized: bool
) -> int | None:
    """Keep the resize edge above the buttons until the window is maximized."""
    edge = round(RESIZE_EDGE * scale)
    if not maximized and y < edge:
        if x < edge:
            return HTTOPLEFT
        if x >= width - edge:
            return HTTOPRIGHT
        return HTTOP
    if 0 <= y < round(CAPTION_HEIGHT * scale) and 0 <= x < width:
        if x >= width - round(CAPTION_WIDTH * scale):
            for button, left, right in button_bounds(width, scale):
                if left <= x < right:
                    return button
            return HTCAPTION
        # Let WebView2 decide between interactive UI and app-region:drag.
        return HTCLIENT
    return None


def button_command(button: int, maximized: bool) -> int:
    if button == HTMAXBUTTON:
        return SC_RESTORE if maximized else SC_MAXIMIZE
    return {HTMINBUTTON: SC_MINIMIZE, HTCLOSE: SC_CLOSE}[button]


def paint_button(graphics, button, rect, hovered, dark, maximized, scale):
    from System.Drawing import Color, Pen, SolidBrush
    from System.Drawing.Drawing2D import GraphicsPath

    x, y = rect.X + rect.Width // 2, rect.Height // 2
    shade = 232 if dark else 38
    ink = Color.FromArgb(shade, shade, shade)
    if hovered:
        fill = Color.FromArgb(28, ink)
        if button == HTCLOSE:
            fill, ink = Color.FromArgb(196, 43, 28), Color.White
        width, height = round(38 * scale), round(28 * scale)
        diameter = round(12 * scale)
        left = rect.X + (rect.Width - width) // 2
        top = rect.Y + (rect.Height - height) // 2
        right_arc = left + width - diameter
        bottom_arc = top + height - diameter
        path = GraphicsPath()
        try:
            path.AddArc(left, top, diameter, diameter, 180, 90)
            path.AddArc(right_arc, top, diameter, diameter, 270, 90)
            path.AddArc(right_arc, bottom_arc, diameter, diameter, 0, 90)
            path.AddArc(left, bottom_arc, diameter, diameter, 90, 90)
            path.CloseFigure()
            brush = SolidBrush(fill)
            try:
                graphics.FillPath(brush, path)
            finally:
                brush.Dispose()
        finally:
            path.Dispose()

    r = round(5 * scale)
    pen = Pen(ink, 1.25 * scale)
    try:
        if button == HTMINBUTTON:
            graphics.DrawLine(pen, x - r, y, x + r, y)
        elif button == HTCLOSE:
            graphics.DrawLine(pen, x - r, y - r, x + r, y + r)
            graphics.DrawLine(pen, x - r, y + r, x + r, y - r)
        elif maximized:
            d = round(2 * scale)
            graphics.DrawRectangle(pen, x - r, y - r + d, 2 * r - d, 2 * r - d)
            graphics.DrawLine(pen, x - r + d, y - r, x + r, y - r)
            graphics.DrawLine(pen, x + r, y - r, x + r, y + r - d)
        else:
            graphics.DrawRectangle(pen, x - r, y - r, 2 * r, 2 * r)
    finally:
        pen.Dispose()


def install(form, webview):
    from System.Drawing import Rectangle, Region
    from System.Drawing.Drawing2D import SmoothingMode
    from System.Windows.Forms import SystemInformation
    from webview.platforms.winforms import DwmSetWindowAttribute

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
    user.TrackMouseEvent.argtypes = (ct.POINTER(TRACKMOUSEEVENT),)
    user.IsZoomed.argtypes = (wt.HWND,)
    user.IsIconic.argtypes = (wt.HWND,)
    user.GetDpiForWindow.argtypes = (wt.HWND,)
    user.ScreenToClient.argtypes = (wt.HWND, ct.POINTER(wt.POINT))
    user.PostMessageW.argtypes = message

    def scale():
        return (user.GetDpiForWindow(hwnd) or 96) / 96

    hovered = pressed = None

    def caption_rect(width, factor):
        size = round(CAPTION_WIDTH * factor)
        return Rectangle(width - size, 0, size, round(CAPTION_HEIGHT * factor))

    def highlight(button):
        nonlocal hovered
        if hovered == button:
            return
        hovered = button
        form.Invalidate(caption_rect(form.ClientSize.Width, scale()))

    def paint(_sender, event):
        event.Graphics.SmoothingMode = SmoothingMode.AntiAlias
        factor = scale()
        height = round(CAPTION_HEIGHT * factor)
        dark = form.BackColor.GetBrightness() < 0.5
        maximized = user.IsZoomed(hwnd)
        for button, left, right in button_bounds(form.ClientSize.Width, factor):
            rect = Rectangle(left, 0, right - left, height)
            if event.ClipRectangle.IntersectsWith(rect):
                paint_button(
                    event.Graphics,
                    button,
                    rect,
                    button == hovered,
                    dark,
                    maximized,
                    factor,
                )

    def clip(*_):
        # A windowed WebView2 has its own HWND. Transparent HTML alone would
        # still cover the caption buttons and consume their hover/click events.
        bounds = webview.ClientRectangle
        factor = scale()
        caption = caption_rect(bounds.Width, factor)
        region = Region(bounds)
        region.Exclude(caption)
        if not user.IsZoomed(hwnd):
            region.Exclude(Rectangle(0, 0, bounds.Width, round(RESIZE_EDGE * factor)))
        # WinForms owns the region and disposes its predecessor.
        webview.Region = region
        form.Invalidate(caption)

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

    def hit_test(lp, *, screen):
        # Screen coordinates can be negative on secondary monitors.
        pt = wt.POINT(ct.c_short(lp).value, ct.c_short(lp >> 16).value)
        if screen and not user.ScreenToClient(hwnd, ct.byref(pt)):
            return None
        return caption_hit(
            pt.x, pt.y, form.ClientSize.Width, scale(), user.IsZoomed(hwnd)
        )

    removed_top = 0
    restoring: tuple[int, int] | None = None

    @subclass
    def handle(window, msg, wp, lp, identifier, data):
        nonlocal pressed, removed_top, restoring
        args = (window, msg, wp, lp)
        if msg == WM_NCCALCSIZE and wp:
            # NCCALCSIZE_PARAMS starts with the proposed RECT. Keep the three
            # standard edges and the off-screen resize margin when maximized.
            rect = wt.RECT.from_address(lp)
            left, top = rect.left, rect.top
            default(*args)
            if user.IsZoomed(window):
                rect.top = top + rect.left - left
            else:
                removed_top = rect.top - top
                rect.top = top
            return 0
        if msg == WM_WINDOWPOSCHANGED:
            pos = WINDOWPOS.from_address(lp)
            if (
                pos.flags & (SWP_FRAMECHANGED | SWP_NOSIZE) == SWP_FRAMECHANGED
                and not user.IsZoomed(window)
                and not user.IsIconic(window)
            ):
                # On restore WinForms may convert the client size back to an
                # outer size using a full title bar. Only correct that nested
                # resize, never an independent move or a user resize.
                restoring = pos.cx, pos.cy
                try:
                    return default(*args)
                finally:
                    restoring = None
        if msg == WM_WINDOWPOSCHANGING and restoring:
            pos = WINDOWPOS.from_address(lp)
            if (
                pos.flags & (SWP_NOMOVE | SWP_NOSIZE) == SWP_NOMOVE
                and (pos.cx, pos.cy - removed_top) == restoring
            ):
                pos.cy = restoring[1]
        if msg == WM_NCHITTEST:
            area = hit_test(lp, screen=True)
            if area is not None:
                return area
        if msg in (WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK) and wp in BUTTONS:
            # Capture sends movement and release in client coordinates. Windows
            # would otherwise track the old frame instead of our button bounds.
            form.Capture = True
            pressed = wp
            highlight(wp)
            return 0
        if pressed and msg in (WM_MOUSEMOVE, WM_LBUTTONUP):
            hit = hit_test(lp, screen=False)
            if msg == WM_MOUSEMOVE:
                highlight(pressed if hit == pressed else None)
            else:
                button = pressed
                form.Capture = False  # clears pressed via WM_CAPTURECHANGED
                if hit == button:
                    command = button_command(button, user.IsZoomed(window))
                    user.PostMessageW(window, WM_SYSCOMMAND, command, 0)
            return 0
        if msg == WM_CAPTURECHANGED and pressed:
            pressed = None
            highlight(None)
        if msg == WM_NCMOUSEMOVE:
            # Leave non-client hover to Windows as well for Snap Layouts.
            button = wp if wp in BUTTONS else None
            if button and not hovered:
                # TME_NONCLIENT | TME_LEAVE
                track = TRACKMOUSEEVENT(ct.sizeof(TRACKMOUSEEVENT), 0x12, window, 0)
                user.TrackMouseEvent(ct.byref(track))
            highlight(button)
        elif msg == WM_NCMOUSELEAVE and not pressed:
            highlight(None)
        if msg == WM_NCDESTROY:
            controls.RemoveWindowSubclass(window, handle, identifier)
        value = default(*args)
        if msg == WM_DPICHANGED:
            # WinForms has applied the suggested bounds. Recompute from logical
            # units instead of compounding rounding on each monitor transition.
            with suppress(Exception):
                clip()
        return value

    def reset_frame():
        flags = (
            SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | 0x14
        )  # NOZORDER | NOACTIVATE
        return user.SetWindowPos(hwnd, None, 0, 0, 0, 0, flags)

    settings = webview.CoreWebView2.Settings
    # A runtime without CSS drag regions keeps the standard title bar.
    settings.IsNonClientRegionSupportEnabled = True
    if not controls.SetWindowSubclass(hwnd, handle, 1, 0):
        settings.IsNonClientRegionSupportEnabled = False
        return None
    try:
        if not reset_frame():
            raise OSError("Cannot update window frame")
        # Undo pywebview's one-pixel glass margins. Extending glass over the
        # resize strip or the controls lets DWM paint its own grey caption.
        if dwm.DwmExtendFrameIntoClientArea(hwnd, (ct.c_int * 4)()) != 0:
            raise OSError("Cannot clear DWM frame")
        clip()
        form.Paint += paint
        webview.Resize += clip
        webview.NavigationCompleted += sync_zoom
        webview.ZoomFactorChanged += sync_zoom
        # Windows 11 otherwise draws an additional single-pixel outline.
        DwmSetWindowAttribute(hwnd.value, DWMWA_BORDER_COLOR, DWMWA_COLOR_NONE)
    except Exception:
        controls.RemoveWindowSubclass(hwnd, handle, 1)
        with suppress(Exception):
            form.Paint -= paint
            webview.Resize -= clip
            webview.NavigationCompleted -= sync_zoom
            webview.ZoomFactorChanged -= sync_zoom
        settings.IsNonClientRegionSupportEnabled = False
        webview.Region = None
        dwm.DwmExtendFrameIntoClientArea(hwnd, (ct.c_int * 4)(1, 1, 1, 1))
        reset_frame()
        raise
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
