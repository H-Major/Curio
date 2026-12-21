"""Personal connection UI on verified loopback TLS, real auth, private test vault.

The driver is a synthetic substitute for the external providers. This checks
browser behaviour and routing only. It cannot certify a native program (MU-07).
"""

import argparse
import asyncio
import os
from functools import partial
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import browser_instance
from account_browser import confirm, enroll, issue, no_spill, select, settings
from browser_instance import authenticate, button, instance, setup
from personal_driver import URLS, enable_driver
from playwright.async_api import expect

from identity.security import token


def panel(page):
    return page.get_by_test_id("settings-page").locator(".account-panel").first


async def ready(page):
    await expect(panel(page)).to_have_attribute("aria-busy", "false")
    await expect(
        panel(page).get_by_role("heading", name="连接", exact=True)
    ).to_be_visible()
    await expect(panel(page)).not_to_contain_text("全局管理")
    await expect(panel(page)).not_to_contain_text("复用主机")


async def disconnect(page):
    await expect(button(page, "断开连接")).to_have_count(0)
    await panel(page).get_by_role("button", name="管理连接 ").click()
    await button(page, "断开连接").click()
    await confirm(page, "断开连接")
    await ready(page)
    await expect(panel(page).get_by_role("article")).to_have_count(0)


async def activate(page, title):
    await ready(page)
    personal = page.get_by_role("switch", name="为本人启用 " + title, exact=True)
    if not await personal.is_checked():
        await personal.click()
        await confirm(page, "为本人启用")
        await expect(personal).to_be_checked()
    await ready(page)


async def ordinary(ui, admin, local, email):
    pwd = token()
    invite = await issue(admin, "邀请码")
    await enroll(ui, local, email, pwd, invite)
    await authenticate(local, email, pwd)
    return local, pwd


async def no_storage(page, *materials):
    payload = await page.evaluate(
        "()=>JSON.stringify([location.href,history.state,localStorage,sessionStorage,document.body.innerHTML])"
    )
    assert not any(value in payload for value in materials)


async def key(page, title, kind, alias):
    await activate(page, title)
    await button(page, "添加连接").click()
    await panel(page).locator("select").first.select_option(kind)
    form = panel(page).locator("form")
    await form.locator("input[type=text]").first.fill(alias)
    value = token()
    await form.locator("input[type=password]").fill(value)
    await no_storage(page, value)
    await no_spill(page)
    await button(page, "保存连接").click()
    await confirm(page, "添加连接")
    await ready(page)
    await expect(panel(page).get_by_role("article")).to_contain_text(alias)
    await no_storage(page, value)
    await expect(button(page, "允许跨设备使用")).to_have_count(0)


async def codex_notice(page):
    form = panel(page).locator("form")
    note = form.get_by_role("note")
    await expect(note).to_contain_text("无需开启设备代码登录")
    await button(form, "改用设备代码登录").click()
    await expect(note).to_contain_text("设置 → 安全")
    await expect(note).to_contain_text("切勿与他人分享设备代码")
    assert await note.evaluate("e => e.scrollWidth <= e.clientWidth")
    await no_spill(page)
    await form.locator("select").select_option("api_key")
    await expect(note).to_have_count(0)
    await form.locator("select").select_option("login")
    await expect(note).to_be_visible()
    await button(form, "改用网页登录").click()
    await expect(note).to_contain_text("无需开启设备代码登录")


async def popup_login(page, target):
    async with page.expect_popup() as pending:
        await confirm(page, "开始授权")
    popup = await pending.value
    await expect(popup.locator("body")).to_have_text("Synthetic sign-in")
    assert popup.url == target and await popup.evaluate("window.opener === null")
    assert not await popup.evaluate("document.referrer")
    await popup.close()
    await page.bring_to_front()
    await expect(panel(page).locator("code")).to_have_count(0)
    return panel(page).get_by_role("link", name="手动打开登录页", exact=False)


async def codex_keys(page, desktop, driver):
    """Create and explicitly replace one account's key without echoing either."""
    created = None
    keys = []
    for action in ("添加连接", "替换连接"):
        await button(page, action).click()
        form = panel(page).locator("form")
        methods = form.locator("select")
        if created:
            await expect(methods).to_have_value("api_key")
        else:
            await methods.select_option("api_key")
        await expect(form).to_contain_text("OpenAI 官方 API")
        secret = form.locator("input[type=password]")
        await expect(secret).to_have_value("")
        keys.append(token())
        await secret.fill(keys[-1])
        await no_spill(page)
        await no_storage(page, *keys)
        await button(page, "保存连接").click()
        async with page.expect_response(
            lambda r: (
                urlsplit(r.url).path == "/api/v1/connection/codex/connections"
                and r.request.method == "POST"
            )
        ) as saved:
            await confirm(page, action)
        response = await saved.value
        assert response.status == 200
        assert response.request.post_data_json.get("replace_id") == created
        returned = await response.text()
        assert not any(value in returned for value in keys)
        (connection,) = (await response.json())["connections"]
        assert connection["method"] == "api_key" and connection["id"] != created
        created = connection["id"]
        await ready(page)
        await expect(panel(page).get_by_role("article")).to_contain_text("API Key")
        await expect(button(page, "添加连接")).to_have_count(0)
        await no_storage(page, *keys)
    # Cancel a browser-based replacement on another device without losing the key.
    await button(desktop, "刷新设置").click()
    await ready(desktop)
    await button(desktop, "替换连接").click()
    await panel(desktop).locator("form select").select_option("login")
    await button(desktop, "继续授权").click()
    link = await popup_login(desktop, driver.browser_url)
    await expect(link).to_have_attribute("href", driver.browser_url)
    await button(desktop, "取消授权").click()
    await ready(desktop)
    await expect(panel(desktop).get_by_role("article")).to_contain_text("API Key")
    await no_storage(desktop, driver.browser_url, *keys)
    await disconnect(page)
    await no_storage(page, *keys)


async def login(page, driver, title, harness):
    driver.resume.clear()
    await select(page, title)
    await activate(page, title)
    await button(page, "添加连接").click()
    if harness == "codex":
        await codex_notice(page)
    else:
        await panel(page).locator("form input[type=text]").fill("合成授权")
    await button(page, "继续授权").click()
    target = URLS[harness]
    if harness == "codex":
        target = driver.browser_url
        link = await popup_login(page, target)
    else:
        await confirm(page, "开始授权")
        link = panel(page).get_by_role("link", name="在官方页面授权", exact=False)
    await expect(link).to_have_attribute("href", target)
    await expect(link).to_have_attribute("referrerpolicy", "no-referrer")
    await expect(link).to_have_attribute("rel", "noopener noreferrer")
    if harness == "opencode":
        await expect(panel(page).locator("code")).to_have_text("ABCD-1234")
    code = token()
    driver.resume.set()
    if harness == "antigravity":
        state = parse_qs(urlsplit(URLS[harness]).query)["state"][0]
        callback = "https://antigravity.google/oauth-callback?" + urlencode(
            {"state": state, "code": code}
        )
        await panel(page).locator("input[type=password]").fill(callback)
        await button(page, "提交回调链接").click()
    else:
        await button(page, "刷新授权状态").click()
        if harness == "dsh":
            await expect(panel(page)).to_contain_text("u***@example.invalid")
            await button(page, "确认使用此账号").click()
    await expect(panel(page)).to_contain_text("授权已完成")
    await ready(page)
    await expect(panel(page).get_by_role("article")).to_have_count(1)
    await no_storage(page, target, "ABCD-1234", code)
    await disconnect(page)


async def exercise(ui):
    driver = enable_driver(ui.app)
    errors = []
    member_requests = []

    async def restricted(width, *, owner=False):
        page = await ui.page(width, 740)
        page.on("pageerror", lambda error: errors.append(error.name))

        async def same_instance(route):
            if route.request.url == driver.browser_url:
                assert not route.request.headers.get("referer")
                await route.fulfill(content_type="text/html", body="Synthetic sign-in")
                return
            if not route.request.url.startswith(ui.base + "/"):
                errors.append("external-request")
                await route.abort()
                return
            path = urlsplit(route.request.url).path
            if not owner:
                member_requests.append(path)
            await route.continue_()

        await page.context.route("**/*", same_instance)
        return page

    admin = await restricted(1280, owner=True)
    await setup(ui, admin)
    await authenticate(admin, ui.email, ui.password)
    await settings(admin, "用户管理")
    access = admin.get_by_role("switch", name="开放普通用户注册、登录")
    await access.click()
    await confirm(admin, "开放普通用户访问")
    await expect(access).to_be_checked()
    alice = "one@example.invalid"
    a, password = await ordinary(ui, admin, await restricted(360), alice)
    await settings(a, "OpenCode")
    await key(a, "OpenCode", "console", "移动设备连接")
    desktop = await restricted(1280)
    await desktop.goto(ui.base + "/")
    await authenticate(desktop, alice, password)
    await settings(desktop, "OpenCode")
    await ready(desktop)
    await expect(panel(desktop)).to_contain_text("移动设备连接")

    b, _ = await ordinary(ui, admin, await restricted(1280), "two@example.invalid")
    await settings(b, "OpenCode")
    await activate(b, "OpenCode")
    await expect(panel(b)).not_to_contain_text("移动设备连接")
    await key(b, "OpenCode", "console", "第二人连接")
    await disconnect(desktop)
    await button(a, "刷新设置").click()
    await expect(panel(a).get_by_role("article")).to_have_count(0)
    await button(b, "刷新设置").click()
    await expect(panel(b)).to_contain_text("第二人连接")
    print(
        "Personal keys, mobile layout, same-user devices and account boundaries passed"
    )
    for title, harness in (
        ("Codex", "codex"),
        ("OpenCode", "opencode"),
        ("Antigravity", "antigravity"),
        ("DeepSeek Harness", "dsh"),
    ):
        await login(a, driver, title, harness)
        print(f"{title} synthetic subscription passed")
        if harness == "codex":
            await select(desktop, title)
            await activate(desktop, title)
            await button(desktop, "添加连接").click()
            await codex_notice(desktop)
            await button(desktop, "改用设备代码登录").click()
            driver.resume.clear()
            await button(desktop, "继续授权").click()
            await confirm(desktop, "开始授权")
            await expect(panel(desktop).locator("code")).to_have_text("ABCD-1234")
            await button(desktop, "取消授权").click()
            await ready(desktop)
            await no_storage(desktop, URLS["codex"], "ABCD-1234")
            print("Codex local popup, manual link and device login passed")
            await codex_keys(a, desktop, driver)
            print(
                "Codex mobile key changes and cancelled desktop OAuth replacement passed"
            )
    assert not any(
        path.startswith("/api/v1/admin/") or "/program" in path or "/versions" in path
        for path in member_requests
    )
    assert not errors
    print("No program or management requests from ordinary users")


async def main(dist):
    async with instance() as ui:
        keys = ui.tmp / "keys"
        keys.mkdir(mode=0o700)
        os.environ["CURIOTREE_VAULT_KEY_FILE"] = str(keys / "vault.key")
        os.environ["HOME"] = str(ui.tmp)
        os.environ["XDG_CONFIG_HOME"] = str(ui.tmp / "config")
        with patch.object(
            browser_instance, "build", partial(browser_instance.build, dist=dist)
        ):
            async with ui.mount():
                await exercise(ui)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dist",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "app/frontend/dist",
    )
    asyncio.run(main(parser.parse_args().dist))
