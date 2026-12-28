"""PW-05/06/08. Production assets, loopback TLS and two separate visitor sessions."""

import asyncio
from urllib.parse import urlsplit

from account_browser import confirm, home, no_spill, select, settings
from browser_instance import authenticate, button, setup
from management_browser import PUBLIC, simulated_tunnel
from playwright.async_api import expect


async def share(page):
    await settings(page, "远程访问")
    await page.locator("#domain-draft").fill(PUBLIC)
    await button(page, "添加域名").click()
    await confirm(page, "添加域名")
    await page.get_by_role("switch", name="允许远程访问").click()
    await confirm(page, "允许远程访问")
    return await enable_demo(page)


async def enable_demo(page):
    await select(page, "体验模式")
    await page.get_by_label("允许体验 Fake").check()
    await page.get_by_role("checkbox", name="gpt-6-luna").check()
    switch = page.get_by_role("switch", name="体验模式")
    await switch.click()
    dialog = page.get_by_role("dialog", name="开启体验模式")
    await expect(dialog).to_contain_text("完全可信的熟人")
    await expect(dialog).to_contain_text("转发")
    await confirm(page, "开启体验模式")
    async with page.expect_response("**/admin/demo/link") as response:
        await button(page, "复制体验链接").click()
    return (await (await response.value).json())["url"]


async def visit(page, link, *, refresh=False):
    async with page.expect_response("**/auth/demo/prepare") as prepared:
        await page.goto(link)
    assert (await prepared.value).ok
    await page.wait_for_function("!!history.state?.demoIntent")
    assert not urlsplit(page.url).fragment
    if refresh:
        await page.reload()
    enter = button(page.locator("header").first, "进入体验区")
    await expect(enter).to_be_visible()
    await no_spill(page)
    await enter.click()
    await home(page)
    await no_spill(page)


async def main():
    async with simulated_tunnel() as ui:
        admin = await ui.page()
        a, b = await ui.page(), await ui.page(390, 844)
        failures = []
        for page in (admin, a, b):
            page.on("pageerror", lambda error: failures.append(type(error).__name__))
            page.on(
                "response",
                lambda r: (
                    failures.append((r.status, urlsplit(r.url).path))
                    if r.status >= 400
                    else None
                ),
            )
        await setup(ui, admin)
        await authenticate(admin, ui.email, ui.password)
        link = await share(admin)
        print("DEMO admin configured", flush=True)
        await visit(a, link, refresh=True)
        await button(a, "默认项目").hover()
        await button(a, "默认项目 的项目操作").click()
        await expect(a.get_by_role("menuitem", name="重命名项目")).to_be_visible()
        for label in ("工作目录", "开发工具"):
            await expect(a.get_by_role("menuitem", name=label)).to_have_count(0)
        await a.keyboard.press("Escape")
        await button(a, "项目").hover()
        await button(a, "新建项目").click()
        project = a.get_by_role("dialog", name="新建项目")
        await expect(project).to_be_visible()
        await expect(project).not_to_contain_text("工作目录")
        await button(project, "取消").click()
        print("DEMO unbound projects, no development controls", flush=True)
        await expect(button(a, "确认使用")).to_have_count(0)
        await a.get_by_label("输入问题", exact=True).first.fill("体验工作区问题")
        await button(a, "发送问题").click()
        await a.get_by_text("递归 🌱 是用更小的同类问题来求解。").first.wait_for()
        path = a.url
        print("DEMO first answer", flush=True)
        draft = "与下一位体验者共享的待发问题"
        async with a.expect_response(
            lambda r: r.request.method == "PATCH" and "/drafts/" in r.url
        ) as saved:
            await a.get_by_label("输入问题", exact=True).first.fill(draft)
        assert (await saved.value).ok
        async with a.expect_response("**/uploads/*/content") as uploaded:
            await a.get_by_test_id("composer-file-input").first.set_input_files(
                {
                    "name": "shared.txt",
                    "mimeType": "text/plain",
                    "buffer": b"Shared draft attachment",
                }
            )
        assert (await uploaded.value).ok
        await b.goto("https://" + PUBLIC + "/")
        await expect(b.get_by_role("link", name="登录")).to_be_visible()
        await visit(b, link)
        await b.goto(path)
        await b.get_by_text("体验工作区问题", exact=True).first.wait_for()
        await expect(b.get_by_label("输入问题", exact=True).first).to_have_value(draft)
        await expect(b.get_by_text("shared.txt", exact=True).first).to_be_visible()
        print("DEMO shared draft and pending attachment", flush=True)
        await settings(a, "模型与搜索")
        await expect(a.get_by_role("radio", name="自动审批")).to_be_checked()
        async with a.expect_response(
            lambda r: r.url.endswith("/api/v1/settings") and r.request.method == "PATCH"
        ) as saved_mode:
            await a.get_by_text("手动审批", exact=True).click()
        assert (await saved_mode.value).ok
        await expect(a.get_by_role("radio", name="手动审批")).to_be_checked()
        await settings(b, "模型与搜索")
        await expect(b.get_by_role("radio", name="自动审批")).to_be_checked()
        print("DEMO per-session manual and default approval", flush=True)
        await select(b, "我的账号")
        await expect(button(b, "修改密码")).to_be_disabled()
        await select(b, "体验模式")
        await expect(button(b, "复制体验链接")).to_be_disabled()
        await select(b, "Fake")
        await expect(button(b, "检查连接")).to_be_disabled()
        approved = admin.get_by_role("checkbox", name="gpt-6-luna")
        await approved.uncheck()
        await expect(b.get_by_text("暂无可用模型", exact=True).first).to_be_visible()
        await approved.check()
        await expect(b.get_by_text("暂无可用模型", exact=True)).to_have_count(0)
        await no_spill(b)
        assert not failures, failures
        print("DEMO shared history and disabled controls", flush=True)
        await admin.get_by_role("switch", name="体验模式").click()
        await confirm(admin, "关闭体验模式")
        for page in (a, b):
            await page.wait_for_url("https://" + PUBLIC + "/")
            await expect(page.get_by_role("link", name="登录")).to_be_visible()
        print("DEMO both sessions revoked", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
