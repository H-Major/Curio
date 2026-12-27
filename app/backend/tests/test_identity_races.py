"""MU-01–05,09. Shared ASGI loop, real cookies, Argon2 and a private site database."""

import asyncio
import sqlite3
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager

import httpx
import pytest
from account_client import API, LOCAL, PUBLIC, application

from entry import Site
from identity.security import token
from listeners import Entry
from public_domains import PublicDomains

ADMIN = "owner@example.test"
MEMBER = "person@example.test"


class Device:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.view: dict = {}
        self.password = None
        self.origin = str(client.base_url).rstrip("/")
        self.site = (
            Site("public", "chat.example.org")
            if self.origin == PUBLIC
            else Site("local", "localhost:8000")
        )

    async def check(self):
        response = await self.client.get(API + "/auth/session")
        assert response.status_code == 200
        self.view = response.json()
        return self.view["state"]

    async def send(
        self, path: str, data=None, *, method="POST", version=None, extra=None
    ):
        headers = {"origin": self.origin, "x-csrf-token": self.view["csrf_token"]} | (
            extra or {}
        )
        if "session" in self.view:
            headers["x-session-id"] = self.view["session"]["id"]
        if version is not None:
            headers["if-match"] = f'"{version}"'
        if method == "POST" and data is None:
            data = {}
        return await self.client.request(method, API + path, headers=headers, json=data)

    async def read(self, path):
        response = await self.send(path, method="GET")
        assert response.status_code == 200
        return response.json()

    async def login(self, email, password):
        response = await self.send(
            "/auth/login", {"email": email, "password": password, "remember": True}
        )
        if response.status_code == 200:
            self.view = response.json()
            self.password = password
        return response

    async def demo(self, enabled):
        version = (await self.read("/admin/demo"))["revision"]
        response = await self.send(
            "/admin/demo", {"enabled": enabled}, method="PATCH", version=version
        )
        assert response.status_code == 200, response.text
        assert response.json()["enabled"] is enabled

    async def enter(self, owner):
        key = (await owner.send("/admin/demo/link")).json()["url"].split("#demo=")[1]
        first = await self.send("/auth/demo/prepare", {"key": key})
        assert first.status_code == 200, first.text
        response = await self.send(
            "/auth/demo/enter",
            {"intent_id": first.json()["intent_id"], "confirm_switch": False},
        )
        assert response.status_code == 200, response.text
        self.view = response.json()
        assert self.view["user"]["role"] == "demo"


async def share(owner, *, fake=False):
    """Publish a temporary ASGI demo site. All requests remain in process."""
    result = await owner.send(
        "/settings/public-domains",
        {"domains": ["chat.example.org"], "previous": []},
        method="PUT",
    )
    assert result.status_code == 200, result.text
    version = (await owner.read("/admin/network"))["revision"]
    result = await owner.send(
        "/admin/network",
        {"public_access_enabled": True},
        method="PATCH",
        version=version,
    )
    assert result.status_code == 200, result.text
    if fake:
        path = "/admin/demo/harnesses/fake"
        headers = {
            "x-harness-contract": "2",
            "x-library-id": (await owner.read("/projects"))["library_id"],
        }
        result = await owner.send(
            path,
            {"enabled": True},
            method="PATCH",
            version=(await owner.read("/admin/demo"))["revision"],
        )
        assert result.status_code == 200, result.text
        page = (await owner.send(path + "/models/query", {}, extra=headers)).json()
        for option in page["items"]:
            if option["selected"]:
                continue
            result = await owner.send(
                path + "/models",
                {
                    "option_id": option["option_id"],
                    "selected": True,
                    "catalog_revision": page["catalog"]["revision"],
                },
                method="PATCH",
                version=page["revision"],
                extra=headers,
            )
            assert result.status_code == 200, result.text
            page = (await owner.send(path + "/models/query", {}, extra=headers)).json()
    await owner.demo(True)


@asynccontextmanager
async def visitors(app, owner, count, *, fake=False):
    await share(owner, fake=fake)
    async with devices(app, count, public=True) as result:
        for device in result:
            await device.enter(owner)
        yield result


def pair(password):
    return {"password": password, "password_confirm": password}


@asynccontextmanager
async def devices(app, count, *, public=False):
    async with AsyncExitStack() as stack:
        results = []
        for _ in range(count):
            client = httpx.AsyncClient(
                transport=httpx.ASGITransport(
                    app=Entry(app, "public" if public else "local")
                ),
                base_url=PUBLIC if public else LOCAL,
            )
            device = Device(await stack.enter_async_context(client))
            assert await device.check() == "anonymous"
            results.append(device)
        yield results


async def initialize(owner, code, password=None):
    password = password or token()
    claimed = await owner.send(
        "/auth/setup", dict(email=ADMIN, setup_code=code, **pair(password))
    )
    assert claimed.status_code == 201
    assert (await owner.login(ADMIN, password)).status_code == 200


async def another_device(owner, device):
    assert (await device.login(ADMIN, owner.password)).status_code == 200


@pytest.fixture
async def site(tmp_path):
    codes = []
    app = application(tmp_path, display_setup=codes.append)
    async with app.router.lifespan_context(app), devices(app, 1) as (owner,):
        await initialize(owner, codes.pop())
        yield app, owner


def simultaneous_hashes(auth, monkeypatch, parties):
    # Submit at most eight real jobs to the two-worker bounded pool at a time.
    # No request may enter its enrollment transaction before all hashes return.
    hash_password = auth.passwords.hash
    workers = asyncio.Semaphore(8)
    barrier = asyncio.Barrier(parties)

    async def staged(value):
        async with workers:
            phc = await hash_password(value)
        await asyncio.wait_for(barrier.wait(), timeout=30)
        return phc

    monkeypatch.setattr(auth.passwords, "hash", staged)


async def test_same_setup_code_has_one_winner_even_after_restart(tmp_path, monkeypatch):
    codes = []
    app = application(tmp_path, display_setup=codes.append)
    emails = [ADMIN, MEMBER]
    passwords = [token(), token()]
    async with app.router.lifespan_context(app), devices(app, 2) as contenders:
        code = codes.pop()
        with monkeypatch.context() as patch:
            simultaneous_hashes(app.state.identity, patch, 2)
            replies = await asyncio.gather(
                *(
                    device.send(
                        "/auth/setup",
                        dict(email=emails[i], setup_code=code, **pair(passwords[i])),
                    )
                    for i, device in enumerate(contenders)
                )
            )
        assert sorted(r.status_code for r in replies) == [201, 422]
        winner = 0 if replies[0].status_code == 201 else 1
        assert replies[1 - winner].json()["code"] == "SETUP_FAILED"
    async with app.router.lifespan_context(app), devices(app, 1) as (owner,):
        assert not codes
        assert (await owner.login(emails[winner], passwords[winner])).status_code == 200
        assert owner.view["user"]["role"] == "admin"
        assert owner.view["user"]["email"] == emails[winner]
        assert (
            app.state.identity.db.execute("SELECT count(*) FROM users").fetchone()[0]
            == 1
        )


def pause_password_job(app, monkeypatch, operation="verify"):
    checked, resume = asyncio.Event(), asyncio.Event()
    run = getattr(app.state.identity.passwords, operation)

    async def paused(*args):
        result = await run(*args)
        checked.set()
        await asyncio.wait_for(resume.wait(), timeout=15)
        return result

    monkeypatch.setattr(app.state.identity.passwords, operation, paused)
    return checked, resume


async def test_parallel_old_registration_never_creates_accounts(site):
    app, _ = site
    async with devices(app, 8) as strangers:
        attempts = await asyncio.gather(
            *(
                browser.send(
                    "/auth/register",
                    dict(email=MEMBER, invite_code=token(), **pair(token())),
                )
                for browser in strangers
            )
        )
    assert all(r.status_code == 404 for r in attempts)
    assert (
        app.state.identity.db.execute("SELECT count(*) FROM users").fetchone()[0] == 1
    )
    assert not app.state.identity.db.execute(
        "SELECT 1 FROM maintenance_jobs"
    ).fetchone()


async def test_demo_policy_revision_serializes_changes(site):
    _, owner = site
    version = (await owner.read("/admin/policy"))["revision"]
    results = await asyncio.gather(
        *(
            owner.send(
                "/admin/demo", {"enabled": True}, method="PATCH", version=version
            )
            for _ in range(2)
        )
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert (await owner.read("/admin/demo"))["state"] == "ready"


async def test_logout_blocks_pending_admin_password_change(site, monkeypatch):
    app, owner = site
    replacement = token()
    checked, resume = pause_password_job(app, monkeypatch, "hash")
    change = asyncio.create_task(owner.send("/auth/password", pair(replacement)))
    try:
        await asyncio.wait_for(checked.wait(), timeout=10)
        assert (await owner.send("/auth/logout")).status_code == 204
    finally:
        resume.set()
        rejected = await change
    assert rejected.status_code == 401 and rejected.json()["code"] == "SESSION_INVALID"
    assert await owner.check() == "anonymous"
    assert (await owner.login(ADMIN, replacement)).status_code == 401


async def test_admin_password_change_invalidates_inflight_login(site, monkeypatch):
    app, owner = site
    async with devices(app, 1) as (phone,):
        checked, resume = pause_password_job(app, monkeypatch)
        pending = asyncio.create_task(phone.login(ADMIN, owner.password))
        await asyncio.wait_for(checked.wait(), timeout=10)
        try:
            assert (
                await owner.send("/auth/password", pair(token()))
            ).status_code == 204
        finally:
            resume.set()
        assert (await pending).status_code == 401
        assert await phone.check() == "anonymous"


@asynccontextmanager
async def delayed_request(app, device, path, method):
    # Stop the request on its first ASGI receive, after the initial access check.
    admitted, proceed = asyncio.Event(), asyncio.Event()
    entry = Entry(app, "local")

    async def delayed(scope, receive, send):
        async def wait_for_input():
            admitted.set()
            await asyncio.wait_for(proceed.wait(), timeout=10)
            return await receive()

        await entry(scope, wait_for_input, send)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=delayed),
        base_url=LOCAL,
        cookies=device.client.cookies,
    ) as copy:
        old = Device(copy)
        old.view = device.view
        response = asyncio.create_task(old.send(path, method=method))
        try:
            await asyncio.wait_for(admitted.wait(), timeout=10)
            yield response
        finally:
            proceed.set()
            await response


async def test_read_waiting_on_socket_rechecks_revocation(site):
    app, owner = site
    async with devices(app, 1) as (phone,):
        await another_device(owner, phone)
        async with delayed_request(app, phone, "/auth/sessions", "GET") as waiting:
            disabled = await owner.send(
                "/auth/sessions/" + phone.view["session"]["id"], method="DELETE"
            )
            assert disabled.status_code == 204
        reply = waiting.result()
        assert reply.status_code in (401, 403)
        assert "items" not in reply.json()
        assert phone.view["session"]["id"] not in reply.text


async def test_in_flight_refresh_is_invalid_after_device_revocation(site):
    app, owner = site
    async with devices(app, 1) as (phone,):
        await another_device(owner, phone)
        async with delayed_request(app, phone, "/auth/refresh", "POST") as waiting:
            assert (await owner.send("/auth/logout-all")).status_code == 204
        result = waiting.result()
        assert result.status_code == 401 and result.json()["code"] == "SESSION_INVALID"
        assert "set-cookie" not in result.headers
        assert await phone.check() == "anonymous"
        assert (await phone.login(ADMIN, owner.password)).status_code == 200


async def test_logout_crossing_refresh_cannot_leave_current_generation_live(site):
    app, owner = site
    async with delayed_request(app, owner, "/auth/logout", "POST") as waiting:
        rotated = await owner.send("/auth/refresh")
        assert rotated.status_code == 200
    result = waiting.result()
    assert result.status_code == 409 and result.json()["code"] == "REFRESH_RACE"
    assert "set-cookie" not in result.headers
    assert (await owner.send("/auth/logout")).status_code == 204
    assert await owner.check() == "anonymous"


async def test_parallel_refresh_and_replay_history_survive_process_rebuild(tmp_path):
    codes = []
    now = 1_800_000_000.0

    def rebuild():
        return application(tmp_path, display_setup=codes.append, clock=lambda: now)

    path = "/auth/refresh"
    initial = rebuild()
    async with (
        initial.router.lifespan_context(initial),
        devices(initial, 1) as (owner,),
    ):
        await initialize(owner, codes.pop())
        stale = httpx.Cookies(owner.client.cookies)
        sid = owner.view["session"]["id"]
    now += 900
    restarted = rebuild()
    async with (
        restarted.router.lifespan_context(restarted),
        devices(restarted, 1) as (first,),
    ):
        assert not codes
        first.client.cookies.update(stale)
        assert await first.check() == "refresh_required"
        assert first.view["session"] == {"id": sid} and "user" not in first.view
        async with delayed_request(restarted, first, path, "POST") as duplicate:
            assert (await first.send(path)).status_code == 200
        conflict = duplicate.result()
        assert conflict.status_code == 409 and conflict.json()["code"] == "REFRESH_RACE"
        assert "set-cookie" not in conflict.headers
        current = httpx.Cookies(first.client.cookies)
    now += 5
    restored = rebuild()
    async with (
        restored.router.lifespan_context(restored),
        devices(restored, 2) as (phone, copy),
    ):
        phone.client.cookies.update(current)
        assert await phone.check() == "authenticated"
        assert phone.view["session"]["id"] == sid
        copy.client.cookies.update(stale)
        copy.view = first.view
        refused = await copy.send(path)
        assert (
            refused.status_code == 401 and refused.json()["code"] == "SESSION_INVALID"
        )
        assert await phone.check() == "anonymous"


async def test_network_update_commit_failure_never_expands_after_restart(
    tmp_path, monkeypatch
):
    codes = []
    app = application(tmp_path, display_setup=codes.append)
    a, b = "one.example.test", "two.example.test"
    path = "/settings/public-domains"

    async def public_status(domain):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=Entry(app, "public")),
            base_url="https://" + domain,
        ) as c:
            return (await c.get(API + "/auth/session")).status_code

    async with app.router.lifespan_context(app), devices(app, 1) as (owner,):
        await initialize(owner, codes.pop())
        assert (
            await owner.send(path, {"domains": [a], "previous": []}, method="PUT")
        ).status_code == 200
        version = (await owner.read("/admin/network"))["revision"]
        assert (
            await owner.send(
                "/admin/network",
                {"public_access_enabled": True},
                method="PATCH",
                version=version,
            )
        ).status_code == 200
        assert await public_status(a) == 200
        assert await public_status(b) == 403

        store = app.state.identity.store
        transaction = store.transaction
        saved = PublicDomains.save
        fault = []

        def saved_on_disk(self, target):
            saved(self, target)
            if b in self.domains:
                fault.append("published")

        @contextmanager
        def interrupted():
            with transaction() as db:
                yield db
                if fault == ["published"]:
                    fault.append("failed")
                    raise sqlite3.OperationalError("injected commit failure")

        with monkeypatch.context() as patch:
            patch.setattr(PublicDomains, "save", saved_on_disk)
            patch.setattr(store, "transaction", interrupted)
            result = await owner.send(
                path, {"domains": [a, b], "previous": [a]}, method="PUT"
            )
        assert fault == ["published", "failed"]
        assert result.status_code == 503
        assert await public_status(b) == 403

    async with app.router.lifespan_context(app):
        assert not codes
        assert await public_status(b) == 403
