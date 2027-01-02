"""macOS window chrome and isolated WKWebView configuration for pywebview 6.2.1."""

import threading
from contextlib import suppress


# Match --window-top in style.css. Only the backgrounds themselves are draggable,
# never their children (device tabs, buttons, resize handles or selectable text).
TITLEBAR_HEIGHT = 36
TITLEBAR_BACKGROUNDS = (
    ".workspace-shell, .machine-shell, .machine-strip, .access-screen, "
    ".welcome, #settings-sidebar, .settings-detail"
)
# Prevent WebKit from starting a text selection before the native hit test returns.
PREVENT_TITLEBAR_SELECTION = f"""
document.addEventListener('mousedown', event => {{
    if (document.documentElement.dataset.curioChrome === 'macos' &&
        event.button === 0 && !event.ctrlKey && event.clientY < {TITLEBAR_HEIGHT} &&
        event.target.matches('{TITLEBAR_BACKGROUNDS}')) event.preventDefault();
}}, true);
"""


class TitlebarDrag:
    """Match a native press to WebKit's asynchronous hit test on the Cocoa thread."""

    def __init__(self, appkit, webview_type):
        self.appkit = appkit
        self.webview_type = webview_type
        self.down = None
        self.up = None
        self.blank = False

    def mouse_down(self, event):
        self.down = self.up = None
        self.blank = False
        window = event.window()
        view = window.contentView()
        if (
            not isinstance(view, self.webview_type)
            or window.styleMask() & self.appkit.NSWindowStyleMaskFullScreen
            or event.modifierFlags() & self.appkit.NSEventModifierFlagControl
        ):
            return
        point = event.locationInWindow()
        local = view.convertPoint_fromView_(point, None)
        scale = view.pageZoom() * view.magnification()
        x, y = local.x / scale, local.y / scale
        # The traffic lights and other native controls sit above WKWebView.
        if not 0 <= y < TITLEBAR_HEIGHT or view.superview().hitTest_(point) != view:
            return

        self.down = event

        def resolved(blank, error):
            if self.down is not event:
                return
            if error or not blank or view.window() != window:
                self.down = None
            elif event.clickCount() == 2:
                self.down = None
                defaults = self.appkit.NSUserDefaults.standardUserDefaults()
                action = defaults.stringForKey_("AppleActionOnDoubleClick")
                if action == "Minimize":
                    window.performMiniaturize_(None)
                elif action != "None":
                    window.performZoom_(None)
            elif self.up is None and self.appkit.NSEvent.pressedMouseButtons() & 1:
                self.down = None
                window.performWindowDragWithEvent_(event)
            else:
                self.blank = True
                self._finish_short_drag()

        view.evaluateJavaScript_completionHandler_(
            f"document.elementFromPoint({x}, {y})?.matches('{TITLEBAR_BACKGROUNDS}')",
            resolved,
        )

    def mouse_up(self, event):
        if self.down is not None:
            self.up = event
            self._finish_short_drag()

    def _finish_short_drag(self):
        # The release can arrive before WebKit replies. Apply the final offset
        # once instead of starting a system drag after the button was released.
        if not self.blank or self.up is None:
            return
        window = self.down.window()
        start = self.down.locationInWindow()
        end = self.up.locationInWindow()
        self.down = self.up = None
        dx, dy = end.x - start.x, end.y - start.y
        if max(abs(dx), abs(dy)) > 2:
            origin = window.frame().origin
            window.setFrameOrigin_((origin.x + dx, origin.y + dy))


def install(client):
    import AppKit
    import WebKit
    from Foundation import NSUUID
    from webview.platforms import cocoa

    uuid = NSUUID.alloc().initWithUUIDString_(client.launch.identifier)
    store = WebKit.WKWebsiteDataStore.dataStoreForIdentifier_(uuid)
    if not store or not uuid.isEqual_(store.identifier()):
        raise ValueError("Cannot isolate desktop profile")

    # Scope these two factories to pywebview's Cocoa module. Never modify a
    # system class or clear the default store. WKWebView copies the config at init.
    class Configuration:
        @staticmethod
        def alloc():
            class Builder:
                @staticmethod
                def init():
                    config = WebKit.WKWebViewConfiguration.alloc().init()
                    config.setWebsiteDataStore_(store)
                    script = WebKit.WKUserScript.alloc()
                    script = script.initWithSource_injectionTime_forMainFrameOnly_(
                        PREVENT_TITLEBAR_SELECTION,
                        WebKit.WKUserScriptInjectionTimeAtDocumentStart,
                        True,
                    )
                    config.userContentController().addUserScript_(script)
                    # Let in-flight draft and permission replies settle while
                    # the window is inactive. The workspace pauses its own feeds.
                    config.preferences().setInactiveSchedulingPolicy_(
                        WebKit.WKInactiveSchedulingPolicyNone
                    )
                    return config

            return Builder

    class DataStore:
        @staticmethod
        def defaultDataStore():
            return store

    class Kit:
        WKWebViewConfiguration = Configuration
        WKWebsiteDataStore = DataStore

        def __getattr__(self, name):
            return getattr(WebKit, name)

    class CurioBrowserDelegate(cocoa.BrowserView.BrowserDelegate):
        def webView_decidePolicyForNavigationAction_decisionHandler_(
            self, view, action, handler
        ):
            policy = WebKit.WKNavigationActionPolicyCancel
            try:
                data = view.configuration().websiteDataStore()
                if not uuid.isEqual_(data.identifier()):
                    client.failed.set()
                    return
                url = str(action.request().URL().absoluteString())
                frame = action.targetFrame()
                if frame is None:
                    client.external(
                        url,
                        action.navigationType() == WebKit.WKNavigationTypeLinkActivated,
                    )
                elif action.shouldPerformDownload():
                    if url.startswith(
                        "blob:" + client.launch.origin + "/"
                    ) or client.launch.owns(url):
                        policy = WebKit.WKNavigationActionPolicyDownload
                elif client.launch.owns(url) or (
                    not frame.isMainFrame()
                    and (
                        url.startswith("blob:" + client.launch.origin + "/")
                        or url == "about:blank"
                    )
                ):
                    policy = WebKit.WKNavigationActionPolicyAllow
            finally:
                handler(policy)

        def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
            self, view, config, action, features
        ):
            # New-window requests are already handled in the policy delegate.
            return None

    cocoa.WebKit = Kit()
    cocoa.BrowserView.BrowserDelegate = CurioBrowserDelegate

    # before_show runs synchronously on the Cocoa thread, before WKWebView
    # replaces the content view.
    def configure_titlebar():
        window = client.window.native
        mask = window.styleMask()
        try:
            # pywebview 6.2.1 paints this container with windowBackgroundColor
            # before emitting before_show. Titlebar transparency leaves it opaque.
            container = window.contentView().superview().subviews().lastObject()
            toolbar = AppKit.NSToolbar.alloc().initWithIdentifier_("CurioWindow")
            toolbar.setShowsBaselineSeparator_(False)
            window.setStyleMask_(mask | AppKit.NSWindowStyleMaskFullSizeContentView)
            window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
            window.setTitlebarAppearsTransparent_(True)
            window.setTitlebarSeparatorStyle_(AppKit.NSTitlebarSeparatorStyleNone)
            window.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnifiedCompact)
            window.setToolbar_(toolbar)
            window.setMovableByWindowBackground_(False)
            container.setBackgroundColor_(AppKit.NSColor.clearColor())
            client.chrome = "macos"
            # Align the sidebar with the close button and keep tabs clear of
            # zoom even when the sidebar is collapsed. Leave both native.
            with suppress(Exception):
                window.contentView().superview().layoutSubtreeIfNeeded()
                zoom = window.standardWindowButton_(AppKit.NSWindowZoomButton)
                frame = zoom.convertRect_toView_(zoom.bounds(), None)
                client.traffic_lights_end = round(frame.origin.x + frame.size.width)
            with suppress(Exception):
                close = window.standardWindowButton_(AppKit.NSWindowCloseButton)
                frame = close.convertRect_toView_(close.bounds(), None)
                client.traffic_lights_start = round(frame.origin.x)
        except Exception:  # noqa: BLE001 - leave a working standard window
            window.setToolbar_(None)
            window.setStyleMask_(mask)
            window.setTitlebarAppearsTransparent_(False)
            window.setTitleVisibility_(AppKit.NSWindowTitleVisible)

    client.window.events.before_show += configure_titlebar

    drag = TitlebarDrag(AppKit, WebKit.WKWebView)

    def handle_event(event):
        # WebKitHost.keyDown_ otherwise stops the Cocoa loop directly for Cmd+Q,
        # bypassing the same unsaved-work check used by the window close button.
        if event.type() == AppKit.NSEventTypeKeyDown:
            if (
                event.modifierFlags() & AppKit.NSEventModifierFlagCommand
                and event.charactersIgnoringModifiers() in ("q", "w")
            ):
                client.request_close()
                return None
        elif client.chrome == "macos" and event.window() == client.window.native:
            if event.type() == AppKit.NSEventTypeLeftMouseDown:
                drag.mouse_down(event)
            else:
                drag.mouse_up(event)
        return event

    client.event_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
        AppKit.NSEventMaskKeyDown
        | AppKit.NSEventMaskLeftMouseDown
        | AppKit.NSEventMaskLeftMouseUp,
        handle_event,
    )


def confirm(window, message):
    import AppKit
    from PyObjCTools import AppHelper

    result = threading.Event()
    finished = threading.Event()

    def prompt():
        try:
            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_(message)
            alert.addButtonWithTitle_("继续使用")
            alert.addButtonWithTitle_("关闭窗口")
            if alert.runModal() == AppKit.NSAlertSecondButtonReturn:
                result.set()
        finally:
            finished.set()

    AppHelper.callAfter(prompt)
    finished.wait()
    return result.is_set()
