"""MU-07 site, vault, scheduler and real CLI. Only the billable upstream is synthetic."""

import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from check_isolated_opencode import Fixture, completion
from leased_client import COMBO, Actor, accounts, isolated_owners
from test_identity_races import another_device, devices

from db import uid
from isolation import egress

PAGE = "/connection/opencode"
GLOBAL = "/admin/harnesses/opencode"


def tag(obj):
    return {"if-match": f'"{obj["revision"]}"'}


async def enable(admin):
    await admin.request(
        "PATCH", PAGE + "/program", {"path": os.environ["CURIO_TEST_OPENCODE"]}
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
    model = next(m for m in h["models"] if m["connection_id"] == item["id"])
    cid = model["connection_id"]
    assert cid in model["id"] and item["id"] == cid
    choice = {
        "model": model["id"],
        "effort": next((e["value"] for e in model["efforts"]), None),
    }
    await actor.patch_settings({
            "search_enabled": False,
            "harness_preferences": {"opencode":{"default":choice}},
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
        {"question": "PROMPT-" + marker, "tip_version_id": None, "harness_id":"opencode", **choice},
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
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    service = Fixture()
    service.mode = "workbench"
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
    async with isolated_owners(tmp_path, monkeypatch) as (admin, a, b):
        await enable(admin)
        await enable(b)
        (item_a, combo_a), (item_b, combo_b) = await asyncio.gather(
            connect(a, service, "ALPHA"), connect(b, service, "BRAVO")
        )
        assert item_a["id"] != item_b["id"] and combo_a != combo_b
        assert item_a["id"] not in json.dumps(await b.get(PAGE))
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
            {"path": os.environ["CURIO_TEST_OPENCODE"]},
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
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    service = Fixture()
    service.mode = "workbench"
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
        await another_device(admin.device, d1)
        await another_device(admin.device, d2)
        phone, desk = (
            await Actor(admin.app, d1).open(),
            await Actor(admin.app, d2).open(),
        )
        await phone.patch_settings({"confirm_selection":{"harness_id":"fake",**COMBO}}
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


async def test_fork_at_older_answer(tmp_path, monkeypatch):
    """NF-02. Real ACP and sandbox, three and only three synthetic model requests."""
    from isolation import opencode

    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    class PlainAnswers(Fixture):
        def inference(self, actor, ctx, header, data):
            assert header.get("authorization") == "Bearer " + actor.key
            assert actor.key not in json.dumps(data)
            tools = {t["function"]["name"] for t in data.get("tools", [])}
            from opencode.runtime import WORK_TOOLS

            assert tools <= WORK_TOOLS | {
                "runtime_delegate_task",
                "runtime_execute_code",
            }
            self.requests.append((actor.text, data))
            return completion(data["model"], actor.text)

    service = PlainAnswers()
    monkeypatch.setattr(egress, "exchange", service.exchange)
    fork_at = opencode.fork_at
    forks = []

    async def record(*args):
        child = await fork_at(*args)
        forks.append(child)
        return child

    monkeypatch.setattr(opencode, "fork_at", record)
    async with accounts(tmp_path, members=1) as (admin, user):
        await enable(admin)
        _, choice = await connect(user, service, "answer")
        first = await done(user, await ask(user, choice, "first"))
        assert first["status"] == "completed"
        branch = "/branches/" + first["branch_id"]

        async def submit(path, **data):
            return await user.request(
                "POST",
                branch + path,
                dict(choice, harness_id="opencode", **data),
                status=202,
                headers={"idempotency-key": uid()},
            )

        second = await submit(
            "/questions", question="second", tip_version_id=first["answer_version_id"]
        )
        assert (await done(user, second["run_id"]))["status"] == "completed"
        request = await submit(
            "/children",
            title="fork",
            question="child",
            revision=(await user.get(branch))["revision"],
            anchor={"kind": "answer", "message_version_id": first["answer_version_id"]},
        )
        async with asyncio.timeout(100):
            while user.app.state.gateway.tasks.busy(user.jobs):
                await asyncio.sleep(0.05)
        created = await user.get("/requests/" + request["request_id"])
        assert created["status"] == "ready"
        assert (await done(user, created["run_id"]))["status"] == "completed"
        assert len(forks) == 1 and forks[0]
        inputs = [
            [m["content"] for m in data["messages"] if m["role"] in ("user", "assistant")]
            for _, data in service.requests
        ]
        assert list(map(len, inputs)) == [1, 3, 3]
        assert inputs[0] == inputs[1][:1] and inputs[1][:2] == inputs[2][:2]
        assert "PROMPT-first" in inputs[0][0] and "second" in inputs[1][-1]
        assert "child" in inputs[2][-1] and "second" not in str(inputs[2])


async def test_answer_workspace_delivery(tmp_path, monkeypatch):
    """NH-01: real account, OpenCode, private Python, simulated upstream."""
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))

    class Delivery(Fixture):
        def inference(self, actor, ctx, header, data):
            assert header.get("authorization") == "Bearer " + actor.key
            assert actor.key not in json.dumps(data)
            assert "opencode_worktree_remove" not in {
                t["function"]["name"] for t in data["tools"]
            }
            self.requests.append(data)
            if len(self.requests) == 1:
                return completion(
                    data["model"],
                    tool=("write", {"path": "/work/marker.txt", "content": "created"}),
                )
            if len(self.requests) == 2:
                return completion(
                    data["model"],
                    tool=(
                        "runtime_execute_code",
                        {
                            "runtime": "python",
                            "code": "from pathlib import Path\nPath('/outputs/table.csv').write_text('x,y\\n2,3')\nprint(Path('/work/marker.txt').read_text())",
                        },
                    ),
                )
            assert "created" in json.dumps(data["messages"][-1])
            return completion(data["model"], "[下载](outputs/table.csv)")

    service = Delivery()
    monkeypatch.setattr(egress, "exchange", service.exchange)
    async with accounts(tmp_path, members=1) as (admin, user):
        await enable(admin)
        _, choice = await connect(user, service, "answer")
        run = await done(user, await ask(user, choice, "deliver"))
        assert run["status"] == "completed", run.get("error")
        path = "/branches/" + run["branch_id"]
        branch = await user.get(path)
        (file,) = branch["turns"][0]["answer_versions"][0]["answer_files"]
        download = await user.send(
            "GET",
            path + "/attachments/" + file["attachment_id"] + "/content?download=true",
        )
        assert download.content == b"x,y\n2,3"
        assert len(service.requests) == 3


pytestmark = pytest.mark.usefixtures("managed_model_calls")
