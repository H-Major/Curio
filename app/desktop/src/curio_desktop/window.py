"""One native window and one GUI loop per client process."""

import contextlib
import json
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from .control import activate, owner, running
from .policy import Launch, external, geometry, private, profile

READY = """(() => {
    const page = document.querySelector('[data-curio-page]');
    if (!page) return '';
    document.documentElement.dataset.curioDesktop = '';
    return page.dataset.curioPage;
})()"""
SAFE = "document.dispatchEvent(new Event('curio-check-close', {cancelable: true}))"
FLUSH = "document.dispatchEvent(new CustomEvent('curio-check-close', {cancelable: true, detail: 'flush'}))"
ACTIVE_LOGIN = "document.querySelector('a[data-curio-login]')?.href || ''"


def background(action, *args):
    threading.Thread(target=action, args=args, daemon=True).start()


def reply(state: str):
    print(state, flush=True)


class Client:
    def __init__(self, launch: Launch):
        self.launch = launch
        self.visible = threading.Event()
        self.shown = threading.Event()
        self.publishing = threading.Lock()
        self.failed = threading.Event()
        self.closed = threading.Event()
        self.minimized = threading.Event()
        self.maximized = threading.Event()
        self.closing = threading.Lock()
        self.approved = False
        self.scale = 1.0

    def focus(self):
        if self.visible.is_set() and not self.closed.is_set():
            if self.minimized.is_set():
                self.window.restore()
            self.window.show()

    def external(self, url: str, clicked: bool):
        if not external(url) or not self.visible.is_set():
            return

        def open_link():
            # A synthetic click may only hand off the current, validated login
            # destination. Ordinary web links require a real user gesture.
            if clicked or self.window.run_js(ACTIVE_LOGIN) == url:
                webbrowser.open(url)

        background(open_link)

    def open_browser(self):
        current = self.window.run_js("location.href")
        if self.launch.current(ready=True):
            webbrowser.open(self.launch.browser_url(str(current)))

    def zoom(self, change):
        self.scale = (
            min(2.5, max(0.5, round(self.scale + change, 2))) if change else 1.0
        )
        self.native.zoom(self.window, self.scale)

    def menu(self, version):
        from webview.menu import Menu, MenuAction, MenuSeparator

        return [
            Menu(
                "Curio",
                [
                    MenuAction("在浏览器中打开", self.open_browser),
                    MenuSeparator(),
                    MenuAction("放大", lambda: self.zoom(0.1)),
                    MenuAction("缩小", lambda: self.zoom(-0.1)),
                    MenuAction("恢复 100%", lambda: self.zoom(0)),
                    MenuAction("全屏", lambda: self.window.toggle_fullscreen()),
                    MenuSeparator(),
                    MenuAction(
                        "关于 Curio",
                        lambda: self.native.about(self.window, version),
                    ),
                    MenuAction("关闭窗口", self.request_close),
                ],
            )
        ]

    def request_close(self):
        # This event runs on the GUI thread. Never wait there for script results.
        if self.approved:
            return True
        if self.closing.acquire(blocking=False):
            background(self._check_close)
        return False

    def _check_close(self):
        try:
            if self.visible.is_set():
                safe = False
                with contextlib.suppress(Exception):
                    safe = self.window.run_js(FLUSH) is True
                    if not safe:
                        # Allow the existing debounced draft sync to finish.
                        time.sleep(0.5)
                        safe = self.window.run_js(SAFE) is True
                if not safe and not self.native.confirm(
                    self.window,
                    "关闭将丢失未保存的编辑、未完成的上传或录音。仍要关闭吗？",
                ):
                    return
                if not (self.minimized.is_set() or self.maximized.is_set()):
                    with contextlib.suppress(Exception):
                        bounds = [
                            self.window.x,
                            self.window.y,
                            self.window.width,
                            self.window.height,
                        ]
                        tmp = self.folder / f"bounds-{os.getpid()}.tmp"
                        with tmp.open("x") as f:
                            json.dump(bounds, f)
                        tmp.replace(self.folder / "bounds.json")
            if not self.visible.is_set() and not self.failed.is_set():
                reply("cancelled")
            self.approved = True
            self.window.destroy()
        finally:
            self.closing.release()

    def watch(self):
        while not self.closed.wait(0.5):
            if self.failed.is_set():
                self.request_close()
                return
            # Ignore transient reads during an atomic update of runtime.json.
            if (
                not running(self.launch)
                and not self.closed.wait(0.3)
                and not running(self.launch)
            ):
                self.request_close()
                return

    def loaded(self):
        # Reapply the UI-only hint after a full page reload. No Python API is exposed.
        if self.visible.is_set():
            self.window.run_js("document.documentElement.dataset.curioDesktop = ''")
            return
        while not self.closed.is_set() and not self.failed.is_set():
            state = self.window.run_js(READY)
            with self.publishing:
                if state and self.visible.is_set():
                    return
                if state in ("starting", "ready") and self.launch.current(ready=True):
                    if not self.shown.is_set():
                        # The auth store suspends session verification in hidden
                        # documents. Reveal the mounted shell before it can finish.
                        self.window.show()
                        self.shown.set()
                    if state == "ready":
                        self.visible.set()
                        reply("ready")
                        return
            if self.closed.wait(0.12):
                break

    def initialize(self, renderer):
        try:
            if renderer == "edgechromium" and sys.platform == "win32":
                from . import windows as native
            elif renderer == "wkwebview" and sys.platform == "darwin":
                from . import macos as native
            else:
                return False
            self.native = native
            self.native.install(self)
            return True
        except Exception:  # noqa: BLE001 - isolate optional native UI failures
            # pywebview catches event exceptions. Return an explicit veto.
            return False

    def start(self, icon: Path | None, version: str):
        import webview

        self.folder = profile(self.launch)
        self.store = private(self.folder / "webview")
        saved = None
        with contextlib.suppress(OSError, ValueError):
            saved = json.loads((self.folder / "bounds.json").read_bytes())
        screens = [(s.x, s.y, s.width, s.height) for s in webview.screens]
        x, y, width, height = geometry(saved, screens)
        webview.settings.update(
            {
                "ALLOW_DOWNLOADS": True,
                "ALLOW_FILE_URLS": False,
                "IGNORE_SSL_ERRORS": False,
                "OPEN_EXTERNAL_LINKS_IN_BROWSER": False,
                "OPEN_DEVTOOLS_IN_DEBUG": False,
            }
        )
        self.window = webview.create_window(
            "Curio · 开发" if self.launch.mode == "development" else "Curio",
            url=self.launch.origin + "/app",
            x=x,
            y=y,
            width=width,
            height=height,
            min_size=(min(760, width), min(560, height)),
            hidden=True,
            text_select=True,
            zoomable=True,
            draggable=True,
        )
        events = self.window.events
        events.initialized += self.initialize
        events.loaded += self.loaded
        events.closing += self.request_close
        events.closed += self.closed.set
        events.minimized += self.minimized.set
        events.maximized += self.maximized.set
        events.restored += self.minimized.clear
        events.restored += self.maximized.clear
        background(self.watch)
        webview.start(
            menu=self.menu(version),
            private_mode=False,
            storage_path=str(self.store),
            icon=str(icon) if icon and icon.exists() else None,
            debug=False,
            http_server=False,
            ssl=False,
        )
        self.closed.set()


def run(launch: Launch, icon: Path | None, version: str):
    if not launch.current(ready=True) or not running(launch):
        reply("cancelled")
        return
    client = Client(launch)
    with owner(launch, client.focus) as acquired:
        if not acquired:
            # Only the lock owner can trigger first-window fallback. Otherwise a
            # second double-click could race the owner and open two browsers.
            reply("activated" if activate(launch) else "cancelled")
            return
        client.start(icon, version)
