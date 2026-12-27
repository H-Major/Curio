"""MU-07. Two independent personal sites for every OpenCode sign-in method, no upstream."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from check_account_opencode import PAGE, ask, choose, done, enable, tag
from check_isolated_opencode import Fixture
from leased_client import isolated_owners

from db import uid
from isolation import egress


async def endpoint(admin, monkeypatch):
    async def resolve(host, port):
        assert (host, port) == ("model.example.org", 443)
        return ["203.0.113.42"]

    monkeypatch.setattr("identity.policy.resolve_public", resolve)
    path = "/admin/endpoints"
    result = await admin.request(
        "POST",
        path,
        {"harness_id": "opencode", "base_url": "https://model.example.org/v1"},
        status=201,
        headers=tag(await admin.get(path)),
    )
    return result["items"][0]["id"]


async def connect(actor, other, fixture, mode, destination, marker):
    page = await actor.get(PAGE)
    if not page["enabled"]:
        page = await actor.request(
            "PATCH", PAGE + "/activation", {"enabled": True}, headers=tag(page)
        )
    kind = {"device": "console", "anonymous": "custom"}.get(mode, mode)
    person = fixture.session(None, kind, marker)
    fixture.people[actor.id] = fixture.people.pop(person.ctx.owner)
    body = {"kind": kind, "alias": "同名连接"}
    if mode == "device":
        result = await actor.request("POST", PAGE + "/login", body, headers=tag(page))
        query = PAGE + "?login_id=" + result["login"]["login_id"]
        await other.get(query, status=404)
        async with asyncio.timeout(60):
            while result["login"]["state"] == "pending":
                await asyncio.sleep(0.2)
                result = await actor.get(query)
        assert result["login"]["state"] == "complete"
        assert person.flow == ["issue", "redeem"]
    else:
        if mode in ("console", "custom"):
            body["key"] = person.key
        if kind == "custom":
            body.update(endpoint_id=destination, model_id="m" * 256)
            await actor.request(
                "POST",
                PAGE + "/connect",
                {**body, "model_id": "m" * 257},
                headers=tag(page),
                status=422,
            )
        result = await actor.request("POST", PAGE + "/connect", body, headers=tag(page))
    item, choice = await choose(actor, result, person.key)
    assert item["method"] == (
        "oauth"
        if mode == "device"
        else "anonymous"
        if mode in ("free", "anonymous")
        else "api_key"
    )
    if kind == "custom":
        assert choice["model"].endswith("ct-custom/" + body["model_id"])
        levels = ["default", "medium"]
        changed = await actor.request(
            "PATCH",
            PAGE + "/connections/" + item["id"] + "/efforts",
            {"model": choice["model"], "efforts": levels},
            headers=tag(item),
        )
        assert changed["connections"][0]["models"][0]["efforts"] == levels
        checked = await actor.request("POST", PAGE + "/check")
        item = checked["connections"][0]
        assert item["models"][0]["id"] == body["model_id"]
        assert item["models"][0]["efforts"] == levels
    return item, choice


@pytest.mark.parametrize("mode", ["free", "console", "device", "custom", "anonymous"])
async def test_two_accounts_by_sign_in_mode(tmp_path, monkeypatch, mode):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    fixture = Fixture()
    admitted = set()
    both = asyncio.Event()

    @asynccontextmanager
    async def upstream(ctx, route, method, message):
        async with fixture.exchange(ctx, route, method, message) as response:
            if not message.path.startswith("/console/"):
                admitted.add(ctx.owner)
                if len(admitted) == 2:
                    both.set()
                await asyncio.wait_for(both.wait(), 55)
                ctx.authorize()
            yield response

    monkeypatch.setattr(egress, "exchange", upstream)
    async with isolated_owners(tmp_path, monkeypatch) as (admin, a, b):
        await enable(admin)
        await enable(b)
        custom = mode in ("custom", "anonymous")
        left = await endpoint(admin, monkeypatch) if custom else None
        right = await endpoint(b, monkeypatch) if custom else None
        (ac, ax), (bc, bx) = await asyncio.gather(
            connect(a, b, fixture, mode, left, "FIRST"),
            connect(b, a, fixture, mode, right, "SECOND"),
        )
        assert ac["id"] != bc["id"] and ax != bx
        assert (await admin.get(PAGE))["connections"][0]["id"] == ac["id"]
        same = uid()
        ra, rb = await asyncio.gather(
            ask(a, ax, "FIRST", key=same), ask(b, bx, "SECOND", key=same)
        )
        for owner, other, rid, item in ((a, b, ra, ac), (b, a, rb, bc)):
            mine, theirs = fixture.people[owner.id], fixture.people[other.id]
            run = await done(owner, rid)
            assert run["status"] == "completed", run.get("error_code")
            assert mine.text in run["text"] and theirs.text not in run["text"]
            assert mine.calls == 1 and mine.key != theirs.key
            assert (await other.send("GET", "/runs/" + rid)).status_code == 404
            (prompt,) = [
                json.dumps(body)
                for label, body in fixture.requests
                if label == mine.text
            ]
            assert (
                "PROMPT-" + mine.text in prompt
                and "PROMPT-" + theirs.text not in prompt
            )
            assert not any(p.key in prompt or p.key in str(run) for p in (mine, theirs))
            await other.request(
                "DELETE",
                PAGE + "/connections/" + item["id"],
                headers=tag(item),
                status=404,
            )
        assert admitted == {a.id, b.id}
        await a.request("DELETE", PAGE + "/connections/" + ac["id"], headers=tag(ac))
        assert not (await a.get(PAGE))["connections"]
        assert (await b.get(PAGE))["connections"] == [bc]


pytestmark = pytest.mark.usefixtures("managed_model_calls")
