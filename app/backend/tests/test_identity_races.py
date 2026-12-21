"""MU-01–05,09. Shared ASGI loop, real cookies, Argon2 and a private site database."""

import asyncio
import sqlite3
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager

import httpx
import pytest
from account_client import API, LOCAL, application

from identity.security import token
from listeners import Entry
from public_domains import PublicDomains

ADMIN = "owner@example.test"
MEMBER = "person@example.test"


class Device:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.view: dict = {}

    async def check(self):
        response = await self.client.get(API + "/auth/session")
        assert response.status_code == 200
        self.view = response.json()
        return self.view["state"]

    async def send(self, path: str, data=None, *, method="POST", version=None):
        headers = {"origin": LOCAL, "x-csrf-token": self.view["csrf_token"]}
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
        return response

    async def invite(self):
        response = await self.send("/admin/invitations")
        assert response.status_code == 201
        return response.json()

    async def gate(self, enabled):
        version = (await self.read("/admin/policy"))["revision"]
        result = await self.send(
            "/admin/policy",
            {"user_access_enabled": enabled},
            method="PATCH",
            version=version,
        )
        assert (
            result.status_code == 200
            and result.json()["user_access_enabled"] is enabled
        )


def pair(password):
    return {"password": password, "password_confirm": password}


@asynccontextmanager
async def devices(app, count):
    async with AsyncExitStack() as stack:
        results = []
        for _ in range(count):
            client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=Entry(app, "local")), base_url=LOCAL
            )
            device = Device(await stack.enter_async_context(client))
            assert await device.check() == "anonymous"
            results.append(device)
        yield results


async def initialize(owner, code):
    password = token()
    claimed = await owner.send(
        "/auth/setup", dict(email=ADMIN, setup_code=code, **pair(password))
    )
    assert claimed.status_code == 201
    assert (await owner.login(ADMIN, password)).status_code == 200
    await owner.gate(True)


async def member(owner, phone):
    password = token()
    code = (await owner.invite())["code"]
    response = await phone.send(
        "/auth/register", dict(email=MEMBER, invite_code=code, **pair(password))
    )
    assert response.status_code == 201
    assert (await phone.login(MEMBER, password)).status_code == 200
    users = (await owner.read("/admin/users"))["items"]
    return next(r for r in users if r["email"] == MEMBER), password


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
        users = (await owner.read("/admin/users"))["items"]
        assert [(u["email"], u["role"]) for u in users] == [(emails[winner], "admin")]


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


async def interrupt_enrollment(app, owner, issued, method):
    if method == "revoke":
        for invitation in issued:
            response = await owner.send(
                f"/admin/invitations/{invitation['id']}", method="DELETE"
            )
            assert response.status_code == 204
    elif method == "rollback":
        app.state.identity.db.execute(
            """CREATE TEMP TRIGGER fail_enrollment BEFORE INSERT ON audit_events
               WHEN NEW.event='register' BEGIN SELECT RAISE(ABORT, 'injected'); END"""
        )
    else:
        await owner.gate(False)
        if method == "reopen":
            await owner.gate(True)


@pytest.mark.parametrize("shared_code", [True, False])
@pytest.mark.parametrize(
    "interruption", ["none", "revoke", "close", "reopen", "rollback", "defer"]
)
async def test_twenty_enrollments_consume_at_most_one_invitation(
    site, monkeypatch, shared_code, interruption
):
    app, owner = site
    count = 20
    issued = [await owner.invite() for _ in range(1 if shared_code else count)]
    auth = app.state.identity
    async with devices(app, count) as participants:
        bodies = []
        for i in range(count):
            email = (
                f"user{i}@example.test"
                if shared_code
                else (" Person@Example.test " if i % 2 else MEMBER)
            )
            invite = issued[0 if shared_code else i]
            bodies.append(
                dict(email=email, invite_code=invite["code"], **pair(token()))
            )
        with monkeypatch.context() as patch:
            simultaneous_hashes(auth, patch, count)
            checked, resume = pause_password_job(app, patch, "hash")
            pending = asyncio.gather(
                *(
                    device.send("/auth/register", body)
                    for device, body in zip(participants, bodies, strict=True)
                )
            )
            try:
                await asyncio.wait_for(checked.wait(), timeout=35)
                if interruption == "defer":
                    patch.setattr(auth, "provision", None)
                elif interruption != "none":
                    await interrupt_enrollment(app, owner, issued, interruption)
            finally:
                resume.set()
                results = await pending
        users = (await owner.read("/admin/users"))["items"]
        invites = (await owner.read("/admin/invitations"))["items"]
        assert len(invites) == len(issued)
        jobs = auth.db.execute("SELECT user_id FROM maintenance_jobs").fetchall()
        assert all("injected" not in r.text for r in results)
        if interruption not in ("none", "defer"):
            status, reason = {
                "close": (403, "USER_ACCESS_CLOSED"),
                "rollback": (503, "SERVICE_UNAVAILABLE"),
            }.get(interruption, (422, "REGISTRATION_FAILED"))
            assert all(
                r.status_code == status and r.json()["code"] == reason for r in results
            )
            assert len(users) == 1 and not jobs
            expected = "unused" if interruption == "rollback" else "revoked"
            assert all(i["state"] == expected for i in invites)
            if interruption == "rollback":
                auth.db.execute("DROP TRIGGER fail_enrollment")
                assert (
                    await participants[0].send("/auth/register", bodies[0])
                ).status_code == 201
            return

        deferred = interruption == "defer"
        success = 202 if deferred else 201
        assert sorted(r.status_code for r in results) == [success] + [422] * (count - 1)
        assert all(
            r.json()["code"] == "REGISTRATION_FAILED"
            for r in results
            if r.status_code != success
        )
        assert len(users) == 2
        (winner,) = [u for u in users if u["role"] == "user"]
        assert winner["state"] == ("provisioning" if deferred else "active")
        index = next(i for i, r in enumerate(results) if r.status_code == success)
        assert [i["id"] for i in invites if i["state"] == "used"] == [
            issued[0 if shared_code else index]["id"]
        ]
        assert sum(i["state"] == "unused" for i in invites) == len(issued) - 1
        assert [row["user_id"] for row in jobs] == ([winner["id"]] if deferred else [])
        if deferred:
            replay = await participants[index].send("/auth/register", bodies[index])
            assert (
                replay.status_code == 422
                and replay.json()["code"] == "REGISTRATION_FAILED"
            )
            assert await auth.provision(winner["id"])
            users = (await owner.read("/admin/users"))["items"]
            assert [
                u["id"] for u in users if u["role"] == "user" and u["state"] == "active"
            ] == [winner["id"]]


@pytest.mark.parametrize("open_first", [True, False])
async def test_policy_revision_serializes_open_and_sandbox_off(site, open_first):
    _, owner = site
    await owner.gate(False)
    path = "/admin/policy"
    revision = (await owner.read(path))["revision"]
    choices = [{"user_access_enabled": True}, {"sandbox_mode": "off"}]
    if not open_first:
        choices.reverse()
    replies = await asyncio.gather(
        *(owner.send(path, body, method="PATCH", version=revision) for body in choices)
    )
    assert sorted(r.status_code for r in replies) == [200, 409]
    winner, loser = sorted(replies, key=lambda r: r.status_code)
    assert loser.json()["code"] == "REVISION_CONFLICT"
    policy = await owner.read(path)
    assert winner.json() == policy and policy["revision"] == revision + 1
    assert (policy["user_access_enabled"], policy["sandbox_mode"]) in (
        (True, "auto"),
        (False, "off"),
    )


@pytest.mark.parametrize("initially_open", [False, True])
async def test_login_started_before_gate_reopens_cannot_enter_new_epoch(
    site, monkeypatch, initially_open
):
    app, owner = site
    async with devices(app, 2) as (member_device, other):
        _, password = await member(owner, member_device)
        if not initially_open:
            await owner.gate(False)
        checked, resume = pause_password_job(app, monkeypatch)
        pending = asyncio.create_task(other.login(MEMBER, password))
        await asyncio.wait_for(checked.wait(), timeout=10)
        if initially_open:
            await owner.gate(False)
        await owner.gate(True)
        resume.set()
        denied = await pending
        assert denied.status_code == 401 and denied.json()["code"] == "LOGIN_FAILED"
        assert "set-cookie" not in denied.headers
        assert await member_device.check() == "anonymous"
        assert (await other.login(MEMBER, password)).status_code == 200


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


async def test_concurrent_recovery_invalidates_late_reauth(site, monkeypatch):
    app, owner = site
    async with devices(app, 3) as (phone, first, second):
        row, password = await member(owner, phone)
        issue = await owner.send(
            f"/admin/users/{row['id']}/recovery-codes", version=row["revision"]
        )
        assert issue.status_code == 201
        checked, resume = pause_password_job(app, monkeypatch)
        reauth = asyncio.create_task(phone.send("/auth/reauth", {"password": password}))
        await asyncio.wait_for(checked.wait(), timeout=10)
        simultaneous_hashes(app.state.identity, monkeypatch, 2)
        passwords = [token(), token()]
        responses = await asyncio.gather(
            *(
                device.send(
                    "/auth/recover",
                    dict(email=MEMBER, recovery_code=issue.json()["code"], **pair(new)),
                )
                for device, new in zip((first, second), passwords, strict=True)
            )
        )
        resume.set()
        rejected = await reauth
        assert (
            rejected.status_code == 401 and rejected.json()["code"] == "SESSION_INVALID"
        )
        assert sorted(r.status_code for r in responses) == [204, 422]
        assert await phone.check() == "anonymous"
        successful = 0 if responses[0].status_code == 204 else 1
        assert (await phone.login(MEMBER, password)).status_code == 401
        assert (await phone.login(MEMBER, passwords[1 - successful])).status_code == 401
        assert (await phone.login(MEMBER, passwords[successful])).status_code == 200
        assert len((await phone.read("/auth/sessions"))["items"]) == 1


@pytest.mark.parametrize("delay_recovery", [True, False])
async def test_recovery_and_password_change_cannot_both_commit(
    site, monkeypatch, delay_recovery
):
    app, owner = site
    async with devices(app, 2) as (phone, other):
        row, old = await member(owner, phone)
        issue = await owner.send(
            f"/admin/users/{row['id']}/recovery-codes", version=row["revision"]
        )
        assert issue.status_code == 201
        recovery_password, new_password = token(), token()
        recovery = other.send(
            "/auth/recover",
            dict(
                email=MEMBER,
                recovery_code=issue.json()["code"],
                **pair(recovery_password),
            ),
        )
        change = phone.send(
            "/auth/password", dict(current_password=old, **pair(new_password))
        )
        late, early = (recovery, change) if delay_recovery else (change, recovery)
        with monkeypatch.context() as patch:
            checked, resume = pause_password_job(app, patch, "hash")
            task = asyncio.create_task(late)
            await asyncio.wait_for(checked.wait(), timeout=10)
        try:
            assert (await early).status_code == 204
        finally:
            resume.set()
            denied = await task
        assert (denied.status_code, denied.json()["code"]) == (
            (422, "RECOVERY_FAILED") if delay_recovery else (401, "SESSION_INVALID")
        )
        assert await phone.check() == "anonymous"
        assert (await phone.login(MEMBER, old)).status_code == 401
        winner = new_password if delay_recovery else recovery_password
        assert (await phone.login(MEMBER, winner)).status_code == 200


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
        row, _ = await member(owner, phone)
        async with delayed_request(app, phone, "/auth/sessions", "GET") as waiting:
            disabled = await owner.send(
                f"/admin/users/{row['id']}/disable", version=row["revision"]
            )
            assert disabled.status_code == 200
        reply = waiting.result()
        assert reply.status_code in (401, 403)
        assert "items" not in reply.json()
        assert phone.view["session"]["id"] not in reply.text


async def test_in_flight_refresh_is_invalid_after_gate_cycle(site):
    app, owner = site
    async with devices(app, 1) as (phone,):
        _, password = await member(owner, phone)
        async with delayed_request(app, phone, "/auth/refresh", "POST") as waiting:
            await owner.gate(False)
            await owner.gate(True)
        result = waiting.result()
        assert result.status_code == 401 and result.json()["code"] == "SESSION_INVALID"
        assert "set-cookie" not in result.headers
        assert await phone.check() == "anonymous"
        assert (await phone.login(MEMBER, password)).status_code == 200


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
