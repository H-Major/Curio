"""The local program budget cannot lengthen a remote call or outlive a grant."""

import asyncio
import time

import pytest
from test_personal_connections import add, condition, idle, key_body, root, site, vault

from db import Fault
from identity.security import token
from personal_connections.timing import inspection


async def test_early_contact_ends_local_time_and_reuses_the_online_budget():
    now = 0
    timer = None
    with pytest.raises(Fault, match="HARNESS_UNAVAILABLE"):
        async with inspection(lambda: now) as timer:
            now += 9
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


@pytest.mark.parametrize("step", ["verify", "bootstrap"])
async def test_logout_interrupts_local_preparation_without_publishing(
    tmp_path, monkeypatch, step
):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIOTREE_VAULT_KEY_FILE", str(keys / "master.json"))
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
