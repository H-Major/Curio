"""MU-03, MU-05–07, MU-09, MU-10 with real TLS and an isolated loopback relay."""

import asyncio
import socket
from contextlib import asynccontextmanager
from unittest.mock import patch
from urllib.parse import urlsplit

from account_browser import confirm, enroll, issue, select, settings
from browser_instance import authenticate, button, instance, setup
from playwright.async_api import expect

from identity.security import token
from listeners import bind

PUBLIC = "remote.example.invalid"
SERVICE = "models.example.invalid"


@asynccontextmanager
async def simulated_tunnel():
    """Terminate TLS and relay bytes without adding proxy headers."""
    with bind(46980, strict=False) as edge, bind(46880, strict=False) as tunnel:
        route = (PUBLIC, edge.getsockname()[1])
        upstream = tunnel.getsockname()[1]
        active = set()

        async def pipe(source, destination):
            try:
                while data := await source.read(65536):
                    destination.write(data)
                    await destination.drain()
            except ConnectionError:
                pass
            finally:
                destination.close()

        async def connect(reader, writer):
            task = asyncio.current_task()
            active.add(task)
            try:
                local, service = await asyncio.open_connection("127.0.0.1", upstream)
                await asyncio.gather(pipe(reader, service), pipe(local, writer))
            finally:
                # Chromium may keep a preconnected TLS socket open until its
                # own context closes. The fixture exits before that context.
                writer.transport.abort()
                active.discard(task)

        async with instance(public_entry=route) as ui, ui.mount(tunnel=tunnel):
            relay = await asyncio.start_server(connect, sock=edge, ssl=ui.public_tls)
            try:
                yield ui
            finally:
                relay.close()
                for task in active:
                    task.cancel()
                await asyncio.gather(*active, return_exceptions=True)
                await relay.wait_closed()


async def interlock(page):
    await settings(page, "安全")
    await expect(
        page.get_by_role("heading", name="本机沙箱组件与下载线路")
    ).to_be_visible()
    await expect(button(page, "检测沙箱组件")).to_be_visible()
    sandbox = page.get_by_role("switch", name="沙箱")
    await expect(sandbox).to_be_checked()
    await sandbox.click()
    await confirm(page, "关闭沙箱")
    await expect(sandbox).not_to_be_checked()
    await select(page, "用户管理")
    access = page.get_by_role("switch", name="开放普通用户注册、登录")
    await expect(access).to_be_disabled()
    await button(page, "前往安全设置").click()
    await expect(sandbox).to_be_focused()
    await sandbox.click()
    await confirm(page, "启用沙箱")
    await expect(sandbox).to_be_checked()
    await select(page, "用户管理")
    await access.click()
    dialog = page.get_by_role("dialog", name="开放普通用户访问")
    await expect(button(dialog, "取消")).to_be_focused()
    await expect(dialog).to_contain_text("首次开放")
    await confirm(page, "开放普通用户访问")
    await expect(access).to_be_checked()
    await select(page, "安全")
    await expect(sandbox).to_be_disabled()
    await button(page, "前往用户管理").click()
    await expect(access).to_be_focused()


async def members(ui, page):
    invite = await issue(page, "邀请码")
    email, password = "learner@example.invalid", token()
    user = await ui.page(360, 700)
    await enroll(ui, user, email, password, invite)
    await authenticate(user, email, password)
    await button(page, "刷新").click()
    row = page.get_by_role("listitem").filter(has_text=email)
    for action, result in [
        ("禁用用户", "已禁用"),
        ("启用用户", "已启用"),
        ("删除用户", "删除截止"),
        ("撤销删除", "已禁用"),
    ]:
        await button(row, action).click()
        if action == "删除用户":
            dialog = page.get_by_role("dialog", name=action)
            await expect(dialog).to_contain_text(email)
            await expect(dialog).to_contain_text("7 天")
        await confirm(page, action)
        await expect(row).to_contain_text(result)
        if action == "禁用用户":
            await user.wait_for_url(ui.base + "/login")


async def endpoints(page):
    await select(page, "安全")
    await page.get_by_label("端点所属 Harness").select_option("opencode")
    field = page.locator("#endpoint-url")
    await field.fill("https://127.0.0.1/v1")
    await button(page, "批准端点").click()
    await confirm(page, "批准端点")
    await page.get_by_text("请检查填写的信息", exact=False).wait_for()
    target = f"https://{SERVICE}/v1"
    await field.fill(target)
    await button(page, "批准端点").click()
    loop = asyncio.get_running_loop()
    resolve = loop.getaddrinfo

    async def fixture(host, port, **kwargs):
        if host == SERVICE:
            # Supply only a synthetic DNS answer. No connection is made to this address.
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))
            ]
        return await resolve(host, port, **kwargs)

    with patch.object(loop, "getaddrinfo", fixture):
        await confirm(page, "批准端点")
    row = page.get_by_role("listitem").filter(has_text=target)
    await button(row, "撤销批准").click()
    await confirm(page, "撤销批准")
    await expect(row).to_have_count(0)
    await select(page, "安全审计")
    await page.get_by_text("撤销端点", exact=False).wait_for()


async def public_access(ui, page):
    await select(page, "公网访问")
    await page.locator("#domain-draft").fill(PUBLIC)
    await button(page, "添加域名").click()
    await confirm(page, "添加域名")
    access = page.get_by_role("switch", name="开放公网访问")
    await access.click()
    await confirm(page, "开放公网访问")
    await expect(access).to_be_checked()
    remote = await ui.page(360, 700)
    paths = []
    remote.on("request", lambda req: paths.append(urlsplit(req.url).path))
    await remote.goto("https://" + PUBLIC + "/")
    await authenticate(remote, ui.email, ui.password)
    ui.clock.offset += 301
    await settings(remote, "安全")
    await expect(remote.get_by_role("switch", name="沙箱")).to_be_disabled()
    await expect(remote.get_by_text("本机沙箱组件与下载线路")).to_have_count(0)
    await expect(remote.locator("#endpoint-url")).to_have_count(0)
    assert "公网访问" not in await remote.locator("#settings-sidebar").text_content()
    await select(remote, "用户管理")
    await remote.get_by_role("switch", name="开放普通用户注册、登录").wait_for()
    await issue(remote, "邀请码")
    assert "/api/v1/auth/reauth" not in paths
    assert await remote.locator("[data-testid=settings-page] main").evaluate(
        "el => el.scrollWidth <= el.clientWidth"
    )
    assert not set(paths).intersection(
        {
            "/api/v1/admin/endpoints",
            "/api/v1/admin/network",
            "/api/v1/security/sandbox",
            "/api/v1/settings/public-domains",
        }
    )
    await button(page, "删除").click()
    await confirm(page, "删除域名")
    await expect(access).not_to_be_checked()
    await expect(remote.get_by_test_id("settings-page")).not_to_be_visible()
    await remote.context.close()


async def personal_backup(page):
    await select(page, "数据备份与恢复")
    await button(page, "立即备份").click()
    restore = button(page, "恢复此备份")
    await restore.click()
    dialog = page.get_by_role("dialog", name="恢复我的备份")
    await expect(dialog).to_contain_text("登录、凭据和系统策略不会改变")
    await expect(button(dialog, "取消")).to_be_focused()
    await button(dialog, "取消").click()
    await restore.click()
    async with page.expect_response(
        lambda response: (
            response.url.endswith("/restore") and response.request.method == "POST"
        )
    ) as request:
        await button(dialog, "确认覆盖恢复").click()
    assert (await request.value).status == 200
    await page.get_by_test_id("settings-page").wait_for(state="hidden")
    await settings(page, "用户管理")
    await expect(
        page.get_by_role("switch", name="开放普通用户注册、登录")
    ).to_be_checked()


async def password_and_logout(ui, page):
    await select(page, "我的账号")
    await button(page, "修改密码").click()
    new = token()
    await expect(page.locator("#account-password-0")).to_have_count(0)
    for index in (1, 2):
        await page.locator(f"#account-password-{index}").fill(new)
    await button(page, "保存新密码").click()
    await confirm(page, "确认修改密码")
    await page.wait_for_url(ui.base + "/login")
    await authenticate(page, ui.email, new)
    await settings(page, "我的账号")
    await button(page, "退出 CurioTree").click()
    await confirm(page, "退出 CurioTree")
    await page.wait_for_url(ui.base + "/login")


async def main():
    async with simulated_tunnel() as ui:
        page = await ui.page()
        unexpected = []
        page.on("pageerror", lambda error: unexpected.append(error.name))
        # Both browsers see an expired five-minute window at login. Advance
        # the server too once the second administrator session is established.
        ui.clock.offset = -301
        await setup(ui, page)
        await authenticate(page, ui.email, ui.password)
        await interlock(page)
        print("MU-03 sandbox interlock, focus and access passed", flush=True)
        await members(ui, page)
        print("MU-10 disable, enable, deletion and undo passed", flush=True)
        await endpoints(page)
        print("MU-07 controlled DNS, endpoint approval and audit passed", flush=True)
        await public_access(ui, page)
        print("MU-09 remote narrow-screen admin restrictions passed", flush=True)
        await personal_backup(page)
        print("MU-06 personal backup, restore and management retained", flush=True)
        await password_and_logout(ui, page)
        print("MU-05 password change, re-login and logout passed", flush=True)
        assert not unexpected, unexpected


if __name__ == "__main__":
    asyncio.run(main())
