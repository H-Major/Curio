"""Bind one named WKWebsiteDataStore before pywebview 6.2.1 builds its WKWebView."""

import threading


def install(client):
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

    # WebKitHost.keyDown_ otherwise stops the Cocoa loop directly for Cmd+Q,
    # bypassing the same unsaved-work check used by the window close button.
    import AppKit

    def keyboard(event):
        if event.modifierFlags() & AppKit.NSEventModifierFlagCommand:
            key = event.charactersIgnoringModifiers()
            if key in ("q", "w"):
                client.request_close()
                return None
            if key in ("+", "=", "-", "0"):
                client.zoom({"-": -0.1, "0": 0}.get(key, 0.1))
                return None
        return event

    client.key_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
        AppKit.NSEventMaskKeyDown, keyboard
    )


def about(window, version):
    import AppKit
    from PyObjCTools import AppHelper

    def present():
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(f"Curio · v{version}")
        alert.runModal()

    AppHelper.callAfter(present)


def zoom(window, scale):
    from PyObjCTools import AppHelper
    from webview.platforms.cocoa import BrowserView

    def apply():
        BrowserView.instances[window.uid].webview.setPageZoom_(scale)

    AppHelper.callAfter(apply)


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
