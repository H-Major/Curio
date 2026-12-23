"""The local program budget cannot lengthen a remote call or outlive a grant."""

import asyncio
import time

import pytest
from test_personal_connections import (
    add,
    ask_remote,
    condition,
    idle,
    key_body,
    root,
    site,
    vault,
)

from db import Fault
from identity.security import token
from personal_connections.timing import inspection


async def test_early_contact_ends_local_time_and_reuses_the_online_budget():
    now = 0
    timer = None
    with pytest.raises(Fault, match="HARNESS_UNAVAILABLE"):
        async with inspection(lambda: now) as timer:
            now += 27
            with timer.local("verify"):
                with pytest.raises(Fault, match="PERMISSION_DENIED"):
                    timer.contact()
                now += 32
            with timer.local("bootstrap"):
                now += 23
                timer.contact()
                assert timer.step == "online"
                now += 2
                timer.check()
            now += 1
            timer.check()
            pytest.fail("the online allowance was reset")
    assert now == 30 + 32 + 23  # All three stages reached their expected elapsed time.
    assert timer is not None and not timer.active
    with pytest.raises(Fault):
        timer.contact()


@pytest.mark.parametrize("step, seconds", [("verify", 45), ("bootstrap", 30)])
async def test_shared_catalog_budget_per_stage(step, seconds):
    now = 0
    with pytest.raises(Fault, match="HARNESS_UNAVAILABLE"):
        async with inspection(lambda: now) as timer:
            with timer.local(step):
                now += seconds - 1
            with timer.local(step):
                now += 1
                timer.check()
                pytest.fail("a second record borrowed more local time")


@pytest.mark.parametrize("step", ["online", "verify", "bootstrap"])
async def test_real_timer_cancels_work_and_cannot_be_extended_by_clock_rollback(step):
    now = time.time()
    timer = None
    retired = asyncio.Event()
    with pytest.raises(TimeoutError):
        async with inspection(lambda: now, **{step: 0.05}) as timer:
            try:
                now -= 3600
                if step == "online":
                    await asyncio.Event().wait()
                else:
                    with timer.local(step):
                        await asyncio.Event().wait()
            finally:
                retired.set()
    assert retired.is_set() and timer is not None and not timer.active


@pytest.mark.parametrize(
    "stage, during_io, code",
    [
        (None, False, "CONNECTION_CHECK_TIMEOUT"),
        (None, True, "CONNECTION_CHECK_TIMEOUT"),
        ("catalog", True, "CONNECTION_CATALOG_TIMEOUT"),
        ("refresh", False, "CONNECTION_REFRESH_TIMEOUT"),
        ("program", False, "CONNECTION_PROGRAM_TIMEOUT"),
    ],
)
async def test_check_timeout_is_actionable_and_does_not_publish(
    tmp_path, monkeypatch, stage, during_io, code
):
    from personal_connections import actions

    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    h = "opencode"
    async with site(tmp_path, h) as (driver, _, actor):
        page = await actor.get(root(h))
        saved = await actor.request(
            "POST", add(h), key_body(h, token()), headers=condition(page["revision"])
        )
        now = 0
        calls = []

        async def inspect(ctx, secret):
            nonlocal now
            calls.append(True)
            ctx.timing.check_stage = stage
            if during_io:
                await asyncio.Event().wait()
            now += 13
            ctx.authorize()
            pytest.fail("an expired check was allowed to proceed")

        monkeypatch.setattr(driver, "inspect", inspect)
        monkeypatch.setattr(
            actions, "inspection", lambda clock: inspection(lambda: now, online=0.5)
        )
        error = await actor.request("POST", root(h) + "/check", status=503)
        assert error["code"] == code and calls == [True]
        assert (await actor.get(root(h)))["connections"] == saved["connections"]


@pytest.mark.parametrize("h", ["antigravity", "codex"])
async def test_prepare_retries_stale_catalog_and_reports_inspection_stage(
    tmp_path, monkeypatch, h
):
    from personal_driver import fingerprint

    from personal_connections import Result, native, service
    from personal_connections.native_sources import Candidate
    from personal_credentials import Model, Profile

    identity = fingerprint("account")
    google = h == "antigravity"
    source = Candidate(
        Profile(
            alias="local",
            kind="google" if google else "codex",
            provider="google" if google else "openai",
            purpose="oauth",
            identity=None if google else identity,
        ),
        token(),
        "host",
    )
    attempts = 0

    async def inspect(ctx, secret):
        nonlocal attempts
        attempts += 1
        if google:
            # Google can only restore a snapshot after resolving the account.
            await ctx.discovery.identify(identity)
        if attempts == 2:
            raise Fault("PROVIDER_UNAVAILABLE", 503)
        if attempts == 3:
            ctx.timing.check_stage = "catalog"
            await asyncio.Event().wait()
        model = Model(
            id="test", agent="agent", program_fingerprint=ctx.program.fingerprint
        )
        return Result(identity, secret, [model])

    def scan(owner, harness):
        return ({source.connection(owner, h).origin: source} if harness == h else {}), 0

    monkeypatch.setattr(native, "scan", scan)
    async with site(tmp_path, h) as (driver, actor, _):
        gateway = actor.app.state.gateway
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        monkeypatch.setattr(driver, "inspect", inspect)
        await actor.request(
            "PATCH", "/connection/native", {"enabled": True}, headers=condition(1)
        )
        refresh = root(h) + "/native/refresh"
        await actor.request("POST", refresh)

        async def selected():
            page = await actor.get("/capabilities")
            entry = next(row for row in page["harnesses"] if row["harness_id"] == h)
            return entry["models"][0]

        model = await selected()
        assert model["catalog_state"] == "ready"
        await actor.request("POST", refresh, {"force": True})
        stale = await selected()
        assert stale["catalog_state"] == "stale" and attempts == 2
        assert stale["catalog_error"] == "PROVIDER_UNAVAILABLE"
        url = root(h) + "/models/query"
        query = {"view": "capabilities", "ids": [model["id"]], "prepare": True}
        with monkeypatch.context() as patch:
            patch.setattr(
                service, "inspection", lambda clock, **kw: inspection(clock, online=0.1)
            )
            error = await actor.request("POST", url, query, status=503)
        assert error["code"] == "CONNECTION_CATALOG_TIMEOUT"
        assert (await selected())["catalog_error"] == error["code"]
        if h == "codex":
            sent = []

            async def generate(ctx, secret, turn):
                ctx.authorize()
                sent.append((turn.model.id, secret == source.secret))
                turn.delta("answer")

            monkeypatch.setattr(gateway.driver, "generate", generate)
            await ask_remote(actor, h, model["id"])
            assert sent == [("test", True)] and attempts == 3
        restored = await actor.request("POST", url, query)
        assert restored["models"] == [model] and attempts == 4


@pytest.mark.parametrize("step", ["verify", "bootstrap"])
async def test_logout_interrupts_local_preparation_without_publishing(
    tmp_path, monkeypatch, step
):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    h = "opencode"
    async with site(tmp_path, h) as (driver, _, actor):
        entered, closed = asyncio.Event(), asyncio.Event()

        async def start(ctx, secret):
            ctx.authorize()
            with ctx.timing.local(step):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    closed.set()

        monkeypatch.setattr(driver, "inspect", start)
        before = await actor.get(root(h))
        result = asyncio.create_task(
            actor.send(
                "POST",
                add(h),
                key_body(h, token()),
                headers=condition(before["revision"]),
            )
        )
        await asyncio.wait_for(entered.wait(), 4)
        assert (await actor.device.send("/auth/logout")).status_code == 204
        blocked = await asyncio.wait_for(result, 4)
        assert (
            blocked.status_code == 401 and blocked.json()["code"] == "SESSION_INVALID"
        )
        await idle(actor.app.state.gateway.connections, h)
        assert closed.is_set() and not vault(actor).list(h).connections
