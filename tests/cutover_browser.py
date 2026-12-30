"""MU-09/10: application-only switch and rollback on a private loopback edge."""

import asyncio
import base64
import json
import os
import sys
import traceback
from types import SimpleNamespace

from account_browser import (
    confirm,
    home,
    private_question,
    select,
    settings,
    signed_out,
)
from browser_instance import authenticate, button, setup
from cutover_edge import HOST, REMOTE, laboratory
from db import uid
from demo_browser import enable_demo, visit
from identity.security import token
from playwright.async_api import expect

API = "/api/v1"


async def page(ui, *, public=True, **options):
    view = await ui.page(**options)
    root = REMOTE if public else ui.base

    async def guarded(route):
        if route.request.url.startswith(root + "/"):
            await route.continue_()
        else:
            ui.failures.append("offsite request")
            await route.abort()

    view.on("pageerror", lambda exc: ui.failures.append(exc.name))
    await view.context.route("**/*", guarded)
    return view


async def switch(admin, label, action, expected):
    access = admin.get_by_role("switch", name=label)
    await access.click()
    await confirm(admin, action)
    await expect(access).to_be_checked(checked=expected)


def websocket_headers(origin=REMOTE):
    key = base64.b64encode(os.urandom(16)).decode()
    return [
        "Connection: Upgrade",
        "Upgrade: websocket",
        "Sec-WebSocket-Version: 13",
        f"Sec-WebSocket-Key: {key}",
        f"Origin: {origin}",
    ]


async def gated(edge):
    before = edge.forwarded
    for path, headers in (
        ("/", []),
        (API + "/projects", ["Authorization: Basic invalid"]),
        (API + "/ws", websocket_headers()),
    ):
        status, raw = await edge.probe(path, headers=headers)
        assert status == 401 and b"www-authenticate: basic" in raw
    assert before == edge.forwarded


async def open_site(admin):
    await admin.locator("#domain-draft").fill(HOST)
    await button(admin, "添加域名").click()
    await confirm(admin, "添加域名")
    await switch(admin, "允许远程访问", "允许远程访问", True)


async def prepare(ui, edge):
    await gated(edge)
    assert (await edge.probe("/", basic=True))[0] == 403
    admin = await page(ui, public=False)
    await admin.goto(ui.base + "/app")
    await admin.locator("#password").wait_for()
    denied = await request(admin, "/projects", 401)
    assert denied["code"] == "SESSION_INVALID"
    await setup(ui, admin)
    await authenticate(admin, ui.password)
    await settings(admin, "远程访问")
    await open_site(admin)
    await gated(edge)
    before = edge.challenges
    public = await page(ui, http_credentials=edge.credentials)
    await public.goto(REMOTE + "/app")
    await authenticate(public, ui.password)
    assert edge.challenges > before and edge.upgrades
    await public.context.close()
    print("Protected edge, local setup, HTTPS and WSS passed", flush=True)
    return admin


async def request(view, path, expected=200, *, headers=None, body=None):
    assert path.startswith("/")
    status, data, delay = await view.evaluate(
        """async ([path, headers, body]) => {
          const options = {headers, cache:"no-store"};
          if (body != null) {
            headers["Content-Type"] = "application/json";
            options.method = "POST";
            options.body = JSON.stringify(body);
          }
          const res = await fetch(path, options);
          return [res.status, await res.json(), res.headers.get("Retry-After")];
        }""",
        [API + path, headers or {}, body],
    )
    assert status == expected, (status, expected)
    if expected == 429:
        assert delay and int(delay) > 0 and data["code"] == "RATE_LIMITED"
    return data


async def anonymous(ui, edge):
    guest = await page(ui, width=375)
    assert not await guest.context.cookies()
    links = []
    guest.on("websocket", lambda _: links.append(1))
    shell = await guest.goto(REMOTE + "/")
    assert shell.status == 200
    policy = shell.headers
    assert (
        policy["cache-control"] == "no-cache"
        and policy["strict-transport-security"] == "max-age=31536000"
        and "script-src 'self'" in policy["content-security-policy"]
        and policy["x-frame-options"] == "DENY"
        and policy["x-content-type-options"] == "nosniff"
        and policy["referrer-policy"] == "no-referrer"
    )
    await guest.locator('header .action[href="#download"]').click()
    await guest.wait_for_url(REMOTE + "/#download")
    await guest.goto(REMOTE + "/app")
    await signed_out(guest)
    view = await request(guest, "/auth/session")
    assert view["state"] == "anonymous" and "setup_required" not in view
    assert view["entry"] == "public" and not links
    for target in ("/projects", "/admin/policy", "/settings", "/backups"):
        denied = await request(guest, target, 401)
        assert denied["code"] == "SESSION_INVALID"
    assert await guest.evaluate(
        """() => new Promise(resolve => {
          const ws = new WebSocket("wss://" + location.host + "/api/v1/ws");
          ws.onopen = ws.onmessage = () => {resolve(false); ws.close()};
          ws.onclose = event => resolve(event.code === 1006);
        })"""
    )
    for path in (
        "/setup",
        "/docs",
        "/openapi.json",
        "/@vite/client",
        API + "/health/ready",
    ):
        assert (await edge.probe(path))[0] == 404
    for host in ("localhost", "127.0.0.1", HOST + ":443", "other.example.invalid"):
        assert (await edge.probe("/", host=host))[0] == 403
    for headers in (
        ["Origin: null"],
        ["Origin: https://other.invalid"],
        ["Sec-Fetch-Site: cross-site"],
    ):
        status, raw = await edge.probe("/", headers=headers)
        assert status == 403 and b"access-control-allow-origin" not in raw
    assert (await edge.probe(API + "/auth/login", method="POST"))[0] == 403
    status, raw = await edge.probe(
        API + "/auth/login",
        method="OPTIONS",
        headers=[
            "Origin: https://other.invalid",
            "Access-Control-Request-Method: POST",
        ],
    )
    assert status == 403 and b"access-control-allow-origin" not in raw
    assert (await edge.probe(API + "/ws", headers=websocket_headers()))[0] == 403
    headers = {
        "X-Session-Id": uid(),
        "X-Forwarded-Host": "localhost",
        "X-Curio-Remote": "0",
    }
    denied = await request(guest, "/projects", 401, headers=headers)
    assert denied["code"] == "SESSION_INVALID"
    await guest.context.close()
    print("App-only shell, anonymous HTTP and WSS rejection passed", flush=True)


async def login_limit(ui, edge):
    # Failed logins share one owner budget. Check it after the last real login.
    guest = await page(ui, http_credentials=edge.credentials)
    await guest.goto(REMOTE + "/app")
    await signed_out(guest)
    view = await request(guest, "/auth/session")
    headers = {"X-CSRF-Token": view["csrf_token"]}
    wrong = {"password": token(), "remember": False}
    for _ in range(5):
        failed = await request(guest, "/auth/login", 401, headers=headers, body=wrong)
        assert failed["code"] == "LOGIN_FAILED"
    await request(guest, "/auth/login", 429, headers=headers, body=wrong)
    await guest.context.close()
    print("Password login rate limit passed", flush=True)


async def proofs(browser):
    view = await request(browser, "/auth/session")
    assert view["entry"] == "public" and view["user"]["email"] == ""
    cookies = await browser.context.cookies()
    demo = view["user"]["role"] == "demo"
    expected = {"__Host-ct-access", "__Host-ct-refresh"}
    if demo:
        expected.add("__Host-ct-demo")
    assert {c["name"] for c in cookies} == expected
    assert all(
        c["secure"]
        and c["httpOnly"]
        and c["path"] == "/"
        and c["domain"] == HOST
        and c["sameSite"] == "Lax"
        and (
            c["expires"] == -1
            if demo and c["name"] != "__Host-ct-demo"
            else c["expires"] > 0
        )
        for c in cookies
    )
    assert not await browser.evaluate("() => document.cookie")
    sid = view["session"]["id"]
    headers = {"X-Session-Id": sid}
    lib = (await request(browser, "/projects", headers=headers))["library_id"]
    # Capture only for a negative replay after revocation. Never store or log.
    replay = [
        "Cookie: " + "; ".join(c["name"] + "=" + c["value"] for c in cookies),
        "X-Session-Id: " + sid,
    ]
    return {"X-Library-Id": lib, **headers}, replay


async def ws_denial(browser, foreign):
    result = await browser.evaluate(
        """async (branch) => {
          const session = await (await fetch("/api/v1/auth/session")).json();
          const info = await (await fetch("/api/v1/projects", {headers: {
            "X-Session-Id":session.session.id
          }})).json();
          return Promise.all([false,true].map(valid => new Promise(resolve => {
            const ws = new WebSocket("wss://" + location.host + "/api/v1/ws");
            let authorized = false;
            ws.onopen = () => ws.send(JSON.stringify({
              type:"auth", session_id:session.session.id, library_id:info.library_id,
              csrf_token:valid ? session.csrf_token : "invalid"
            }));
            ws.onmessage = ({data}) => {
              const packet = JSON.parse(data);
              if(valid && !authorized && packet.type==="auth.ok") {
                authorized = true;
                ws.send(JSON.stringify({type:"subscribe",branch_ids:[branch]}));
              } else {
                resolve(valid && authorized && packet.type==="subscribed"
                        && packet.branch_ids.length===0);
                ws.close();
              }
            };
            ws.onclose = event => resolve(!valid && event.code===4403);
          })));
        }""",
        foreign,
    )
    assert result == [True, True]


async def workspace(ui, width, *, demo_link=None):
    tab = await page(ui, width=width)
    closed = asyncio.Event()
    observed = set()

    def observe(ws):
        ws.on("framereceived", lambda data: observed.add(json.loads(data)["type"]))
        ws.on("close", lambda _: closed.set())

    tab.on("websocket", observe)
    if demo_link:
        await visit(tab, demo_link)
        headers, replay = await proofs(tab)
        denied = await request(tab, "/admin/policy", 403, headers=headers)
        assert denied["code"] == "PERMISSION_DENIED"
    else:
        await tab.goto(REMOTE + "/app")
        await authenticate(tab, ui.password)
        headers, replay = await proofs(tab)
    denied = await request(tab, "/auth/reauth", 403, headers=headers, body={})
    assert denied["code"] == "CSRF_INVALID"
    marker = "private-" + uid()
    path = await private_question(tab, marker)
    assert {"auth.ok", "run.delta", "run.status"} <= observed
    assert "/branches/" in path
    return SimpleNamespace(
        tab=tab,
        closed=closed,
        headers=headers,
        replay=replay,
        marker=marker,
        path=path,
        branch=path.split("/branches/")[1],
    )


async def access(ui, admin, edge):
    manager = await page(ui)
    await manager.goto(REMOTE + "/app")
    await authenticate(manager, ui.password)
    management, _ = await proofs(manager)
    await request(manager, "/admin/policy", headers=management)
    await request(
        manager,
        "/admin/network",
        403,
        headers={
            **management,
            "X-Forwarded-Host": "localhost",
            "X-Real-IP": "127.0.0.1",
            "X-Curio-Remote": "0",
            "Forwarded": "host=localhost;proto=https",
        },
    )
    a = await workspace(ui, 360, demo_link=await enable_demo(admin))
    b = await workspace(ui, 1280)
    assert management["X-Library-Id"] == b.headers["X-Library-Id"]
    assert a.headers["X-Library-Id"] != b.headers["X-Library-Id"]
    for owner, other in ((a, b), (b, a)):
        route = "/branches/" + owner.branch
        own = await request(owner.tab, route, headers=owner.headers)
        assert owner.marker in json.dumps(own)
        readers = [(other.tab, other.headers)]
        if owner is a:
            readers.append((manager, management))
        else:
            shared = await request(manager, route, headers=management)
            assert owner.marker in json.dumps(shared)
        for tab, headers in readers:
            missing = await request(tab, route, 404, headers=headers)
            assert owner.marker not in json.dumps(missing)
            assert owner.marker not in await tab.locator("body").inner_text()
    await ws_denial(a.tab, b.branch)
    status, _ = await edge.probe(
        API + "/ws", headers=[*websocket_headers("https://other.invalid"), *b.replay]
    )
    assert status == 403
    status, raw = await edge.probe(
        API + "/projects", headers=["Origin: https://other.invalid", *b.replay]
    )
    assert status == 403 and b"access-control-allow-origin" not in raw
    print(
        "Three devices, separate admin and demo workspaces and WSS checks passed",
        flush=True,
    )
    # Reload the narrow-screen session, retaining only normal browser cookies.
    async with a.tab.expect_websocket() as opened:
        await a.tab.reload()
    connection = await opened.value
    await home(a.tab)
    await a.tab.get_by_text(a.marker, exact=True).first.wait_for()
    assert (await proofs(a.tab))[0] == a.headers
    assert not connection.is_closed()
    await switch(admin, "体验模式", "关闭体验模式", False)
    await a.tab.wait_for_url(REMOTE + "/")
    await expect(a.tab.locator('.hero a[href="#download"]')).to_be_visible()
    assert connection.is_closed()
    await expect(a.tab.locator("body")).not_to_contain_text(a.marker)
    assert (await edge.probe(API + "/projects", headers=a.replay))[0] == 401
    status, _ = await edge.probe(API + "/ws", headers=[*websocket_headers(), *a.replay])
    assert status == 403
    assert (await proofs(b.tab))[0] == b.headers
    assert not b.closed.is_set()
    print(
        "Session continuity, immediate revocation and stale cookie denial passed",
        flush=True,
    )
    return b


async def audit(ui, admin, b):
    local = await request(admin, "/auth/session")
    assert local["state"] == "authenticated" and local["entry"] == "local"
    events = await request(
        admin,
        "/admin/audit?limit=100",
        headers={"X-Session-Id": local["session"]["id"]},
    )
    assert not events["next_cursor"]
    assert {
        "login",
        "network.open",
        "network.close",
        "demo.close",
        "domains.update",
    } <= {event["event"] for event in events["items"]}
    assert "RATE_LIMITED" in {event["result"] for event in events["items"]}
    document = json.dumps(events)
    for secret in (
        b.marker,
        ui.password,
        local["csrf_token"],
        local["session"]["id"],
        HOST,
        "/api/",
        "__Host-ct-",
    ):
        assert secret not in document


async def rollback(ui, admin, edge, b):
    await asyncio.wait_for(b.closed.wait(), 10)
    await gated(edge)
    status, raw = await edge.probe(API + "/projects", headers=b.replay)
    assert status == 401 and b"www-authenticate: basic" in raw
    status, raw = await edge.probe(
        API + "/ws", headers=[*websocket_headers(), *b.replay]
    )
    assert status == 401 and b"www-authenticate: basic" in raw
    # Existing local admin retains control. Domain removal revokes even the
    # still-valid app cookie. Restoring the domain must never revive that cookie.
    await select(admin, "远程访问")
    await button(admin, "删除").click()
    await confirm(admin, "删除域名")
    await expect(admin.get_by_role("switch", name="允许远程访问")).not_to_be_checked()
    assert (await edge.probe("/", basic=True))[0] == 403
    await open_site(admin)
    assert (await edge.probe(API + "/projects", headers=b.replay, basic=True))[0] == 401
    fresh = await page(ui, http_credentials=edge.credentials)
    await fresh.goto(b.path)
    await authenticate(fresh, ui.password)
    await fresh.get_by_text(b.marker, exact=True).first.wait_for()
    restored, replay = await proofs(fresh)
    assert restored["X-Library-Id"] == b.headers["X-Library-Id"]
    assert restored["X-Session-Id"] != b.headers["X-Session-Id"]
    await login_limit(ui, edge)
    await switch(admin, "允许远程访问", "关闭远程访问", False)
    assert (await edge.probe(API + "/projects", headers=replay, basic=True))[0] == 403
    await fresh.context.close()
    await audit(ui, admin, b)
    await gated(edge)
    print(
        "Basic restored, existing WSS closed, site revoked, writes retained, audit passed",
        flush=True,
    )


async def main():
    if not __debug__:
        raise RuntimeError("Python assertions must be enabled.")
    async with laboratory() as (ui, edge), asyncio.timeout(120):
        ui.failures = []
        print("Loopback laboratory, Chromium", ui.browser.version, flush=True)
        admin = await prepare(ui, edge)
        await edge.protect(False)
        try:
            await anonymous(ui, edge)
            b = await access(ui, admin, edge)
        finally:
            await edge.protect(True)
        await rollback(ui, admin, edge, b)
        assert not ui.failures, ui.failures


def report_failure(kind, _error, tb):
    # Playwright traces can quote form input. Limit diagnostics to code locations.
    for frame, number in traceback.walk_tb(tb):
        name = os.path.basename(frame.f_code.co_filename)
        if name.startswith("cutover_"):
            print(name, frame.f_code.co_name, number, file=sys.stderr)
    print("Failed", kind.__name__, file=sys.stderr)


if __name__ == "__main__":
    sys.excepthook = report_failure
    asyncio.run(main())
