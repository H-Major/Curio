"""MU-01 through MU-05. Use the production front end, real TLS, synthetic users and Fake."""

import asyncio
from urllib.parse import urlsplit

from browser_instance import authenticate, button, instance, setup
from playwright.async_api import expect

from db import uid
from identity.security import token


async def select(page, name):
    menu = button(page, "打开设置分类")
    if await menu.is_visible():
        await menu.click()
    await page.locator("#settings-sidebar").get_by_text(name, exact=True).click()


async def settings(page, name):
    trigger = page.locator("[data-sidebar-trigger]").first
    if await trigger.is_visible():
        await trigger.click()
    await page.get_by_test_id("sidebar-settings-section").get_by_role("button").click()
    await page.locator("[role=dialog][aria-label=设置]").wait_for()
    await select(page, name)


async def confirm(page, title):
    dialog = page.get_by_role("dialog", name=title, exact=True)
    await button(dialog, title).click()
    await dialog.wait_for(state="hidden")


async def issue(page, title):
    await button(page, "生成" + title).click()
    await confirm(page, "生成" + title)
    reveal = page.get_by_role("dialog", name=title, exact=True)
    code = await reveal.locator("code").inner_text()
    assert len(code) == 43
    await button(reveal, "关闭").click()
    assert code not in await page.locator("body").inner_text()
    return code


async def enroll(ui, member, email, password, invite):
    await member.goto(ui.base + f"/trees/{uid()}/branches/{uid()}")
    await member.wait_for_url(ui.base + "/login")
    await member.get_by_role("link", name="有邀请码？注册").click()
    await member.locator("#invite-code").wait_for()
    await no_spill(member)
    await member.locator("#email").fill(email)
    await member.locator("#password").fill(password)
    await member.locator("#password-confirm").fill(password)
    await member.locator("#invite-code").fill(invite)
    await button(member, "注册").click()
    await member.get_by_text("注册成功，请登录。").wait_for()
    await expect(member.locator("#password")).to_have_value("")


async def home(page):
    await page.get_by_role("textbox", name="输入问题").first.wait_for()
    await expect(page.locator("html")).not_to_have_attribute("data-curio-covered", "")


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
    await button(page, "确认当前组合").click()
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


async def recover(ui, admin, a, email):
    await button(admin, "刷新").click()
    await admin.get_by_text(email, exact=True).wait_for()
    code = await issue(admin, "恢复码")
    device = await ui.page(375, 620)
    password = token()
    await device.goto(ui.base + "/recover")
    await device.locator("#recovery-code").wait_for()
    await no_spill(device)
    await device.locator("#email").fill(email)
    await device.locator("#recovery-code").fill(code)
    await device.locator("#password").fill(password)
    await device.locator("#password-confirm").fill(password)
    await button(device, "重设密码").click()
    await device.get_by_text("密码已重设，请使用新密码登录。").wait_for()
    await signed_out(a)
    await authenticate(device, email, password, remember=False)
    cookies = await device.context.cookies()
    assert all(
        c["httpOnly"] and c["secure"] and c["sameSite"] == "Lax" for c in cookies
    )
    assert all(c["expires"] == -1 for c in cookies)
    await device.context.close()
    return password


async def two_tabs(ui, page):
    tab = await page.context.new_page()
    await tab.goto(ui.base + "/")
    await home(tab)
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
    await expect(tab.locator("html")).to_have_attribute("data-curio-covered", "")
    await expect(field).to_be_hidden()
    await page.context.set_offline(False)
    await expect(field).to_be_visible()
    await expect(field).to_have_value("不应丢失的输入")
    await settings(tab, "我的账号")
    await button(tab, "退出 CurioTree").click()
    await confirm(tab, "退出 CurioTree")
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
    await settings(admin, "用户管理")
    access = admin.get_by_role("switch", name="开放普通用户注册、登录")
    await access.click()
    await confirm(admin, "开放普通用户访问")
    await expect(access).to_be_checked()
    invitation = await issue(admin, "邀请码")
    print("MU-02 access and single-use issue passed", flush=True)
    a = await ui.page(360, 700)
    a.on("pageerror", lambda e: unexpected.append(e.name))
    email = "alpha@example.org"
    password = token()
    await enroll(ui, a, email, password, invitation)
    await authenticate(a, email, password)
    await settings(a, "我的账号")
    await a.get_by_text(email, exact=True).wait_for()
    for title in ("用户管理", "安全", "公网访问", "安全审计"):
        assert (
            not await a.locator("#settings-sidebar")
            .get_by_text(title, exact=True)
            .count()
        )
    await select(a, "Fake")
    await expect(a.get_by_role("switch", name="为本人启用 Fake")).to_be_checked()
    await expect(a.get_by_role("switch", name="为本人启用 Fake")).to_be_disabled()
    await expect(a.get_by_role("switch", name="全局启用 Fake")).to_have_count(0)
    await select(a, "模型与搜索")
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
    assert alpha not in await admin.locator("body").inner_text()
    password = await recover(ui, admin, a, email)
    print("MU-02 recovery by email and code, session revocation passed", flush=True)
    await a.goto(private_path)
    await authenticate(a, email, password)
    await a.get_by_text(alpha, exact=True).first.wait_for()
    assert a.url == private_path
    invitation = await issue(admin, "邀请码")
    b = await ui.page()
    b.on("pageerror", lambda e: unexpected.append(e.name))
    other = "beta@example.org"
    b_password = token()
    await enroll(ui, b, other, b_password, invitation)
    await authenticate(b, other, b_password)
    beta = "PRIVATE-B-" + uid()
    await private_question(b, beta)
    assert alpha not in await b.locator("body").inner_text()
    assert beta not in await a.locator("body").inner_text()
    await b.goto(private_path)
    await home(b)
    assert b.url != private_path and alpha not in await b.locator("body").inner_text()
    print("MU-04 separate answers, restored link, foreign deep link denied", flush=True)
    tab = await two_tabs(ui, a)
    print(
        "MU-05 concurrent refresh, offline editing and paired exit passed", flush=True
    )
    await authenticate(tab, other, b_password)
    await home(a)
    await a.go_back()
    await home(a)
    assert alpha not in await a.locator("body").inner_text()
    assert "不应丢失的输入" not in await a.locator("body").inner_text()
    assert not await a.evaluate(
        "(tokens)=>tokens.some(s => [localStorage,sessionStorage].some(store => JSON.stringify(store).includes(s)))",
        [password, b_password, invitation, alpha, beta, "不应丢失的输入"],
    )
    await admin.reload()
    await home(admin)
    await settings(admin, "用户管理")
    await access.click()
    # The server has advanced 901 s. The UI still believes its five-minute
    # window is open. The first confirmation must fail with no state change.
    async with admin.expect_response(
        lambda res: res.url.endswith("/admin/policy") and res.request.method == "PATCH"
    ) as response:
        await confirm(admin, "关闭普通用户访问")
    rejected = await response.value
    assert (
        rejected.status == 403 and (await rejected.json())["code"] == "REAUTH_REQUIRED"
    )
    await expect(access).to_be_checked()
    await access.click()
    await admin.locator("#reauth-password").fill(ui.password)
    await button(admin, "验证密码").click()
    await confirm(admin, "关闭普通用户访问")
    await expect(access).not_to_be_checked()
    await asyncio.gather(signed_out(tab), signed_out(a), signed_out(b))
    await a.get_by_text("普通用户访问已关闭").wait_for()
    await expect(button(admin, "刷新")).to_be_enabled()
    print("MU-03 all member devices revoked, administrator retained", flush=True)
    assert not unexpected, unexpected


async def main():
    async with instance() as ui, ui.mount():
        print("Chromium", ui.browser.version, flush=True)
        await exercise(ui)


if __name__ == "__main__":
    asyncio.run(main())
