"""MU-07 concurrent dsh. Real account gateway, vault, scheduler and isolated ACP.

Set CURIO_TEST_DSH to the reviewed npm entry and use a fresh HOME.
Only the outermost provider transport receives synthetic responses.
"""

import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager

import pytest
from check_isolated_dsh import Synthetic, sse
from leased_client import isolated_owners

from account_programs import approved
from db import uid
from isolation import egress
from isolation.dsh.account import API
from isolation.process import machine

PAGE = "/connection/dsh"


def revision(row):
    return {"if-match": f'"{row["revision"]}"'}


async def select_program(admin):
    started = time.monotonic()
    await admin.request(
        "PATCH", PAGE + "/program", {"path": os.environ["CURIO_TEST_DSH"]}
    )
    print(f"dsh selection {time.monotonic() - started:.3f}s", flush=True)
    program = admin.app.state.gateway.programs.get("dsh")
    assert approved(program, machine())
    assert (
        program
        and program.script
        and program.script.is_relative_to(admin.app.state.gateway.auth.store.root)
    )
    return program


async def enable(admin):
    await select_program(admin)
    await admin.request(
        "PATCH",
        "/admin/harnesses/dsh",
        {"enabled": True},
        headers=revision(await admin.get("/admin/policy")),
    )


async def connect(actor, site):
    page = await actor.get(PAGE)
    if not page["enabled"]:
        page = await actor.request(
            "PATCH", PAGE + "/activation", {"enabled": True}, headers=revision(page)
        )
    assert page["key_supported"] and not page["connections"]
    page = await actor.request(
        "POST",
        PAGE + "/connections",
        {"kind": "api_key", "alias": "同名连接", "key": site.secret},
        headers=revision(page),
    )
    caps = await actor.get("/capabilities")
    assert site.secret not in json.dumps([page, caps])
    item = page["connections"][0]
    harness = next(h for h in caps["harnesses"] if h["harness_id"] == "dsh")
    model = harness["models"][0]
    assert model["connection_id"] == item["id"]
    combo = {
        "model": model["id"],
        "effort": next((e["value"] for e in model["efforts"]), None),
    }
    await actor.patch_settings({
            "search_enabled": False,
            "harness_preferences": {"dsh":{"default":combo}},
        },
    )
    return item, combo


async def ask(actor, combo, question):
    projects = await actor.get("/projects")
    tree = await actor.request(
        "POST",
        "/trees",
        {"project_id": actor.project, "title": "同名树", "harness_id": "dsh"},
        status=201,
        headers={
            "idempotency-key": uid(),
            "x-catalog-revision": str(projects["catalog_revision"]),
        },
    )
    branch = tree["root_branch"]["id"]
    answer = await actor.request(
        "POST",
        f"/branches/{branch}/questions",
        {"question": question, "tip_version_id": None, "harness_id":"dsh", **combo},
        status=202,
        headers={"idempotency-key": uid()},
    )
    return answer["run_id"]


async def done(actor, run):
    async with asyncio.timeout(60):
        while actor.app.state.gateway.tasks.busy(actor.jobs):
            await asyncio.sleep(0.1)
        return await actor.get("/runs/" + run)


async def test_dsh_two_accounts_and_immediate_withdrawal(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    keys.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "master.json"))
    passwords = (secrets.token_urlsafe(30), secrets.token_urlsafe(30))
    async with isolated_owners(tmp_path, monkeypatch, passwords) as (admin, a, b):
        sites = {actor.id: Synthetic() for actor in (a, b)}
        tokens = {actor.id: secrets.token_hex(10) for actor in (a, b)}
        prompts = {actor.id: [] for actor in (a, b)}
        both = asyncio.Event()
        blocked = asyncio.Event()
        release = asyncio.Event()
        start = time.monotonic()

        def elapsed(stage):
            # Report only the stage and a relative time, never account data.
            print(f"dsh {stage} {time.monotonic() - start:.3f}s", flush=True)

        @asynccontextmanager
        async def upstream(ctx, route, method, msg):
            ctx.authorize()
            assert route.upstream == API
            site = sites[ctx.owner]
            async with site.exchange(ctx, route, method, msg) as result:
                if msg.path == "/models":
                    elapsed("models")
                    yield result
                    return
                assert msg.path == "/anthropic/v1/messages"
                packet = json.loads(msg.body)
                prompt = json.dumps(packet["messages"])
                prompts[ctx.owner].append(prompt)
                elapsed("prompt")
                if all(prompts.values()):
                    both.set()
                await asyncio.wait_for(both.wait(), 55)
                if "WITHDRAW-" in prompt:
                    blocked.set()
                    await release.wait()
                ctx.authorize()
                yield sse(packet["model"], True, "REPLY-" + tokens[ctx.owner])

        monkeypatch.setattr(egress, "exchange", upstream)
        await enable(admin)
        await enable(b)
        print("program ready", flush=True)
        for actor, password in zip((a, b), passwords, strict=True):
            response = await actor.device.send("/auth/reauth", {"password": password})
            assert response.status_code == 200
            actor.view = actor.device.view = response.json()
            assert actor.view["user"]["id"] == actor.id
        (item_a, combo_a), (item_b, combo_b) = await asyncio.gather(
            connect(a, sites[a.id]), connect(b, sites[b.id])
        )
        assert item_a["id"] != item_b["id"] and combo_a != combo_b
        assert item_a["id"] not in json.dumps(await b.get(PAGE))
        assert item_b["id"] not in json.dumps(await admin.get(PAGE))
        assert (
            await b.send(
                "DELETE",
                PAGE + "/connections/" + item_a["id"],
                headers=revision(item_a),
            )
        ).status_code == 404
        print("isolated connections", flush=True)
        start = time.monotonic()
        ra, rb = await asyncio.gather(
            ask(a, combo_a, "PROMPT-" + tokens[a.id]),
            ask(b, combo_b, "PROMPT-" + tokens[b.id]),
        )
        assert ra != rb
        elapsed("accepted")
        for actor, other, rid in ((a, b, ra), (b, a, rb)):
            mine, theirs = tokens[actor.id], tokens[other.id]
            run = await done(actor, rid)
            elapsed("terminal")
            assert run["status"] == "completed", run.get("error_code")
            assert "REPLY-" + mine in run["text"] and theirs not in run["text"]
            assert len(prompts[actor.id]) == 1
            assert (
                "PROMPT-" + mine in prompts[actor.id][0]
                and theirs not in prompts[actor.id][0]
            )
            assert (await other.send("GET", "/runs/" + rid)).status_code == 404
            export = await actor.send("GET", f"/projects/{actor.project}/export")
            assert (
                export.status_code == 200
                and "REPLY-" + mine in export.text
                and theirs not in export.text
            )
            assert not any(s.secret in export.text for s in sites.values())
        assert both.is_set()
        print("concurrent answers", flush=True)
        start = time.monotonic()
        ra = await ask(a, combo_a, "WITHDRAW-" + tokens[a.id])
        elapsed("withdrawal accepted")
        try:
            await asyncio.wait_for(blocked.wait(), 55)
            await a.request(
                "DELETE",
                PAGE + "/connections/" + item_a["id"],
                headers=revision(item_a),
            )
            assert (await done(a, ra))["status"] != "completed"
            elapsed("withdrawn")
        finally:
            release.set()
        assert not (await a.get(PAGE))["connections"]
        assert (await b.get(PAGE))["connections"] == [item_b]
        start = time.monotonic()
        rb = await ask(b, combo_b, "ACTIVE-" + tokens[b.id])
        elapsed("independent accepted")
        assert (await done(b, rb))["status"] == "completed"
        elapsed("independent completed")
        assert len(prompts[a.id]) == len(prompts[b.id]) == 2
        for path in tmp_path.glob("**/state/users/**/*"):
            if path.is_file():
                data = path.read_bytes()
                assert not any(s.secret.encode() in data for s in sites.values())


pytestmark = pytest.mark.usefixtures("managed_model_calls")
