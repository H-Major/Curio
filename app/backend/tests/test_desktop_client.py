"""DW launch, profile and private activation contracts. No real user browser or data."""

import json
import os
import sys
import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from app.desktop.install import mac_shortcuts
from app.desktop.src.curio_desktop import control, windows_caption
from app.desktop.src.curio_desktop.macos import TitlebarDrag
from app.desktop.src.curio_desktop.policy import Launch, external, geometry, private
from app.desktop.src.curio_desktop.window import Client

import desktop_launcher as launcher
import main
from private_files import write_private


@pytest.fixture
def launch(tmp_path, monkeypatch):
    run = tmp_path / ".launcher"
    run.mkdir(mode=0o700)
    main.Session(run, "production", 8017, "a" * 32).publish(True)
    info = json.loads((run / "runtime.json").read_bytes())
    if os.name != "nt":
        monkeypatch.setattr(control, "endpoint", lambda _: str(tmp_path / "w"))
    return Launch.parse(json.dumps(dict(info, run=str(run))).encode())


def test_generation_reload_and_private_activation(launch):
    focus = threading.Event()
    with main.control_lock(launch.run) as acquired:
        assert acquired and control.running(launch)
        with control.owner(launch, focus.set) as first:
            assert first
            with control.owner(launch, lambda: None) as second:
                assert not second and control.activate(launch)
            assert focus.wait(2)
            session = main.Session(launch.run, "production", 8017, launch.id)
            session.publish(False)
            assert not launch.current(ready=True) and control.running(launch)
            session.publish(True)
            assert launch.current(ready=True)
            main.Session(launch.run, "production", 8017, "b" * 32).publish(True)
            assert not control.running(launch) and not control.activate(launch)
    assert not control.running(replace(launch, id="b" * 32))


def test_profile_and_browser_route(launch):
    other = launch.run.parent / "second" / ".launcher"
    assert launch.key == replace(launch, id="b" * 32).key
    assert not launch.owns(launch.origin + ".evil.test/app")
    assert not launch.owns(launch.origin + "@evil.test/app")
    switched = replace(launch, https=not launch.https)
    assert not launch.owns(switched.origin + "/app")
    assert not switched.current()
    assert (
        len(
            {
                launch.key,
                replace(launch, run=other).key,
                replace(launch, mode="development").key,
                replace(launch, port=8018).key,
                switched.key,
            }
        )
        == 5
    )
    assert (
        replace(launch, mode="development", port=443, https=True).origin
        == "https://curio-dev.localhost"
    )
    assert replace(launch, port=80, https=False).origin == "http://localhost"
    first = "01234567-89ab-cdef-0123-456789abcdef"
    origin = launch.origin
    for route in (f"/projects/{first}", f"/trees/{first}/branches/{first}"):
        assert (
            launch.browser_url(origin + route + "?draft=a#fragment") == origin + route
        )
        for url in (
            "file:///etc",
            replace(launch, port=8018).origin + route,
            origin + "@other/" + route,
            origin + route + "/x",
            origin + "/projects/../" + first,
            origin + "/%2F" + route,
        ):
            assert launch.browser_url(url) == origin + "/app"
    assert all(external(x) for x in ("https://example.test/", "mailto:a@example.test"))
    assert not any(
        external(x)
        for x in (
            "file:///x",
            "javascript:alert(1)",
            "https://a@b",
            "blob:https://localhost:8017/a",
            "https://a\nb",
            "data:,",
        )
    )


def test_no_reopen_when_cancelled_or_stale(launch, monkeypatch):
    monkeypatch.setattr(
        launcher, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr)
    )
    monkeypatch.setattr(launcher, "interactive", lambda: True)
    monkeypatch.setattr(launcher.platform, "machine", lambda: "AMD64")
    browser = Mock(return_value=True)
    monkeypatch.setattr(launcher.webbrowser, "open", browser)
    attach = Mock(return_value=True)
    monkeypatch.setattr(launcher, "attach", attach)
    args = (launch.run, launch.id, launch.port, launch.mode, launch.origin + "/")
    launcher.dispatch(*args, "auto")
    attach.assert_called_once()
    assert Launch.parse(json.dumps(attach.call_args.args[0]).encode()) == launch
    browser.assert_not_called()
    attach.side_effect = OSError
    launcher.dispatch(*args, "desktop")
    browser.assert_called_once_with(launch.origin + "/app")
    launcher.dispatch(*args, "browser")
    assert browser.call_args.args == (launch.origin + "/app",)
    info = json.loads((launch.run / "runtime.json").read_bytes())
    info["https"] = not launch.https
    write_private(launch.run / "runtime.json", info)
    launcher.dispatch(*args, "desktop")
    (launch.run / "runtime.json").unlink()
    launcher.dispatch(*args, "desktop")
    assert attach.call_count == 2 and browser.call_count == 2
    monkeypatch.setattr(launcher, "interactive", lambda: False)
    launcher.dispatch(*args, "browser")
    assert browser.call_count == 2


def test_legacy_desktop_launch_is_https_only(launch):
    record = {"id": launch.id, "mode": launch.mode, "port": launch.port}
    write_private(launch.run / "runtime.json", record)
    legacy = Launch.parse(json.dumps(dict(record, run=str(launch.run))).encode())
    assert legacy.origin == "https://localhost:8017" and legacy.current()
    assert not replace(legacy, https=False).current()


def test_packaged_macos_default_does_not_open_a_browser(launch, monkeypatch):
    monkeypatch.setattr(
        launcher, "sys", SimpleNamespace(platform="darwin", stderr=sys.stderr)
    )
    monkeypatch.setattr(launcher, "interactive", lambda: True)
    monkeypatch.setattr(launcher, "supported", lambda: True)
    monkeypatch.setattr(launcher.app_paths, "packaged", lambda: True)
    attach = Mock(side_effect=[True, False, False])
    browser = Mock(return_value=True)
    monkeypatch.setattr(launcher, "attach", attach)
    monkeypatch.setattr(launcher.webbrowser, "open", browser)
    args = (launch.run, launch.id, launch.port, launch.mode, launch.origin + "/")

    launcher.dispatch(*args, "auto")
    launcher.dispatch(*args, "auto")
    launcher.dispatch(*args, "desktop")
    assert attach.call_count == 3
    browser.assert_not_called()

    launcher.dispatch(*args, "browser")
    browser.assert_called_once_with(launch.origin + "/app")


def test_no_open_and_no_inherited_credentials(launch, monkeypatch):
    dispatch = Mock()
    monkeypatch.setattr(launcher, "dispatch", dispatch)
    args = launch.run, launch.id, launch.port, launch.mode, None
    monkeypatch.setenv("CURIO_NO_OPEN", "1")
    main.open_client(*args, "desktop")
    monkeypatch.delenv("CURIO_NO_OPEN")
    main.open_client(*args, "none")
    dispatch.assert_not_called()
    for key in (
        "CURIO_DATA",
        "CURIO_TLS_KEY",
        "OPENAI_API_KEY",
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
        "PYWEBVIEW_GUI",
    ):
        monkeypatch.setenv(key, "private")
    assert "private" not in launcher.environment().values()


def test_private_startup_ack_and_timeout(monkeypatch):
    def command(code):
        monkeypatch.setattr(
            launcher, "command", lambda: [sys.executable, "-I", "-c", code]
        )

    command("import json,sys; print(json.loads(sys.stdin.buffer.readline())['result'])")
    for state in ("ready", "activated", "cancelled"):
        assert launcher.attach({"result": state})
    assert not launcher.attach({"result": "unexpected"})
    command("import time; time.sleep(30)")
    monkeypatch.setattr(launcher, "START_TIMEOUT", 0.1)
    assert not launcher.attach({})


def test_shell_is_shown_before_auth_can_resume_and_only_acked_once(launch, monkeypatch):
    client = Client(launch)
    client.window = Mock()
    client.window.run_js.side_effect = ["starting", "ready", "ready"]
    replies = Mock()
    monkeypatch.setattr("app.desktop.src.curio_desktop.window.reply", replies)
    client.loaded()
    client.loaded()
    client.window.show.assert_called_once()
    replies.assert_called_once_with("ready")
    assert not client.initialize("mshtml")


def test_windows_caption_leaves_the_sidebar_and_tabs_interactive():
    # 150% DPI, 1440 logical pixels. Each button spans 46 logical pixels.
    def hit(x, y, maximized=False):
        return windows_caption.caption_hit(x, y, 2160, 1.5, maximized)

    assert hit(72, 22) == hit(480, 22) == windows_caption.HTCLIENT
    assert hit(1870, 22) == windows_caption.HTCAPTION
    assert hit(1952, 22) == windows_caption.HTCAPTION
    assert hit(1953, 22) == windows_caption.HTMINBUTTON
    assert hit(2022, 22) == windows_caption.HTMAXBUTTON
    assert hit(2091, 22) == windows_caption.HTCLOSE
    assert hit(480, 2) == windows_caption.HTTOP
    assert hit(480, 2, maximized=True) == windows_caption.HTCLIENT
    assert hit(2, 2) == windows_caption.HTTOPLEFT
    assert hit(2158, 2) == windows_caption.HTTOPRIGHT
    assert hit(2159, 0, maximized=True) == windows_caption.HTCLOSE
    maximize = hit(2050, 0, maximized=True)
    assert maximize == windows_caption.HTMAXBUTTON
    assert windows_caption.button_command(maximize, True) == windows_caption.SC_RESTORE
    assert windows_caption.button_command(maximize, False) == windows_caption.SC_MAXIMIZE
    assert hit(2050, 54) is None
    assert hit(1870, 54) is None
    assert hit(-1, 22) is None


def test_macos_titlebar_only_moves_for_the_matching_blank_press():
    kit = Mock(NSWindowStyleMaskFullScreen=1, NSEventModifierFlagControl=2)
    kit.NSEvent.pressedMouseButtons.return_value = 1
    drag = TitlebarDrag(kit, Mock)
    window = Mock()
    window.styleMask.return_value = 0
    window.frame.return_value.origin = SimpleNamespace(x=100, y=300)
    view = window.contentView()
    view.window.return_value = window
    view.pageZoom.return_value = view.magnification.return_value = 1
    view.convertPoint_fromView_.return_value = SimpleNamespace(x=500, y=20)
    view.superview.return_value.hitTest_.return_value = view

    def press():
        event = Mock()
        event.window.return_value = window
        event.locationInWindow.return_value = SimpleNamespace(x=500, y=540)
        event.modifierFlags.return_value = 0
        event.clickCount.return_value = 1
        drag.mouse_down(event)
        return event, view.evaluateJavaScript_completionHandler_.call_args.args[1]

    _, stale = press()
    _, tab = press()
    stale(True, None)
    tab(False, None)
    window.performWindowDragWithEvent_.assert_not_called()

    down, blank = press()
    blank(True, None)
    window.performWindowDragWithEvent_.assert_called_once_with(down)

    # A quick gesture can finish before WebKit identifies the background.
    _, delayed = press()
    up = Mock()
    up.locationInWindow.return_value = SimpleNamespace(x=555, y=507)
    drag.mouse_up(up)
    window.setFrameOrigin_.assert_not_called()
    delayed(True, None)
    window.setFrameOrigin_.assert_called_once_with((155, 267))
    window.performWindowDragWithEvent_.assert_called_once_with(down)

    # At 150% page zoom the first row of content starts at 54 points.
    view.pageZoom.return_value = 1.5
    view.convertPoint_fromView_.return_value = SimpleNamespace(x=500, y=54)
    view.evaluateJavaScript_completionHandler_.reset_mock()
    drag.mouse_down(down)
    view.evaluateJavaScript_completionHandler_.assert_not_called()


def test_old_macos_and_moved_application(launch, monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(launcher.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(launcher.platform, "mac_ver", lambda: ("13.6", "", ""))
    assert not launcher.supported()
    monkeypatch.setattr(launcher.platform, "mac_ver", lambda: ("14.0", "", ""))
    assert launcher.supported()
    monkeypatch.setattr(launcher.platform, "machine", lambda: "x86_64")
    assert not launcher.supported()
    if os.name == "nt":
        return
    (tmp_path / "Applications").mkdir()
    other = tmp_path / "Applications/Curio.app"
    other.write_text("unrelated")
    for version in ("before", "after"):
        target = tmp_path / version / "Curio.app"
        mac_shortcuts(target, launch.run, tmp_path)
        assert other.read_text() == "unrelated"
        assert (tmp_path / "Desktop/Curio.app").readlink() == target
        assert (tmp_path / "Applications/Curio (local).app").readlink() == target
    with pytest.raises(ValueError):
        (tmp_path / "profile").symlink_to(launch.run)
        private(tmp_path / "profile")


def test_close_preserves_local_changes_and_geometry(launch, monkeypatch):
    client = Client(launch)
    client.folder = launch.run
    native = Mock()
    native.confirm.return_value = False
    monkeypatch.setattr(client, "native", native, raising=False)
    client.window = Mock(x=10, y=20, width=960, height=800)
    client.ready.set()
    client.window.run_js.side_effect = [False, False, True]
    monkeypatch.setattr(
        "app.desktop.src.curio_desktop.window.time",
        SimpleNamespace(sleep=lambda _: None),
    )
    client.closing.acquire()
    client._check_close()
    client.window.destroy.assert_not_called()
    client.closing.acquire()
    client._check_close()
    client.window.destroy.assert_called_once()
    assert native.confirm.call_count == 1 and client.approved
    assert geometry([5000, 0, 1200, 850], [(0, 0, 1024, 720)]) == (0, 0, 1024, 720)
    assert geometry(
        [-1280, 0, 1100, 700], [(0, 0, 1024, 720), (-1280, 0, 1280, 800)]
    ) == (-1280, 0, 1100, 700)


def test_tray_hide_restore_and_shutdown(launch, monkeypatch):
    client = Client(launch)
    client.folder = launch.run
    client.window = Mock(x=10, y=20, width=960, height=800)
    client.native = Mock()
    client.ready.set()
    monkeypatch.setattr("app.desktop.src.curio_desktop.window.tray_running", lambda _: True)
    monkeypatch.setattr("app.desktop.src.curio_desktop.window.background", lambda fn: fn())
    monkeypatch.setattr(
        "app.desktop.src.curio_desktop.window.time", SimpleNamespace(sleep=lambda _: None)
    )
    assert not client.request_close()
    client.window.hide.assert_called_once()
    client.window.run_js.assert_not_called()
    client.window.destroy.assert_not_called()
    client.focus()
    client.window.show.assert_called_once()
    assert "curio-activate" in client.window.run_js.call_args.args[0]
    assert not client.request_close()
    client.window.run_js.return_value = False
    client.native.confirm.return_value = False
    client._exit()
    assert client.window.show.call_count == 2
    client.native.confirm.assert_called_once()
    client.window.destroy.assert_not_called()
    client.window.run_js.return_value = True
    client._exit()
    client.window.destroy.assert_called_once()
    assert client.request_close()
