"""PW-01/08/14. Production front end, local HTTP(S), synthetic administrator and Fake."""

import argparse
import asyncio
from urllib.parse import urlsplit

from browser_instance import authenticate, button, instance, setup
from db import uid
from playwright.async_api import expect


async def select(page, name):
    menu = button(page, "返回设置菜单")
    if await menu.is_visible():
        await menu.click()
    await page.locator("#settings-sidebar").get_by_text(name, exact=True).click()


async def settings(page, name):
    trigger = page.locator("[data-sidebar-trigger]").first
    if await trigger.is_visible():
        await trigger.click()
    account = page.get_by_test_id("sidebar-settings-section")
    await account.wait_for()
    await account.get_by_role("button", name="设置", exact=True).click()
    await page.locator("[role=dialog][aria-label=设置]").wait_for()
    await select(page, name)


async def confirm(page, title):
    dialog = page.get_by_role("dialog", name=title, exact=True)
    await button(dialog, title).click()
    await dialog.wait_for(state="hidden")


async def home(page):
    await page.get_by_role("textbox", name="输入问题").first.wait_for()


async def back(page):
    await page.go_back()
    await page.get_by_test_id("settings-page").wait_for(state="detached")
    await home(page)


async def no_spill(page):
    assert await page.evaluate(
        "()=>document.documentElement.scrollWidth <= window.innerWidth"
    )
    for element in await page.locator("form input:not([type=checkbox])").all():
        assert await element.evaluate(
            "e => parseFloat(getComputedStyle(e).fontSize)>=16 && e.clientHeight>=42"
        )


async def private_question(page, text):
    await expect(button(page, "确认当前组合")).to_have_count(0)
    await page.get_by_label("输入问题", exact=True).first.fill(text)
    await button(page, "发送问题").click()
    await page.get_by_text("递归 🌱 是用更小的同类问题来求解。").first.wait_for()
    await page.get_by_text(text, exact=True).first.wait_for()
    return page.url


async def signed_out(page):
    await page.wait_for_url("**/login")
    await page.locator("#password").wait_for()
    assert not await page.get_by_test_id("settings-page").count()
    assert not await page.get_by_test_id("sidebar-settings-section").count()


async def two_tabs(ui, page):
    tab = await page.context.new_page()
    await tab.goto(ui.base + "/")
    await tab.locator('header a[href="/app"]').click()
    await home(tab)
    assert tab.url == ui.base + "/app"
    updates = []
    page.context.on(
        "request",
        lambda req: (
            updates.append(req.method)
            if urlsplit(req.url).path == "/api/v1/auth/refresh"
            else None
        ),
    )
    ui.clock.offset += 901
    await asyncio.gather(page.reload(), tab.reload())
    await asyncio.gather(home(page), home(tab))
    assert updates == ["POST"], updates
    field = tab.get_by_label("输入问题", exact=True).first
    await field.fill("不应丢失的输入")
    await page.context.set_offline(True)
    await expect(field).to_be_visible()
    await page.context.set_offline(False)
    await expect(field).to_be_visible()
    await expect(field).to_have_value("不应丢失的输入")
    await settings(tab, "我的账号")
    await button(tab, "退出 Curio").click()
    await confirm(tab, "退出 Curio")
    await asyncio.gather(signed_out(page), signed_out(tab))
    return tab


async def exercise(ui):
    admin = await ui.page()
    unexpected = []
    requests = []
    admin.on("pageerror", lambda e: unexpected.append(e.name))
    admin.on("request", lambda req: requests.append(urlsplit(req.url).path))
    await setup(ui, admin)
    assert all(
        path in {"/api/v1/auth/session", "/api/v1/auth/setup"}
        for path in requests
        if path.startswith("/api/")
    )
    print("MU-01 local claim, guest allowlist passed", flush=True)
    await authenticate(admin, ui.email, ui.password)
    await settings(admin, "体验模式")
    await expect(admin.get_by_role("switch", name="体验模式")).not_to_be_checked()
    await expect(admin.get_by_text("用户管理", exact=True)).to_have_count(0)
    await select(admin, "安全")
    await expect(admin.get_by_role("switch", name="沙箱")).to_have_count(0)
    assert not set(requests).intersection(
        {"/api/v1/security/sandbox", "/api/v1/admin/users", "/api/v1/admin/invitations"}
    )
    print("PW-01 personal settings and sharing entry passed", flush=True)
    a = await ui.page(360, 700)
    a.on("pageerror", lambda e: unexpected.append(e.name))
    for path in ("/register", "/recover"):
        await a.goto(ui.base + path + "?code=retired#fragment")
        await signed_out(a)
        await expect(a.locator("#invite-code, #recovery-code")).to_have_count(0)
        await expect(a.get_by_role("link", name="注册")).to_have_count(0)
        await no_spill(a)
    await button(a, "忘记密码").click()
    await expect(a.locator("#admin-reset-help")).to_contain_text("停止服务")
    await authenticate(a, ui.email, ui.password, remember=False)
    cookies = await a.context.cookies()
    assert cookies and all(
        c["httpOnly"]
        and c["secure"] == ui.tls.https
        and c["sameSite"] == "Lax"
        and c["expires"] == -1
        for c in cookies
    )
    await settings(a, "我的账号")
    await a.get_by_text(ui.email, exact=True).wait_for()
    await select(a, "Fake")
    personal = a.get_by_role("switch", name="为我启用 Fake")
    await expect(personal).to_be_checked()
    await expect(personal).to_be_disabled()
    await expect(a.get_by_role("switch", name="全局启用 Fake")).to_have_count(0)
    await select(a, "模型与搜索")
    await expect(a.get_by_role("radio", name="自动审批")).to_be_checked()
    await expect(button(a, "开启自动审批")).to_have_count(0)
    search = a.get_by_role("switch", name="切换按需联网搜索")
    start = await search.is_checked()
    async with a.expect_response(
        lambda r: r.url.endswith("/api/v1/settings") and r.request.method == "PATCH"
    ) as saved:
        await search.tap()
    assert (await saved.value).status == 200
    await expect(search).to_be_checked(checked=not start)
    await no_spill(a)
    print("MU-04 narrow screen, personal settings passed", flush=True)
    await back(a)
    alpha = "PRIVATE-A-" + uid()
    private_path = await private_question(a, alpha)
    b = await ui.page()
    b.on("pageerror", lambda e: unexpected.append(e.name))
    await b.goto(private_path)
    await signed_out(b)
    assert alpha not in await b.locator("body").inner_text()
    await authenticate(b, ui.email, ui.password)
    await b.get_by_text(alpha, exact=True).first.wait_for()
    assert b.url == private_path
    print("PW-14 shared history and private deep link passed", flush=True)
    tab = await two_tabs(ui, a)
    print(
        "MU-05 concurrent refresh, offline editing and paired exit passed", flush=True
    )
    await authenticate(tab, ui.email, ui.password)
    await home(a)
    assert not await a.evaluate(
        "(tokens)=>tokens.some(s => [localStorage,sessionStorage].some(store => JSON.stringify(store).includes(s)))",
        [ui.password, alpha, "不应丢失的输入"],
    )
    await admin.reload()
    await home(admin)
    await settings(admin, "我的账号")
    await button(admin, "退出全部设备").click()
    await confirm(admin, "退出全部设备")
    await asyncio.gather(*(signed_out(page) for page in (tab, a, b, admin)))
    assert "/api/v1/auth/reauth" not in requests
    print("PW-01 all devices revoked", flush=True)
    assert not unexpected, unexpected


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--http", action="store_true", help="Use local HTTP without a CA"
    )
    args = parser.parse_args()
    async with instance(https=not args.http) as ui, ui.mount():
        print("Chromium", ui.browser.version, flush=True)
        await exercise(ui)


if __name__ == "__main__":
    asyncio.run(main())
