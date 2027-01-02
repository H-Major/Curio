"""Bind one named WKWebsiteDataStore before pywebview 6.2.1 builds its WKWebView."""

import threading
from contextlib import suppress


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
    # replaces the content view. Keep NSWindow's buttons and native drag area.
    def configure_titlebar():
        window = client.window.native
        mask = window.styleMask()
        try:
            toolbar = AppKit.NSToolbar.alloc().initWithIdentifier_("CurioWindow")
            toolbar.setShowsBaselineSeparator_(False)
            window.setStyleMask_(mask | AppKit.NSWindowStyleMaskFullSizeContentView)
            window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
            window.setTitlebarAppearsTransparent_(True)
            window.setTitlebarSeparatorStyle_(AppKit.NSTitlebarSeparatorStyleNone)
            window.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnifiedCompact)
            window.setToolbar_(toolbar)
            # Don't turn clicks or tab reordering in the content view into
            # background drags. AppKit handles the empty titlebar as usual.
            window.setMovableByWindowBackground_(False)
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

    # WebKitHost.keyDown_ otherwise stops the Cocoa loop directly for Cmd+Q,
    # bypassing the same unsaved-work check used by the window close button.
    def keyboard(event):
        if event.modifierFlags() & AppKit.NSEventModifierFlagCommand:
            key = event.charactersIgnoringModifiers()
            if key in ("q", "w"):
                client.request_close()
                return None
        return event

    client.key_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
        AppKit.NSEventMaskKeyDown, keyboard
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
