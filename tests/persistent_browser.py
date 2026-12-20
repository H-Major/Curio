"""MU-05. Real cold Chromium and ASGI restarts with one disposable profile."""

import asyncio
import hashlib
import json
import multiprocessing
import os
import select as polling
import sys
import traceback
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from account_browser import (
    confirm,
    enroll,
    home,
    issue,
    private_question,
    settings,
    signed_out,
)
from browser_instance import (
    Instance,
    authenticate,
    browser_environment,
    button,
    instance,
    setup,
)
from playwright.async_api import async_playwright

from db import uid
from identity.security import token
from listeners import LocalTLS

LOGIN = "/api/v1/auth/login"
SESSION = "/api/v1/auth/session"
REFRESH = "/api/v1/auth/refresh"
ACCOUNT = "cold-start@example.invalid"


def application(tmp, port, offset, ready, stop):
    async def run():
        backend = Instance(tmp)
        backend.tls = LocalTLS.load()
        backend.clock.offset = offset
        async with backend.mount(port, strict=True):
            assert not backend.codes
            ready.set()
            await asyncio.to_thread(stop.wait)

    asyncio.run(run())


@asynccontextmanager
async def restart(ui):
    # Fresh interpreter, same test data, origin, TLS and controlled server clock.
    ctx = multiprocessing.get_context("spawn")
    ready, stop = ctx.Event(), ctx.Event()
    process = ctx.Process(
        target=application,
        args=(ui.tmp, urlsplit(ui.base).port, ui.clock.offset, ready, stop),
    )
    process.start()
    try:
        assert await asyncio.to_thread(ready.wait, 30)
        yield
    finally:
        stop.set()
        await asyncio.to_thread(process.join, 30)
        if process.is_alive():
            process.terminate()
            await asyncio.to_thread(process.join, 5)
            raise TimeoutError("Fixture did not shut down cleanly")
        assert process.exitcode == 0
        process.close()


@asynccontextmanager
async def phone(pw, ui):
    profile = ui.tmp / "profile"
    # Select full Chromium explicitly. Playwright 1.48's legacy headless shell
    # lacks the desktop profile lock used to verify actual browser process exit.
    context = await pw.chromium.launch_persistent_context(
        profile,
        env=browser_environment(ui.tmp / "browser"),
        headless=False,
        args=[
            "--headless=new",
            "--no-proxy-server",
            "--host-resolver-rules=MAP localhost 127.0.0.1, MAP * ~NOTFOUND",
        ],
        viewport={"width": 360, "height": 740},
        is_mobile=True,
        has_touch=True,
        locale="zh-CN",
    )
    context.set_default_timeout(9000)
    handle = None
    errors = []

    async def guard(route):
        if route.request.url.startswith(ui.base + "/"):
            await route.continue_()
        else:
            errors.append("offsite")
            await route.abort()

    try:
        pid = int(os.readlink(profile / "SingletonLock").rsplit("-", 1)[1])
        handle = os.pidfd_open(pid)
        ended = polling.poll()
        ended.register(handle, polling.POLLIN)
        assert not ended.poll(0)
        await context.route("**/*", guard)
        (tab,) = context.pages
        tab.on("pageerror", lambda exc: errors.append(exc.name))
        assert tab.url == "about:blank"
        yield tab
        assert await tab.evaluate("navigator.maxTouchPoints > 0 && innerWidth === 360")
        assert not errors, errors
    finally:
        try:
            await context.close()
            if handle is not None:
                events = await asyncio.to_thread(ended.poll, 10000)
                assert events and events[0][1] & polling.POLLIN
        finally:
            if handle is not None:
                os.close(handle)


async def credentials(tab, remember):
    cookies = {
        c["name"]: c
        for c in await tab.context.cookies()
        if c["name"] in {"__Host-ct-access", "__Host-ct-refresh"}
    }
    if remember is None:
        assert not cookies
        return None
    assert len(cookies) == 2
    assert all(
        c["secure"]
        and c["httpOnly"]
        and c["sameSite"] == "Lax"
        and c["domain"] == "localhost"
        and c["path"] == "/"
        and (c["expires"] > 0 if remember else c["expires"] == -1)
        for c in cookies.values()
    )
    return hashlib.sha256(cookies["__Host-ct-refresh"]["value"].encode()).digest()


async def reopen(tab, path, marker, state, refresh):
    sent, received = [], []
    connected = asyncio.Event()
    accepted = asyncio.Event()

    def frame(data):
        if json.loads(data)["type"] == "auth.ok":
            accepted.set()

    def attach(socket):
        connected.set()
        socket.on("framereceived", frame)

    tab.on("websocket", attach)
    tab.on("request", lambda req: sent.append(urlsplit(req.url).path))
    tab.on(
        "response", lambda res: received.append((urlsplit(res.url).path, res.status))
    )
    async with tab.expect_response(lambda res: res.url.endswith(SESSION)) as initial:
        await tab.goto(path)
    first = await (await initial.value).json()
    assert first["state"] == state
    if state == "anonymous":
        await signed_out(tab)
        assert not connected.is_set()
        assert marker not in await tab.locator("body").inner_text()
        assert all(p == SESSION for p in sent if p.startswith("/api/"))
        await credentials(tab, None)
    else:
        await home(tab)
        await tab.get_by_text(marker, exact=True).first.wait_for()
        await asyncio.wait_for(accepted.wait(), 10)
        assert tab.url == path and sent.count(LOGIN) == 0
        assert sent.count(REFRESH) == int(refresh)
        assert received.count((REFRESH, 200)) == int(refresh)
        assert first["session"]["id"]
        return first["session"]["id"]


async def exercise(ui, pw, invite):
    password = token()
    marker = "mobile-" + uid()
    async with restart(ui), phone(pw, ui) as first:
        await enroll(ui, first, ACCOUNT, password, invite)
        await authenticate(first, ACCOUNT, password, remember=True)
        original = await credentials(first, True)
        private = await private_question(first, marker)
    print(
        "Persistent member signed in, private answer saved, both processes exited",
        flush=True,
    )
    async with restart(ui), phone(pw, ui) as second:
        assert await credentials(second, True) == original
        sid = await reopen(second, private, marker, "authenticated", False)
    print("Cold restart retained session without login or refresh", flush=True)
    ui.clock.offset += 901
    async with restart(ui), phone(pw, ui) as third:
        assert await credentials(third, True) == original
        assert await reopen(third, private, marker, "refresh_required", True) == sid
        rotated = await credentials(third, True)
        assert rotated != original
    print(
        "Expired access renewed once, same session, refresh cookie rotated", flush=True
    )
    async with restart(ui), phone(pw, ui) as fourth:
        assert await credentials(fourth, True) == rotated
        assert await reopen(fourth, private, marker, "authenticated", False) == sid
        await settings(fourth, "我的账号")
        await button(fourth, "退出 CurioTree").click()
        await confirm(fourth, "退出 CurioTree")
        await signed_out(fourth)
        await credentials(fourth, None)
    print("Renewed device survived restart, explicit logout succeeded", flush=True)
    async with restart(ui), phone(pw, ui) as fifth:
        await credentials(fifth, None)
        await reopen(fifth, private, marker, "anonymous", False)
        await authenticate(fifth, ACCOUNT, password, remember=False)
        await fifth.get_by_text(marker, exact=True).first.wait_for()
        await credentials(fifth, False)
    print(
        "Logout survived restart, nonpersistent login issued session cookies",
        flush=True,
    )
    async with restart(ui), phone(pw, ui) as last:
        await credentials(last, None)
        await reopen(last, private, marker, "anonymous", False)
    print("Nonpersistent session ended on normal browser shutdown", flush=True)


async def main():
    if not __debug__:
        raise RuntimeError("Python assertions must be enabled.")
    async with instance() as ui:
        async with ui.mount(50680):
            admin = await ui.page()
            await setup(ui, admin)
            await authenticate(admin, ui.email, ui.password)
            await settings(admin, "用户管理")
            await admin.get_by_role("switch", name="开放普通用户注册、登录").click()
            await confirm(admin, "开放普通用户访问")
            invite = await issue(admin, "邀请码")
            await ui.browser.close()
        async with async_playwright() as pw:
            await exercise(ui, pw, invite)


def report_failure(kind, _error, tb):
    for frame, number in traceback.walk_tb(tb):
        if frame.f_code.co_filename == __file__:
            print(frame.f_code.co_name, number, file=sys.stderr)
    print("Failed", kind.__name__, file=sys.stderr)


if __name__ == "__main__":
    sys.excepthook = report_failure
    asyncio.run(main())
