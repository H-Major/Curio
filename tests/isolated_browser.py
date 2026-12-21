"""MU-07: real browser, local TLS, application, native CLI and private egress.

Set CURIOTREE_TEST_OPENCODE to a qualified standalone absolute binary. The only
upstream is a synthetic provider served by the test. Never use real credentials.
"""

import argparse
import asyncio
import json
import os
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from unittest.mock import patch

import browser_instance
from account_browser import back, confirm, no_spill, select, settings
from browser_instance import authenticate, button, instance, setup
from check_isolated_opencode import completion
from connections_browser import activate, no_storage, ordinary, panel, ready
from cutover_browser import gated, open_site
from cutover_edge import REMOTE, laboratory
from playwright.async_api import expect

from db import require
from identity.security import token
from isolation import egress


async def exercise(ui, program, secret, *, edge=None):
    failures = []
    routes = []
    calls = []
    sockets = []
    terminals = {}
    in_flight, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def upstream(ctx, service, method, message):
        ctx.authorize()
        require(
            service.upstream == "https://api.deepseek.com"
            and method == "POST"
            and message.path == "/chat/completions"
            and ctx.profile.provider == "deepseek"
            and message.headers.get("authorization") == "Bearer " + secret,
            "PERMISSION_DENIED",
            403,
        )
        body = json.loads(message.body)
        require(
            "native probe" in json.dumps(body["messages"])
            and secret not in json.dumps(body),
            "PERMISSION_DENIED",
            403,
        )
        calls.append(ctx.owner)
        if "native probe revoke" in json.dumps(body["messages"]):
            in_flight.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise
            yield completion(body["model"], "late-probe-reply")
            return
        yield completion(body["model"], "account-private-answer")

    device_base = REMOTE if edge is not None else ui.base

    async def browser(width, *, base=None):
        base = base or ui.base
        page = await ui.page(width, 800)
        page.on("pageerror", lambda e: failures.append(e.name))
        terminals[page] = []

        def events(data):
            frame = json.loads(data)
            sockets.append(frame.get("type"))
            if frame.get("type") == "run.status" and frame["status"] == "cancelled":
                terminals[page].append(frame)

        def socket_open(socket):
            if socket.url != base.replace("https://", "wss://") + "/api/v1/ws":
                failures.append("unexpected socket endpoint")
            socket.on("framereceived", events)

        page.on("websocket", socket_open)

        async def local(route):
            if not route.request.url.startswith(base + "/"):
                failures.append("offsite")
                await route.abort()
                return
            await route.continue_()

        async def observe(response):
            if response.status >= 400:
                routes.append((response.request.method, response.status))

        page.on("response", observe)
        await page.context.route("**/*", local)
        return page

    with patch.object(egress, "exchange", upstream):
        admin = await browser(1280)
        await setup(ui, admin)
        await authenticate(admin, ui.email, ui.password)
        # Enroll before activation so registration defaults cannot mask a cross-user write.
        await settings(admin, "用户管理")
        await admin.get_by_role("switch", name="开放普通用户注册、登录").click()
        await confirm(admin, "开放普通用户访问")
        await expect(
            admin.get_by_role("switch", name="开放普通用户注册、登录")
        ).to_be_checked()
        email = "member@example.invalid"
        mobile, password = await ordinary(ui, admin, await browser(360), email)
        await select(admin, "OpenCode")
        switch = admin.get_by_role("switch", name="全局启用 OpenCode", exact=True)
        await expect(switch).to_be_disabled()
        await expect(button(admin, "检查更新")).to_have_count(0)
        await button(admin, "使用已有程序").click()
        await admin.get_by_label("OpenCode 路径", exact=True).fill(program)
        await button(admin, "确认路径").click()
        await confirm(admin, "使用已有程序")
        await expect(switch).to_be_enabled(timeout=28000)
        await switch.click()
        await confirm(admin, "全局启用")
        await expect(switch).to_be_checked()
        personal = admin.get_by_role("switch", name="为本人启用 OpenCode", exact=True)
        await expect(personal).to_be_checked()
        await expect(personal).to_be_enabled()
        await personal.press("Space")
        await confirm(admin, "为本人停用")
        await expect(personal).not_to_be_checked()
        await expect(switch).to_be_checked()
        await switch.click()
        await confirm(admin, "全局停用")
        await expect(switch).not_to_be_checked()
        await expect(personal).not_to_be_checked()
        await switch.click()
        await confirm(admin, "全局启用")
        await expect(switch).to_be_checked()
        await expect(personal).to_be_checked()
        print("Program selected and enabled by admin", flush=True)
        await settings(mobile, "OpenCode")
        await expect(
            mobile.get_by_role("switch", name="为本人启用 OpenCode", exact=True)
        ).not_to_be_checked()
        await activate(mobile, "OpenCode")
        await button(mobile, "添加连接").click()
        form = panel(mobile).locator("form")
        await form.locator("select").first.select_option("provider")
        await form.locator("select").last.select_option("deepseek")
        await form.locator("input[type=text]").first.fill("独立连接")
        await form.locator("input[type=password]").fill(secret)
        await no_storage(mobile, secret)
        await no_spill(mobile)
        await button(mobile, "保存连接").click()
        await confirm(mobile, "添加连接")
        await expect(panel(mobile).get_by_role("article")).to_contain_text(
            "独立连接", timeout=18000
        )
        await ready(mobile)
        await no_storage(mobile, secret, program)
        print("Member linked on narrow screen", flush=True)
        if edge is not None:
            # The new connection was created on localhost. The same account
            # must be able to use it from another device on a different site.
            await select(admin, "公网访问")
            await open_site(admin)
            await gated(edge)
            await edge.protect(False)
            status, headers = await edge.probe("/api/v1/projects")
            assert status == 401 and b"www-authenticate" not in headers
        desk = await browser(1280, base=device_base)
        await desk.goto(device_base + "/")
        await authenticate(desk, email, password)
        await settings(desk, "OpenCode")
        await ready(desk)
        await expect(panel(desk)).to_contain_text("独立连接")
        first = desk.locator("[data-model-group] h4 button").first
        if await first.get_attribute("aria-expanded") == "false":
            await first.click()
        await button(desk, "设为默认").first.click()
        save = button(desk, "确认默认组合")
        if await save.is_visible():
            if await save.is_disabled():
                await desk.get_by_label("默认思考强度").select_option(index=1)
            await save.click()
        await expect(button(desk, "清空默认")).to_be_visible()
        await back(desk)
        picker = desk.get_by_role("button", name="选择 Harness", exact=False).first
        if await picker.is_visible() and "OpenCode" not in await picker.inner_text():
            await picker.click()
            await desk.get_by_test_id("harness-option-opencode").click()
        # Explicitly saving an auxiliary Harness default already selects it.
        await expect(desk.get_by_text("OpenCode", exact=True).first).to_be_visible()
        print("Desktop confirmed default from own connection", flush=True)
        await desk.get_by_label("输入问题", exact=True).first.fill("native probe")
        await expect(button(desk, "发送问题")).to_be_enabled()
        await button(desk, "发送问题").click()
        await expect(
            desk.get_by_text("结果account-private-answer", exact=True).first
        ).to_be_visible(timeout=40000)
        assert (
            len(calls) == 1
            and "auth.ok" in sockets
            and "run.delta" in sockets
            and "run.status" in sockets
        )
        await no_storage(desk, secret, program)
        # A second device actively watches the same private branch. Revoking
        # the program must retire the pending answer for both without reload.
        observer = await browser(390, base=device_base)
        await observer.goto(desk.url)
        await authenticate(observer, email, password)
        await expect(
            observer.get_by_text("结果account-private-answer", exact=True).first
        ).to_be_visible()
        await select(admin, "OpenCode")
        await expect(panel(admin)).not_to_contain_text("独立连接")
        await desk.get_by_label("输入问题", exact=True).first.fill(
            "native probe revoke"
        )
        await button(desk, "发送问题").click()
        try:
            await asyncio.wait_for(in_flight.wait(), 40)
            for device in (desk, observer):
                await expect(button(device, "停止生成")).to_be_visible()
            await switch.click()
            await confirm(admin, "全局停用")
            await expect(switch).not_to_be_checked()
            await expect(personal).to_be_checked()
            await asyncio.wait_for(cancelled.wait(), 10)
        finally:
            release.set()
        for device in (desk, observer):
            await expect(device.get_by_text("已取消", exact=True).first).to_be_visible()
            await expect(button(device, "停止生成")).to_have_count(0)
            await expect(device.locator("body")).not_to_contain_text("late-probe-reply")
            await no_storage(device, secret, program)
            assert len(terminals[device]) == 1
        assert terminals[desk] == terminals[observer] and not terminals[admin]
        assert len(calls) == 2 and len(set(calls)) == 1
        await expect(panel(mobile)).to_contain_text("已全局停用")
        await no_storage(mobile, secret, program)
        assert not failures and not routes, (failures, routes)
        print("Native answer, role separation and live disable passed", flush=True)
        if edge is not None:
            assert edge.upgrades >= 2
            await asyncio.gather(desk.context.close(), observer.context.close())
            await edge.protect(True)
            await gated(edge)
            print(
                "Cross-site owner, two WSS clients and re-protection passed", flush=True
            )


@contextmanager
def configure(ui):
    keys = ui.tmp / "keys"
    keys.mkdir(mode=0o700)
    factory = browser_instance.build

    def production(**kwargs):
        kwargs["settings"].provider = "registered"
        return factory(**kwargs)

    with (
        patch.dict(
            os.environ,
            {
                "CURIOTREE_VAULT_KEY_FILE": str(keys / "vault.key"),
                "HOME": str(ui.tmp),
                "XDG_CONFIG_HOME": str(ui.tmp / "config"),
            },
        ),
        patch.object(browser_instance, "build", production),
    ):
        yield


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cutover",
        action="store_true",
        help="exercise the loopback TLS edge with a second site",
    )
    args = parser.parse_args()
    program = str(Path(os.environ["CURIOTREE_TEST_OPENCODE"]).resolve(strict=True))
    if args.cutover:
        async with laboratory(configure=configure) as (ui, edge):
            await exercise(ui, program, token(), edge=edge)
        return
    async with instance() as ui:
        with configure(ui):
            async with ui.mount():
                await exercise(ui, program, token())


if __name__ == "__main__":
    asyncio.run(main())
