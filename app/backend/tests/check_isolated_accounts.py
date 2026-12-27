"""MU-07 HTTPS through personal activation, capabilities and scheduled real CLI work."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from check_isolated_codex import Site
from leased_client import COMBO, Actor, accounts, isolated_owners
from test_identity_races import another_device, devices
from test_isolated_antigravity import GEMINI_CATALOG, GoogleSite, check_part, reply

from db import uid
from isolation import egress, proxy
from isolation.antigravity import gemini
from isolation.codex import authorization as auth
from isolation.codex.transport import USAGE


def match(revision):
    return {"if-match": f'"{revision}"'}


async def enable(admin, h, actor):
    if h == "antigravity":
        fields = {
            "path": str(Path(os.environ["CURIO_ISOLATED_AGY"]).resolve(strict=True))
        }
    else:
        fields = {
            "codex_path": os.environ["CURIO_TEST_CODEX"],
            "acp_adapter_path": os.environ["CURIO_TEST_CODEX_ACP"],
        }
    await admin.request("PATCH", f"/connection/{h}/program", fields)
    program = admin.app.state.gateway.programs.get(h)
    assert program and program.executable.is_relative_to(
        admin.app.state.gateway.auth.store.root
    )
    policy = await admin.get("/admin/policy")
    await admin.request(
        "PATCH",
        "/admin/harnesses/" + h,
        {"enabled": True},
        headers=match(policy["revision"]),
    )
    return await activate(actor, h)


async def activate(actor, h):
    prefix = "/connection/" + h
    initial = await actor.get(prefix)
    if not initial["enabled"]:
        await actor.request(
            "PATCH",
            prefix + "/activation",
            {"enabled": True},
            headers=match(initial["revision"]),
        )
    return await actor.get(prefix)


async def ask(
    actor, h, model, expected, forbidden, *, question="synthetic question", search=False
):
    await actor.patch_settings({"search_enabled": search})
    current = await actor.get("/projects")
    tree = await actor.request(
        "POST",
        "/trees",
        {"project_id": actor.project, "title": "isolated", "harness_id": h},
        headers={
            "idempotency-key": uid(),
            "x-catalog-revision": str(current["catalog_revision"]),
        },
        status=201,
    )
    body = {
        "model": model["id"],
        "effort": model["efforts"][0]["value"] if model["efforts"] else None,
        "question": question,
        "tip_version_id": None, "harness_id":h,
    }
    branch = tree["root_branch"]["id"]
    accepted = await actor.request(
        "POST",
        f"/branches/{branch}/questions",
        body,
        headers={"idempotency-key": uid()},
        status=202,
    )
    async with asyncio.timeout(60):
        while actor.app.state.gateway.tasks.busy(actor.jobs):
            await asyncio.sleep(0.1)
    run = await actor.get("/runs/" + accepted["run_id"])
    assert run["status"] == "completed", run.get("error_code")
    data = await actor.send("GET", f"/projects/{actor.project}/export")
    assert expected in data.text and forbidden not in data.text


async def subscribe(actor, revision, sibling, site):
    result = await actor.request(
        "POST", "/connection/codex/login/start", headers=match(revision)
    )
    identifier = result["login"]["login_id"]
    await sibling.get("/connection/codex?login_id=" + identifier, status=404)
    async with asyncio.timeout(60):
        while result["login"]["state"] == "pending":
            await asyncio.sleep(0.15)
            result = await actor.get("/connection/codex?login_id=" + identifier)
    assert result["login"]["state"] == "complete"
    before = result["connections"][0]
    site.expire_directory_once = True
    result = await actor.request("POST", "/connection/codex/check")
    assert not site.expire_directory_once and site.issued == 2
    after = result["connections"][0]
    assert after["id"] == before["id"] and after["revision"] > before["revision"]
    return after


@pytest.mark.parametrize(
    ("with_issuer", "slow_check"), [(False, False), (True, False), (True, True)]
)
async def test_codex_local_browser_private_callback(
    tmp_path, monkeypatch, with_issuer, slow_check
):
    """Native callback and real ACP with a synthetic provider. No external sign-in."""
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    async with accounts(tmp_path, members=1) as (admin, actor):
        page = await enable(admin, "codex", actor)
        site = Site()
        site.owner = actor.id
        checks_before_directory = 0
        checking = False
        reject_proxy = False
        marker = uid()

        @asynccontextmanager
        async def exchange(ctx, service, method, msg):
            nonlocal checks_before_directory
            if reject_proxy and msg.path == auth.CHECK:
                raise proxy.ProxyError(marker)
            if msg.path == auth.CHECK and not any(
                "models" in p for _, _, p in site.calls
            ):
                checks_before_directory += 1
                if slow_check:
                    # A cold proxy connection can outlive the App Server's first read.
                    await asyncio.sleep(7)
            elif checking and slow_check and not reject_proxy:
                # Each read fits the 12s allowance. Serial reads cannot fit.
                if msg.path == auth.CHECK:
                    await asyncio.sleep(6.5)
                elif "models" in msg.path:
                    await asyncio.sleep(7)
            async with site.exchange(ctx, service, method, msg) as response:
                yield response

        monkeypatch.setattr(egress, "exchange", exchange)
        path = "/connection/codex/login/"

        async def start():
            response = await actor.request(
                "POST",
                path + "start",
                {"prefer_browser": True},
                headers=match(page["revision"]),
            )
            login = response["login"]
            body = {"login_id": login["login_id"]}
            async with asyncio.timeout(20):
                while login["state"] == "pending" and not login["url"]:
                    await asyncio.sleep(0.1)
                    login = (await actor.request("POST", path + "status", body))[
                        "login"
                    ]
            assert login["state"] == "pending" and not login["device_code"]
            link = urlsplit(login["url"])
            assert link.netloc == "auth.openai.com" and link.path == "/oauth/authorize"
            fields = parse_qs(link.query)
            assert fields["redirect_uri"] == ["http://127.0.0.1:1455/auth/callback"]
            await admin.request("POST", path + "status", body, status=404)
            await actor.request(
                "POST", path + "status", body | {"prefer_browser": True}, status=422
            )
            return body, fields["state"][0]

        first, stale = await start()
        await actor.request("POST", path + "cancel", first)
        assert not site.calls
        body, state = await start()
        assert state != stale
        async with httpx.AsyncClient(
            trust_env=False, base_url="http://127.0.0.1:1455"
        ) as browser:
            params = {"code": uid(), "state": state, "scope": "openid profile"}
            for change, headers in [
                ({"iss": ""}, {}),
                ({"iss": "https://auth.openai.com.invalid"}, {}),
                ({"iss": auth.AUTH + "/"}, {}),
                ({"iss": [auth.AUTH, auth.AUTH]}, {}),
                ({"iss": auth.AUTH, "state": stale}, {}),
                ({"state": stale}, {}),
                ({"state": [state, state]}, {}),
                ({"code": [uid(), uid()]}, {}),
                ({}, {"Host": "example.invalid"}),
                ({}, {"X-Forwarded-For": "127.0.0.1"}),
                ({}, {"X-Real-IP": "127.0.0.1"}),
            ]:
                rejected = await browser.get(
                    "/auth/callback", params=params | change, headers=headers
                )
                assert rejected.status_code == 400 and state not in rejected.text
            assert not site.calls
            if with_issuer:
                params["iss"] = auth.AUTH
            accepted = await browser.get("/auth/callback", params=params)
            assert accepted.status_code == 200 and "location" not in accepted.headers
            assert accepted.headers["cache-control"] == "no-store"
            assert state not in accepted.text and params["code"] not in accepted.text
        async with asyncio.timeout(30):
            while True:
                result = await actor.request("POST", path + "status", body)
                if result["login"]["state"] != "pending":
                    break
                await asyncio.sleep(0.15)
        assert result["login"]["state"] == "complete"
        assert not result["login"]["url"] and len(result["connections"]) == 1
        assert (await admin.get("/connection/codex"))["connections"] == result[
            "connections"
        ]
        assert site.issued == 1 and not site.started
        assert checks_before_directory == 1
        assert not any("deviceauth" in call[2] for call in site.calls)
        checking = True
        start_at = len(site.calls)
        site.model = "gpt-6.3-astra"
        checked = await actor.request("POST", "/connection/codex/check")
        before = result["connections"][0]
        after = checked["connections"][0]
        # Dynamic catalog changes do not rewrite the credential manifest.
        # Verify the new model through capabilities below.
        assert after["id"] == before["id"] and after["revision"] == before["revision"]
        assert site.issued == 1 and not site.received
        calls = site.calls[start_at:]
        assert len(calls) == 2
        assert all(call[:2] == (auth.CHAT, "GET") for call in calls)
        assert sum("models" in path for _, _, path in calls) == 1
        assert (auth.CHAT, "GET", auth.CHECK) in calls
        caps = await actor.get("/capabilities")
        models = next(h for h in caps["harnesses"] if h["harness_id"] == "codex")[
            "models"
        ]
        assert len(models) == 1 and models[0]["native_id"] == site.model
        assert models[0]["search_available"]
        # A valid new directory alone cannot replace the last verified catalog.
        reject_proxy = True
        site.model = "gpt-5.5"
        refused = await actor.request("POST", "/connection/codex/check", status=503)
        assert refused["code"] == "PROXY_UNAVAILABLE" and marker not in str(refused)
        assert (await actor.get("/connection/codex"))["connections"] == [after]
        assert site.issued == 1 and not site.received


async def check_private_refusal(tmp_path, monkeypatch, reason, marker):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    async with accounts(tmp_path, members=1) as (admin, actor):
        page = await enable(admin, "codex", actor)
        path = "/connection/codex/login/"
        result = await actor.request(
            "POST", path + "start", headers=match(page["revision"])
        )
        assert result["login"]["failure_reason"] is None
        body = {"login_id": result["login"]["login_id"]}
        async with asyncio.timeout(60):
            while result["login"]["state"] == "pending":
                await asyncio.sleep(0.15)
                result = await actor.request("POST", path + "status", body)
        login = result["login"]
        assert login["state"] == "failed" and login["failure_reason"] == reason
        assert login["url"] is None and login["device_code"] is None
        assert marker not in json.dumps(result) and not result["connections"]
        assert (await actor.get("/connection/codex"))["login"] is None
        await admin.request("POST", path + "status", body, status=404)


async def test_codex_device_region_refusal_is_private(tmp_path, monkeypatch):
    marker = uid()
    calls = []

    @asynccontextmanager
    async def refused(ctx, service, method, msg):
        ctx.authorize()
        calls.append((service.upstream, method, msg.path))
        error = {"code": "unsupported_country_region_territory", "message": marker}
        yield httpx.Response(403, json={"error": error})

    monkeypatch.setattr(egress, "exchange", refused)
    await check_private_refusal(tmp_path, monkeypatch, "UNSUPPORTED_REGION", marker)
    assert calls == [(auth.AUTH, "POST", "/api/accounts/deviceauth/usercode")]


async def test_codex_device_proxy_failure_is_private(tmp_path, monkeypatch):
    marker = uid()
    calls = []

    async def reject(reader, writer):
        calls.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(f"HTTP/1.1 407 {marker}\r\n\r\n".encode())
        writer.close()
        await writer.wait_closed()

    async def resolve(host, port):
        assert "https://" + host == auth.AUTH and port == 443
        return ["8.8.8.8"]

    direct = asyncio.open_connection

    async def only_proxy(host, port, **kwargs):
        assert host == "127.0.0.1" and port == listen
        return await direct(host, port, **kwargs)

    async with await asyncio.start_server(reject, "127.0.0.1", 0) as server:
        listen = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(egress.policy, "resolve_public", resolve)
        monkeypatch.setattr(asyncio, "open_connection", only_proxy)
        monkeypatch.setenv("https_proxy", f"http://127.0.0.1:{listen}")
        monkeypatch.setenv("no_proxy", "localhost")
        await check_private_refusal(tmp_path, monkeypatch, "PROXY_UNAVAILABLE", marker)
    assert calls == [b"CONNECT 8.8.8.8:443 HTTP/1.1\r\nHost: 8.8.8.8:443\r\n\r\n"]


@pytest.mark.parametrize("h", ["codex", "antigravity"])
async def test_program_to_answer_and_disconnect(tmp_path, monkeypatch, h):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    async with isolated_owners(tmp_path, monkeypatch) as (admin, first, second):
        pages = [await enable(admin, h, first), await enable(second, h, second)]
        sites = {actor.id: Site() for actor in (first, second)}
        for owner, site in sites.items():
            site.owner = owner
        subscription = GoogleSite("synthetic@example.invalid", sites[first.id].reply)

        @asynccontextmanager
        async def exchange(ctx, service, method, msg):
            ctx.authorize()
            site = sites[ctx.owner]
            if h == "codex":
                async with site.exchange(ctx, service, method, msg) as resp:
                    yield resp
                return
            if ctx.owner == first.id:
                async with subscription.exchange(ctx, service, method, msg) as resp:
                    yield resp
                return
            assert (
                service.upstream == gemini.ORIGIN
                and msg.headers["x-goog-api-key"] == site.api_key
            )
            if method == "GET":
                yield httpx.Response(
                    200,
                    json={
                        "models": [
                            {
                                "name": "models/" + name,
                                "supportedGenerationMethods": ["generateContent"],
                            }
                            for name in GEMINI_CATALOG.values()
                        ]
                    },
                )
            else:
                part = check_part(json.loads(msg.body))
                if part.get("text") == "reply":
                    part["text"] = site.reply
                data = reply(part)
                if "stream" in msg.path:
                    yield httpx.Response(
                        200,
                        content="data: " + json.dumps(data) + "\n\n",
                        headers={"content-type": "text/event-stream"},
                    )
                else:
                    yield httpx.Response(200, json=data)

        monkeypatch.setattr(egress, "exchange", exchange)
        result = await asyncio.gather(
            scenario(first, second, sites, pages[0], h, oauth=True),
            scenario(second, first, sites, pages[1], h),
        )
        assert result[0] != result[1]
        for path in tmp_path.glob("**/state/users/**/*"):
            if path.is_file():
                data = path.read_bytes()
                for site in sites.values():
                    assert not any(
                        x.encode() in data
                        for x in (
                            site.api_key,
                            site.oauth,
                            site.rotating,
                            subscription.access,
                            subscription.refresh,
                        )
                    )


async def scenario(actor, sibling, sites, page, h, *, oauth=False):
    site = sites[actor.id]
    prefix = "/connection/" + h
    if h == "codex":
        assert page["login_supported"]
        item = await subscribe(actor, page["revision"], sibling, site)
    elif oauth:
        from isolation.antigravity import google

        assert page["key_supported"] and page["login_supported"]
        start = await actor.request(
            "POST",
            prefix + "/login/start",
            {"alias": "subscription"},
            headers=match(page["revision"]),
        )
        login = start["login"]
        async with asyncio.timeout(35):
            while not login["url"]:
                assert login["state"] == "pending"
                await asyncio.sleep(0.1)
                login = (await actor.get(prefix + "?login_id=" + login["login_id"]))[
                    "login"
                ]
        state = parse_qs(urlsplit(login["url"]).query)["state"][0]
        assert google.REDIRECT
        callback = {
            "login_id": login["login_id"],
            "code": google.REDIRECT + "?state=" + state + "&code=" + uid(),
        }
        await sibling.request("POST", prefix + "/login/complete", callback, status=404)
        page = await actor.request("POST", prefix + "/login/complete", callback)
        async with asyncio.timeout(60):
            while page["login"]["state"] == "pending":
                await asyncio.sleep(0.1)
                page = await actor.get(prefix + "?login_id=" + login["login_id"])
        assert page["login"]["state"] == "complete"
        item = page["connections"][0]
        assert item["method"] == "oauth"
    else:
        assert page["key_supported"] and page["login_supported"]
        page = await actor.request(
            "POST",
            prefix + "/connections",
            {"alias": "gemini", "key": site.api_key},
            headers=match(page["revision"]),
        )
        item = page["connections"][0]
    caps = await actor.get("/capabilities")
    own = next(d for d in caps["harnesses"] if d["harness_id"] == h)
    model = own["models"][0]
    assert model["connection_id"] == item["id"]
    assert item["id"] not in {
        c["id"] for c in (await sibling.get(prefix))["connections"]
    }
    expected_revision = 0
    if h == "antigravity":
        usage = await actor.request(
            "POST", "/usage/quota", {"harness_id": h, "model": model["id"]}
        )
        assert usage["pool_id"] == model["pool_id"]
        assert usage["five_hour_percent"] == (50 if oauth else None)
        assert model["supported_usage_fields"]["week"] is oauth
        evidence = await actor.request(
            "POST",
            prefix + "/models/verify",
            {"model": model["id"], "confirmed": True, "read": True, "search": True},
            headers=match(item["revision"]),
        )
        assert evidence["search"] and evidence["read_search"] == (not oauth)
    else:
        # Simulate a prior day's encrypted OAuth grant, with real private
        # CLI output and no host login. The scheduled job must rotate it.
        assert site.issued == 2
        store = actor.app.state.gateway.tasks.vault(actor.jobs)
        current = store.list(h).connections[0]

        def authorize(actual):
            return actual == current and store.owner_id == actor.id

        grant = store.reveal(
            h,
            item["id"],
            expected_revision=current.revision,
            identity_version=current.identity_version,
            authorize=authorize,
        )
        grant["last_refresh"] = "2020-01-01T00:00:00Z"
        stale = store.refresh(
            h,
            item["id"],
            grant,
            expected_revision=current.revision,
            identity_version=current.identity_version,
            identity=current.identity,
            endpoint_id=None,
            authorize=authorize,
        )
        expected_revision = stale.revision + 1
    await ask(actor, h, model, site.reply, sites[sibling.id].reply)
    saved = (await actor.get(prefix))["connections"][0]
    if h == "codex":
        assert site.issued == 3 and saved["revision"] == expected_revision
        await actor.request(
            "POST", "/connection/codex/logout", headers=match(saved["revision"])
        )
    else:
        await actor.request(
            "DELETE",
            prefix + "/connections/" + saved["id"],
            headers=match(saved["revision"]),
        )
    assert not (await actor.get(prefix))["connections"]
    return item["id"]


async def test_codex_quota_across_devices(tmp_path, monkeypatch):
    """Two devices share a quota query without submitting a question or logging in."""
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    async with (
        isolated_owners(tmp_path, monkeypatch) as (admin, _, sibling),
        devices(admin.app, 2) as (mobile, desktop),
    ):
        await another_device(admin.device, mobile)
        await another_device(admin.device, desktop)
        first = await Actor(admin.app, mobile).open()
        second = await Actor(admin.app, desktop).open()
        assert first.id == second.id != sibling.id
        assert first.view["session"]["id"] != second.view["session"]["id"]
        await first.patch_settings({"confirm_selection":{"harness_id":"fake",**COMBO}}
        )
        page = await enable(admin, "codex", first)
        site = Site()
        site.owner = first.id
        site.week = True
        monkeypatch.setattr(egress, "exchange", site.exchange)
        item = await subscribe(first, page["revision"], sibling, site)
        caps = await first.get("/capabilities")
        model = next(d for d in caps["harnesses"] if d["harness_id"] == "codex")[
            "models"
        ][0]
        assert model["connection_id"] == item["id"]
        _, branch = await first.tree()
        await first.request(
            "PATCH",
            f"/branches/{branch}/preferences",
            {
                "harness_id": "codex",
                "model": model["id"],
                "effort": model["efforts"][0]["value"] if model["efforts"] else None,
                "preference_revision": 1,
            },
        )
        meters = first.jobs.providers["codex"].meters
        query = {"harness_id": "codex", "model": model["id"]}
        url = f"/branches/{branch}/usage"
        expected = [(auth.CHAT, "GET", USAGE)]
        assert sum(path.endswith("/usercode") for _, _, path in site.calls) == 1
        site.calls.clear()
        assert site.issued == 2 and not meters.cache
        await sibling.get(url, status=404)
        await admin.get(url)
        assert not site.calls
        for iteration, percent in enumerate((15, 42), start=1):
            site.percent = percent
            readings = await asyncio.gather(
                first.request("POST", "/usage/quota", query),
                second.request("POST", "/usage/quota", query),
                first.request("POST", "/usage/quota", query),
            )
            views = await asyncio.gather(second.get(url), first.get(url))
            for data in [*readings, *(view["quota"] for view in views)]:
                assert data["five_hour_percent"] == 100 - percent
                assert data["week_percent"] == 65
                assert item["id"] in data["pool_id"]
            assert site.calls == expected * iteration
            assert site.issued == 2 and not site.received
            assert not sibling.jobs.providers["codex"].meters.cache
            assert admin.jobs.providers["codex"].meters is meters
            if iteration == 1:
                # Age only the successful sample, leaving all production timeouts intact.
                (key,) = meters.cache
                meter = meters.cache[key][1]
                for field in meter.fresh:
                    meter.fresh[field] -= 301
                meters.attempts[key] -= 301


async def test_codex_key_replaces_subscription(tmp_path, monkeypatch):
    """Bind one official API key after an explicit switch; never reuse the prior grant."""
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    async with isolated_owners(tmp_path, monkeypatch) as (admin, member, sibling):
        page = await enable(admin, "codex", member)
        await enable(sibling, "codex", sibling)
        site = Site()
        site.owner = member.id
        assert page["key_supported"] and page["login_supported"]

        @asynccontextmanager
        async def exchange(ctx, service, method, msg):
            if ctx.profile.purpose == "api_key":
                assert service.upstream == auth.API
                assert msg.headers["authorization"] == "Bearer " + site.api_key
                assert "chatgpt-account-id" not in msg.headers
            async with site.exchange(ctx, service, method, msg) as response:
                yield response

        monkeypatch.setattr(egress, "exchange", exchange)
        oauth = await subscribe(member, page["revision"], sibling, site)
        assert oauth["method"] == "oauth" and site.issued == 2
        site.calls.clear()
        path = "/connection/codex/connections"
        body = {"alias": "official", "key": site.api_key, "replace_id": oauth["id"]}
        prior = match(oauth["revision"])
        await sibling.request("POST", path, body, headers=prior, status=404)
        assert not site.calls
        updated = await member.request("POST", path, body, headers=prior)
        (saved,) = updated["connections"]
        assert saved["method"] == "api_key" and saved["provider"] == "openai"
        assert saved["id"] != oauth["id"] and saved["revision"] > oauth["revision"]
        await member.request("POST", "/connection/codex/logout", headers=prior, status=409)
        caps = await member.get("/capabilities")
        own = next(row for row in caps["harnesses"] if row["harness_id"] == "codex")
        (model,) = own["models"]
        assert model["connection_id"] == saved["id"]
        assert not model["supported_usage_fields"]["five_hour"]
        await ask(member, "codex", model, site.reply, "absent-" + site.reply)
        assert site.calls == [
            (auth.API, "GET", "/v1/models"),
            (auth.API, "POST", "/v1/responses"),
        ]
        assert len(site.received) == 1 and site.issued == 2
        for value in (updated, caps, site.received):
            assert all(
                v not in str(value) for v in (site.api_key, site.oauth, site.rotating)
            )
        for file in tmp_path.glob("**/state/users/**/*"):
            if file.is_file():
                raw = file.read_bytes()
                assert all(
                    v.encode() not in raw
                    for v in (site.api_key, site.oauth, site.rotating)
                )
        empty = await member.request(
            "POST", "/connection/codex/logout", headers=match(saved["revision"])
        )
        assert not empty["connections"]


@pytest.mark.parametrize("name", ["gpt-5.5", "gpt-6.3-astra"])
async def test_codex_two_keys_never_exchange_calls_or_replies(
    tmp_path, monkeypatch, name
):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    monkeypatch.setenv("HOME", str(tmp_path))
    async with isolated_owners(tmp_path, monkeypatch) as (admin, a, b):
        first = await enable(admin, "codex", a)
        second = await enable(b, "codex", b)
        sites = {a.id: Site(model=name), b.id: Site(model=name)}
        for owner, site in sites.items():
            site.owner = owner
        assert sites[a.id].api_key != sites[b.id].api_key
        both = asyncio.Event()
        prompts = {a.id: uid(), b.id: uid()}

        @asynccontextmanager
        async def exchange(ctx, service, method, msg):
            site = sites[ctx.owner]
            assert ctx.profile.purpose == "api_key" and service.upstream == auth.API
            assert msg.headers["authorization"] == "Bearer " + site.api_key
            assert "chatgpt-account-id" not in msg.headers
            async with site.exchange(ctx, service, method, msg) as response:
                if method == "POST":
                    if all(s.received for s in sites.values()):
                        both.set()
                    await asyncio.wait_for(both.wait(), 55)
                    ctx.authorize()
                yield response

        monkeypatch.setattr(egress, "exchange", exchange)

        async def exercise(actor, other, initial):
            own, theirs = sites[actor.id], sites[other.id]
            page = await actor.request(
                "POST",
                "/connection/codex/connections",
                {"alias": "official", "key": own.api_key},
                headers=match(initial["revision"]),
            )
            (connection,) = page["connections"]
            assert connection["method"] == "api_key"
            caps = await actor.get("/capabilities")
            (model,) = next(
                h["models"] for h in caps["harnesses"] if h["harness_id"] == "codex"
            )
            assert model["connection_id"] == connection["id"]
            assert model["native_id"] == name and model["search_available"]
            search = actor is a and name == "gpt-6.3-astra"
            await ask(
                actor,
                "codex",
                model,
                own.reply,
                theirs.reply,
                question=prompts[actor.id],
                search=search,
            )
            assert own.calls == [
                (auth.API, "GET", "/v1/models"),
                (auth.API, "POST", "/v1/responses"),
            ]
            (sent,) = own.received
            assert sent.get("tools", []) == (
                [{"type": "web_search", "external_web_access": True}] if search else []
            )
            assert prompts[actor.id] in str(sent) and prompts[other.id] not in str(sent)
            assert not any(s.api_key in str([sent, caps, page]) for s in (own, theirs))
            return connection

        left, right = await asyncio.gather(
            exercise(a, b, first), exercise(b, a, second)
        )
        assert left["id"] != right["id"] and both.is_set()
        await a.request("POST", "/connection/codex/logout", headers=match(left["revision"]))
        assert (await b.get("/connection/codex"))["connections"] == [right]
        assert not (await admin.get("/connection/codex"))["connections"]


pytestmark = pytest.mark.usefixtures("managed_model_calls")
