"""MU-07 site, vault, scheduler and real CLI. Only the billable upstream is synthetic."""

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from types import SimpleNamespace

from check_isolated_opencode import Fixture
from leased_client import COMBO, Actor, accounts
from test_identity_races import MEMBER, devices, member

from db import uid
from isolation import egress

PAGE = "/connection/opencode"
GLOBAL = "/admin/harnesses/opencode"


def tag(obj):
    return {"if-match": f'"{obj["revision"]}"'}


async def enable(admin):
    await admin.request(
        "PATCH", PAGE + "/program", {"path": os.environ["CURIOTREE_TEST_OPENCODE"]}
    )
    await admin.request(
        "PATCH",
        GLOBAL,
        {"enabled": True},
        headers=tag(await admin.get("/admin/policy")),
    )


async def connect(actor, service, marker):
    page = await actor.get(PAGE)
    if not page["enabled"]:
        page = await actor.request(
            "PATCH", PAGE + "/activation", {"enabled": True}, headers=tag(page)
        )
    key = secrets.token_urlsafe(36)
    service.people[actor.id] = SimpleNamespace(text=marker, key=key, calls=0)
    page = await actor.request(
        "POST",
        PAGE + "/connect",
        {"kind": "provider", "provider": "deepseek", "alias": "同名连接", "key": key},
        headers=tag(page),
    )
    return await choose(actor, page, key)


async def choose(actor, page, key):
    caps = await actor.get("/capabilities")
    assert key not in json.dumps([page, caps])
    item = page["connections"][0]
    h = next(h for h in caps["harnesses"] if h["harness_id"] == "opencode")
    assert h["models"], h
    model = next(
        (m for m in h["models"] if m["native_id"].endswith("/deepseek-v4.1-flash")),
        h["models"][0],
    )
    cid = model["connection_id"]
    assert cid in model["id"] and item["id"] == cid
    choice = {
        "model": model["id"],
        "effort": next((e["value"] for e in model["efforts"]), None),
    }
    await actor.request(
        "PATCH",
        "/settings",
        {
            "search_enabled": False,
            "harness_preferences": {
                "opencode": {**choice, "visible_models": {cid: [model["id"]]}}
            },
        },
    )
    return item, choice


async def ask(actor, choice, marker, *, key=None):
    current = await actor.get("/projects")
    data = await actor.request(
        "POST",
        "/trees",
        {"project_id": actor.project, "title": "同名树", "harness_id": "opencode"},
        status=201,
        headers={
            "idempotency-key": uid(),
            "x-catalog-revision": str(current["catalog_revision"]),
        },
    )
    bid = data["root_branch"]["id"]
    run = await actor.request(
        "POST",
        f"/branches/{bid}/questions",
        {"question": "PROMPT-" + marker, "tip_version_id": None, **choice},
        status=202,
        headers={"idempotency-key": key or uid()},
    )
    return run["run_id"]


async def done(actor, rid):
    async with asyncio.timeout(100):
        while actor.app.state.gateway.tasks.busy(actor.jobs):
            await asyncio.sleep(0.05)
        return await actor.get("/runs/" + rid)


async def test_two_accounts_and_immediate_withdrawal(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIOTREE_VAULT_KEY_FILE", str(keys / "master.json"))
    service = Fixture()
    entered, release = asyncio.Event(), asyncio.Event()
    wait = False

    @asynccontextmanager
    async def upstream(ctx, route, method, message):
        async with service.exchange(ctx, route, method, message) as response:
            if wait:
                entered.set()
                await release.wait()
            yield response

    monkeypatch.setattr(egress, "exchange", upstream)
    async with accounts(tmp_path) as (admin, a, b):
        await enable(admin)
        (item_a, combo_a), (item_b, combo_b) = await asyncio.gather(
            connect(a, service, "ALPHA"), connect(b, service, "BRAVO")
        )
        assert item_a["id"] != item_b["id"] and combo_a != combo_b
        assert item_a["id"] not in json.dumps(await admin.get(PAGE))
        same = uid()
        ra, rb = await asyncio.gather(
            ask(a, combo_a, "ALPHA", key=same), ask(b, combo_b, "BRAVO", key=same)
        )
        assert ra != rb
        for actor, other, rid, mine, theirs in [
            (a, b, ra, "ALPHA", "BRAVO"),
            (b, a, rb, "BRAVO", "ALPHA"),
        ]:
            status = await done(actor, rid)
            assert status["status"] == "completed", status
            assert (await other.send("GET", "/runs/" + rid)).status_code == 404
            result = await actor.send("GET", f"/projects/{actor.project}/export")
            assert (
                result.status_code == 200
                and mine in result.text
                and theirs not in result.text
            )
            assert service.people[actor.id].key not in result.text
            assert service.people[actor.id].calls == 1
            prompt = next(
                json.dumps(data) for label, data in service.requests if label == mine
            )
            assert "PROMPT-" + mine in prompt and theirs not in prompt
        wait = True
        ra = await ask(a, combo_a, "CANCEL")
        await asyncio.wait_for(entered.wait(), 55)
        busy = await admin.request(
            "PATCH",
            PAGE + "/program",
            {"path": os.environ["CURIOTREE_TEST_OPENCODE"]},
            status=409,
        )
        assert busy["code"] == "VERSION_BUSY"
        await a.request(
            "PATCH",
            PAGE + "/connections/" + item_a["id"] + "/activation",
            {"enabled": False},
            headers=tag(item_a),
        )
        status = await done(a, ra)
        assert status["status"] == "cancelled"
        release.set()
        assert (await b.get(PAGE))["connections"][0] == item_b
        assert (await done(b, await ask(b, combo_b, "STILL-ACTIVE")))[
            "status"
        ] == "completed"


async def test_device_exit_keeps_accepted_turn_global_stop_terminates_it(
    tmp_path, monkeypatch
):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIOTREE_VAULT_KEY_FILE", str(keys / "master.json"))
    service = Fixture()
    entered, release, closed = asyncio.Event(), asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def upstream(ctx, route, method, message):
        async with service.exchange(ctx, route, method, message) as response:
            entered.set()
            try:
                await release.wait()
                ctx.authorize()
                yield response
            finally:
                closed.set()

    monkeypatch.setattr(egress, "exchange", upstream)
    async with (
        accounts(tmp_path, members=0) as (admin,),
        devices(admin.app, 2) as (d1, d2),
    ):
        await enable(admin)
        _, password = await member(admin.device, d1)
        assert (await d2.login(MEMBER, password)).status_code == 200
        phone, desk = (
            await Actor(admin.app, d1).open(),
            await Actor(admin.app, d2).open(),
        )
        await phone.request(
            "PATCH", "/settings", {**COMBO, "first_use_confirmed": True}
        )
        _, choice = await connect(phone, service, "PRIVATE")
        rid = await ask(phone, choice, "KEEP")
        await asyncio.wait_for(entered.wait(), 55)
        assert (await d1.send("/auth/logout")).status_code == 204
        assert (await phone.send("GET", "/runs/" + rid)).status_code == 401
        assert not closed.is_set()
        release.set()
        assert (await done(desk, rid))["status"] == "completed"
        assert closed.is_set()
        for signal in (entered, release, closed):
            signal.clear()
        rid = await ask(desk, choice, "REVOKE")
        await asyncio.wait_for(entered.wait(), 55)
        await admin.request(
            "PATCH",
            GLOBAL,
            {"enabled": False},
            headers=tag(await admin.get("/admin/policy")),
        )
        await asyncio.wait_for(closed.wait(), 10)
        assert (await done(desk, rid))["status"] == "cancelled"
        assert not admin.app.state.gateway.programs.busy("opencode")
        release.set()
