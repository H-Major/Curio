"""MU-02, MU-04, MU-05 in a real browser. Only loopback HTTPS and synthetic data."""

import asyncio
from urllib.parse import urlsplit

from account_browser import (
    confirm,
    home,
    private_question,
    select,
    settings,
    signed_out,
)
from browser_instance import authenticate, button, instance, setup
from playwright.async_api import expect

from db import uid


async def lost_invitation(page):
    await settings(page, "用户管理")
    await page.get_by_role("switch", name="开放普通用户注册、登录").click()
    await confirm(page, "开放普通用户访问")
    posts = []

    cdp = await page.context.new_cdp_session(page)

    async def drop_response(event):
        key = {"requestId": event["requestId"]}
        if event["request"]["method"] == "POST":
            posts.append(event["responseStatusCode"])
            await cdp.send(
                "Fetch.failRequest", {**key, "errorReason": "ConnectionReset"}
            )
        else:
            await cdp.send("Fetch.continueResponse", key)

    cdp.on("Fetch.requestPaused", drop_response)
    await cdp.send(
        "Fetch.enable",
        {
            "patterns": [
                {"urlPattern": "*/api/v1/admin/invitations", "requestStage": "Response"}
            ]
        },
    )
    try:
        await button(page, "生成邀请码").click()
        await confirm(page, "生成邀请码")
        await page.get_by_text("暂时无法确认登录状态", exact=False).wait_for()
        await button(page, "重试").click()
        await page.get_by_text("提交结果不明", exact=False).wait_for()
        await expect(button(page, "作废邀请码")).to_have_count(1)
        assert not await page.get_by_role("dialog", name="邀请码", exact=True).count()
        await button(page, "作废邀请码").click()
        await confirm(page, "作废邀请码")
        await expect(button(page, "作废邀请码")).to_have_count(0)
        assert posts == [201]
    finally:
        await cdp.detach()
    print(
        "MU-02 committed issue, lost response, readback, revoke, no replay", flush=True
    )


async def harness(page):
    await select(page, "fake")
    all_users = page.get_by_role("switch", name="全局启用 Fake")
    personal = page.get_by_role("switch", name="为本人启用 Fake")
    await expect(all_users).to_be_checked()
    await expect(personal).to_be_checked()
    await personal.click()
    await confirm(page, "为本人停用")
    await expect(personal).not_to_be_checked()
    await expect(all_users).to_be_checked()
    await all_users.click()
    await confirm(page, "全局停用")
    await expect(personal).to_be_disabled()
    await expect(all_users).not_to_be_checked()
    await all_users.click()
    await confirm(page, "全局启用")
    await expect(personal).to_be_enabled()
    await expect(personal).not_to_be_checked()
    await personal.click()
    await confirm(page, "为本人启用")
    await expect(personal).to_be_checked()
    print("MU-04 personal and global switches preserve individual choices", flush=True)


async def delayed_composer(ui, page, private):
    """Keep unsent text, never the send intent, across a late tree creation."""
    await page.goto(ui.base + "/")
    await home(page)
    submitted = []
    held, resume = asyncio.Event(), asyncio.Event()

    async def pause(route):
        if route.request.method == "POST":
            held.set()
            await resume.wait()
        await route.continue_()

    pattern = "**/api/v1/trees"
    await page.route(pattern, pause)
    page.on(
        "request",
        lambda req: (
            submitted.append(req.method)
            if req.method == "POST" and urlsplit(req.url).path.endswith("/questions")
            else None
        ),
    )
    pending = page.get_by_test_id("pending-session")
    text = "UNSENT-" + uid()
    try:
        await page.get_by_label("输入问题", exact=True).first.fill(text)
        await button(page, "发送问题").click()
        await asyncio.wait_for(held.wait(), 6)
        await expect(pending.locator("textarea")).to_have_value(text)
        await page.locator("#branch-row-" + private.rsplit("/", 1)[-1]).click()
        await page.wait_for_url(private)
        await expect(pending).to_have_count(0)
        async with page.expect_response(
            lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/trees")
        ) as created:
            resume.set()
        assert (await created.value).ok
        await button(page, "新建对话树").click()
        await page.wait_for_url(lambda url: url != private and "/branches/" in url)
        await expect(pending).to_have_count(0)
        await expect(page.get_by_label("输入问题", exact=True).first).to_have_value(
            text
        )
        assert not submitted
    finally:
        resume.set()
        await page.unroute(pattern, pause)
    print("PJ-03a, LAT-06 delayed tree, original text, no resend", flush=True)


async def main():
    async with instance() as ui:
        async with ui.mount(47183) as running:
            page = await ui.page()
            await setup(ui, page)
            await authenticate(page, ui.email, ui.password)
            text = "RESUME-" + uid()
            private = await private_question(page, text)
            await lost_invitation(page)
            await harness(page)
            context = page.context
            assert all(
                c["expires"] > 0 and c["secure"] and c["httpOnly"]
                for c in await context.cookies()
            )
            port = urlsplit(running.base).port
            await page.close()
        # Restart the service. Reopen the page on the same device without
        # copying any cookie or pre-filling web storage. Advance only the server.
        ui.clock.offset += 901
        async with ui.mount(port, strict=True):
            assert len(ui.codes) == 1
            tab = await context.new_page()
            calls = []
            tab.on(
                "request",
                lambda r: (
                    calls.append(urlsplit(r.url).path) if r.method == "POST" else None
                ),
            )
            await tab.goto(private)
            await home(tab)
            await tab.get_by_text(text, exact=True).first.wait_for()
            assert calls.count("/api/v1/auth/refresh") == 1
            assert "/api/v1/auth/login" not in calls and tab.url == private
            other = await ui.page(360, 580)
            await other.goto(private)
            await signed_out(other)
            assert text not in await other.locator("body").inner_text()
            print("MU-05 restart, silent renewal and private page recovery", flush=True)
            await delayed_composer(ui, tab, private)


if __name__ == "__main__":
    asyncio.run(main())
