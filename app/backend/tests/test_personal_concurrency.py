"""Real task and connection admission with synthetic, local-only credentials."""

import asyncio

import pytest
from test_isolated_authority import go_connection
from test_personal_connections import (
    add,
    condition,
    key_body,
    root,
    settled,
    site,
    start,
    vault,
)

from db import Fault, uid
from identity.security import token
from personal_connections import Result


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(home / "keys.json"))


async def submit(actor, branch, model, *, key=None, status=202):
    return await actor.request(
        "POST",
        f"/branches/{branch}/questions",
        {
            "question": "hi",
            "tip_version_id": None,
            "harness_id": "opencode",
            "model": model,
            "effort": None,
        },
        headers={"idempotency-key": key or uid()},
        status=status,
    )


async def test_timeout_without_matching_snapshot_rejects_before_admission(
    monkeypatch, tmp_path
):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, _, _, provider, item, branch, model, _ = scenario
        provider.directory.state(
            "opencode", item.connection_id, "stale", "CONNECTION_CATALOG_TIMEOUT"
        )
        error = await submit(actor, branch, model, status=409)
        assert error["code"] == "CATALOG_UNAVAILABLE"
        assert not gateway.tasks.active


async def test_model_rejection_refreshes_after_release_without_replay(monkeypatch, tmp_path):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, _, _, item, branch, model, _ = scenario
        events = []

        async def rotate(ctx, secret):
            ctx.authorize()

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)

        async def generate(ctx, secret, turn):
            events.append("question")
            turn.feedback.denied = True
            turn.feedback.error = "MODEL_UNAVAILABLE"
            raise Fault("MODEL_UNAVAILABLE", 503)

        async def inspect(ctx, secret):
            ctx.authorize()
            events.append("refresh")
            return Result(identity=item.identity, models=item.models)

        monkeypatch.setattr(gateway.driver, "generate", generate)
        monkeypatch.setattr(driver, "inspect", inspect)
        run = await submit(actor, branch, model)
        await actor.wait_jobs()
        await gateway.connections.refresh.join(actor.id, "opencode", item.connection_id)
        assert events == ["question", "refresh"]
        assert (await actor.get("/runs/" + run["run_id"]))["error"]["code"] == "MODEL_UNAVAILABLE"


async def test_running_turn_survives_sibling_rotation(monkeypatch, tmp_path):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, grant, _, item, branch, model, _ = scenario
        other = await actor.request(
            "POST",
            "/trees",
            {"title": "second", "harness_id": "opencode", "project_id": actor.project},
            status=201,
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str(
                    (await actor.get("/projects"))["catalog_revision"]
                ),
            },
        )
        entered, rotated = asyncio.Event(), asyncio.Event()
        renewed = dict(grant, access=token(), refresh=token())
        callbacks = []

        async def rotate(ctx, secret):
            ctx.authorize()
            assert secret == grant and ctx.connection == item
            if entered.is_set():
                return Result(item.identity, renewed)

        async def generate(ctx, secret, turn):
            callbacks.append(turn.delta)
            if not entered.is_set():
                assert secret == grant
                turn.delta("first")
                entered.set()
                await asyncio.wait_for(rotated.wait(), 4)
                ctx.authorize()
                turn.delta(" continued")
            else:
                assert secret == renewed
                assert ctx.connection.execution_revision == item.revision
                assert ctx.connection.revision == item.revision + 1
                turn.delta("second")
                rotated.set()

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", generate)
        first = await submit(actor, branch, model)
        await asyncio.wait_for(entered.wait(), 4)
        second = await submit(actor, other["root_branch"]["id"], model)
        await actor.wait_jobs()
        for run, text in [(first, "first continued"), (second, "second")]:
            state = await actor.get("/runs/" + run["run_id"])
            assert state["status"] == "completed" and state["text"] == text
        with pytest.raises(Fault):
            callbacks[0]("late")


async def test_cancelled_check_cannot_reuse_live_device(monkeypatch, tmp_path):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, _, _, _, _, _, _ = scenario
        entered, closing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        callbacks = []

        async def inspect(ctx, secret):
            ctx.authorize()
            callbacks.append(ctx.authorize)
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                closing.set()
                await release.wait()

        monkeypatch.setattr(driver, "inspect", inspect)
        check = asyncio.create_task(actor.send("POST", "/connection/opencode/check"))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            callbacks[0]()
            check.cancel()
            await asyncio.wait_for(closing.wait(), 5)
            with pytest.raises(Fault, match="PERMISSION_DENIED"):
                callbacks[0]()
        finally:
            release.set()
            if not check.cancelling() and not check.done():
                check.cancel()
            await asyncio.gather(check, return_exceptions=True)
        assert not gateway.connections.active
        with pytest.raises(Fault, match="PERMISSION_DENIED"):
            callbacks[0]()
        assert (await actor.get("/connection/opencode"))["connections"]


@pytest.mark.parametrize("capacity", [1, 2])
async def test_inspection_wins_before_admission_and_retry_uses_renewal(
    tmp_path, monkeypatch, capacity
):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, grant, _, item, branch, model, _ = scenario
        entered, resume = asyncio.Event(), asyncio.Event()
        pool = gateway.tasks.pool("opencode")
        monkeypatch.setattr(pool, "capacity", capacity)
        renewed = dict(grant, access=token(), refresh=token())

        async def inspect(ctx, secret):
            ctx.authorize()
            assert secret == grant
            pool.reserve(ctx.owner)
            try:
                async with pool.slot(ctx.owner):
                    entered.set()
                    await resume.wait()
                    return Result(item.identity, renewed, item.models)
            finally:
                pool.release(ctx.owner)

        async def rotate(ctx, secret):
            ctx.authorize()
            assert secret == renewed

        async def generate(ctx, secret, turn):
            assert secret == renewed
            turn.delta("ok")

        monkeypatch.setattr(driver, "inspect", inspect)
        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", generate)
        check = asyncio.create_task(actor.send("POST", "/connection/opencode/check"))
        key = uid()
        try:
            await asyncio.wait_for(entered.wait(), 4)
            denied = await submit(actor, branch, model, key=key, status=409)
            assert denied["code"] == "CONNECTION_BUSY"
            assert not gateway.tasks.active and pool.claims.total() == 1
        finally:
            resume.set()
            response = await asyncio.wait_for(check, 4)
        assert response.status_code == 200
        assert response.json()["connections"][0]["revision"] == item.revision + 1
        accepted = await submit(actor, branch, model, key=key)
        await actor.wait_jobs()
        run = await actor.get("/runs/" + accepted["run_id"])
        assert run["status"] == "completed" and run["text"] == "ok"


@pytest.mark.parametrize("capacity,reject", [(1, False), (2, True)])
async def test_boot_refresh_admits_once_before_waiting_for_oauth(
    tmp_path, monkeypatch, capacity, reject
):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, old, provider, item, branch, model, _ = scenario
        h, cid = "opencode", item.connection_id
        pool = gateway.tasks.pool(h)
        monkeypatch.setattr(pool, "capacity", capacity)
        entered, resume = asyncio.Event(), asyncio.Event()
        renewed = dict(old, access=token(), refresh=token())
        sent = []

        async def inspect(ctx, secret):
            ctx.authorize()
            assert secret == old
            pool.reserve(ctx.owner)
            try:
                async with pool.slot(ctx.owner):
                    entered.set()
                    await resume.wait()
                    if reject:
                        raise Fault("LOGIN_REQUIRED", 403)
                    return Result(item.identity, renewed, item.models)
            finally:
                pool.release(ctx.owner)

        async def rotate(ctx, secret):
            ctx.authorize()
            assert secret == renewed

        async def generate(ctx, secret, turn):
            ctx.authorize()
            assert secret == renewed
            sent.append(ctx.connection.revision)
            turn.delta("ok")

        monkeypatch.setattr(driver, "inspect", inspect)
        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", generate)
        directory = provider.directory
        fp = driver.programs[h].fingerprint
        size = directory.prepare(h, cid, item.models)
        directory.publish(h, item, fp, None, item.models, size)
        directory.state(h, cid, "refreshing")
        refresh = gateway.connections.refresh
        refresh.offer(actor.id, h)
        try:
            await asyncio.wait_for(entered.wait(), 4)
            accepted = await asyncio.wait_for(submit(actor, branch, model), 4)
            assert pool.active.total() == 1 and not sent
        finally:
            resume.set()
            await refresh.join(actor.id, h, cid)
        await actor.wait_jobs()
        run = await actor.get("/runs/" + accepted["run_id"])
        if reject:
            assert not sent and run["status"] in ("cancelled", "failed")
        else:
            assert sent == [item.revision + 1] and run["status"] == "completed"


async def test_background_meter_does_not_prevent_admission(monkeypatch, tmp_path):
    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, grant, _, _, branch, model, _ = scenario
        entered, stopped = asyncio.Event(), asyncio.Event()

        async def report(ctx, secret, publish):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async def rotate(ctx, secret):
            ctx.authorize()
            assert secret == grant

        async def generate(ctx, secret, turn):
            turn.delta("ok")

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", generate)
        monkeypatch.setattr(gateway.driver, "report", report)
        request = asyncio.create_task(
            actor.send("POST", "/usage/quota", {"harness_id": "opencode", "model": model})
        )
        await asyncio.wait_for(entered.wait(), 4)
        run = await submit(actor, branch, model)
        await actor.wait_jobs()
        await asyncio.wait_for(stopped.wait(), 4)
        await request
        assert (await actor.get("/runs/" + run["run_id"]))["status"] == "completed"


async def test_revoked_endpoint_does_not_block_independent_recheck(tmp_path):
    h = "opencode"
    async with site(tmp_path, h) as (driver, admin, actor):
        cid = uid()
        auth = actor.app.state.gateway.auth
        with auth.store.transaction() as db:
            db.execute(
                "INSERT INTO allowed_endpoints VALUES(?,?,?,1,1)",
                (cid, h, "https://model.example.invalid/v1"),
            )
        custom = await actor.request(
            "POST",
            add(h),
            {"kind": "custom", "model_id": "test", "endpoint_id": cid},
            headers=condition(vault(actor).list(h).revision),
        )
        await actor.request(
            "POST", add(h), key_body(h, token()), headers=condition(custom["revision"])
        )
        policy = await admin.get("/admin/endpoints")
        await admin.request(
            "DELETE", "/admin/endpoints/" + cid, headers=condition(policy["revision"])
        )
        driver.observed.clear()
        result = await actor.request("POST", root(h) + "/check")
        paused, active = result["connections"]
        assert paused["pending_approval"] and paused["error"] == "ENDPOINT_UNAVAILABLE"
        assert active["error"] is None
        assert driver.observed == [(actor.id, h, None)]


async def test_empty_public_site_revocation_preserves_local_grants(tmp_path):
    async with site(tmp_path, "codex", "dsh") as (driver, admin, actor):
        service = actor.app.state.gateway.connections
        await actor.request(
            "POST", add("dsh"), key_body("dsh", token()), headers=condition(2)
        )
        summaries = service.summaries.copy()
        assert summaries and not service.auth.domains
        flow = await start(actor, "codex")
        await asyncio.wait_for(driver.started.wait(), 4)
        policy = await admin.get("/admin/network")
        await admin.request(
            "PATCH",
            "/admin/network",
            {"public_access_enabled": False},
            headers=condition(policy["revision"]),
        )
        assert flow in service.flows and service.summaries == summaries
        driver.resume.set()
        await settled(actor, "codex", flow, "complete")


async def test_owner_timeline_workspace_and_title(monkeypatch, tmp_path):
    from pathlib import Path

    from timeline import runtime

    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, _, _, _, first, model, _ = scenario
        await actor.patch_settings(
            {"title_config": {"harness_id": "opencode", "model": model, "effort": None}}
        )
        other = await actor.request(
            "POST",
            "/trees",
            {
                "title": "新建对话",
                "harness_id": "opencode",
                "project_id": actor.project,
            },
            status=201,
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str(
                    (await actor.get("/projects"))["catalog_revision"]
                ),
            },
        )
        branch = other["root_branch"]["id"]
        seen = []

        async def ready(ctx, secret):
            ctx.authorize()

        async def generate(ctx, secret, turn):
            ctx.authorize()
            e = runtime.current.get()
            await runtime.before_prompt()
            assert e and e.directory
            cwd = Path(e.directory["path"])
            seen.append(
                (e.branch, e.purpose, turn.owner_native, turn.approval_mode, cwd)
            )
            trace = runtime.trace_for(e)
            trace.observe_update(
                {
                    "sessionUpdate": "tool_call",
                    "toolCallId": "read",
                    "title": "阅读",
                    "kind": "read",
                    "status": "completed",
                }
            )
            (cwd / (e.purpose + ".txt")).write_text("sample")
            turn.delta("生成标题" if turn.private else "回答")

        monkeypatch.setattr(driver, "rotate", ready, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", generate)
        for b in [first, branch]:
            run = await submit(actor, b, model)
            await actor.wait_jobs()
            assert (await actor.get("/runs/" + run["run_id"]))["status"] == "completed"
        assert len(seen) == 3, seen
        assert all(auto and mode == "auto" for _, _, auto, mode, _ in seen)
        dirs = {b: cwd for b, _, _, _, cwd in seen}
        assert dirs[first] != dirs[branch]
        assert (dirs[branch] / "title.txt").read_text() == "sample"
        page = await actor.get(f"/branches/{branch}/sync")
        assert {t["head"]["purpose"] for t in page["timelines"]} == {"title", "answer"}
        workspace = page["auto_workspace"]
        result = await actor.request(
            "POST",
            "/development/files",
            {
                "action": "list",
                "project_id": actor.project,
                "development_id": workspace["id"],
            },
        )
        assert "answer.txt" in [r["name"] for r in result["entries"]]


async def test_codex_concurrent_subscriptions_and_quota(monkeypatch, tmp_path):
    from dataclasses import replace

    from personal_driver import fingerprint

    h = "codex"
    async with site(tmp_path, h, members=0) as (driver, actor):
        gateway = actor.app.state.gateway
        monkeypatch.setattr(gateway.driver, "supports", driver.supports)
        monkeypatch.setattr(gateway.programs, "get", driver.programs.get)
        login = driver.login
        driver.resume.set()
        grants = {}

        async def authorize(ctx, present, get_code):
            result = await login(ctx, present, get_code)
            grants[ctx.profile.alias] = result.secret
            result.models[0] = result.models[0].model_copy(
                update={
                    "program_fingerprint": ctx.program.fingerprint,
                    "verified": True,
                }
            )
            return replace(result, identity=fingerprint(ctx.profile.alias))

        monkeypatch.setattr(driver, "login", authorize)

        async def rotate(ctx, secret):
            ctx.authorize()
            assert secret == grants[ctx.connection.alias]

        monkeypatch.setattr(driver, "rotate", rotate, raising=False)
        for alias in ("first", "second"):
            page = await actor.get(root(h))
            flow = await actor.request(
                "POST",
                root(h) + "/login/start",
                {"alias": alias},
                headers=condition(page["revision"]),
            )
            page = await settled(actor, h, flow["login"]["login_id"], "complete")
        left, right = page["connections"]
        await actor.request(
            "POST", root(h) + "/logout", headers=condition(left["revision"]), status=409
        )
        caps = await actor.get("/capabilities")
        rows = next(c["models"] for c in caps["harnesses"] if c["harness_id"] == h)
        choices = {row["connection_label"]: row["id"] for row in rows}
        models = [choices[name] for name in grants]
        assert models[0] != models[1]
        branches = []
        for model in models:
            tree = await actor.request(
                "POST",
                "/trees",
                {"title": "parallel", "harness_id": h, "project_id": actor.project},
                status=201,
                headers={
                    "idempotency-key": uid(),
                    "x-catalog-revision": str(
                        (await actor.get("/projects"))["catalog_revision"]
                    ),
                },
            )
            branch = tree["root_branch"]["id"]
            await actor.request(
                "PATCH",
                f"/branches/{branch}/preferences",
                {
                    "harness_id": h,
                    "model": model,
                    "effort": None,
                    "preference_revision": 1,
                },
            )
            branches.append(branch)

        barrier = asyncio.Barrier(2)

        async def generate(ctx, secret, turn):
            ctx.authorize()
            assert secret == grants[ctx.connection.alias]
            await asyncio.wait_for(barrier.wait(), 3)
            turn.delta(ctx.connection.alias)

        async def report(ctx, secret, publish):
            ctx.authorize()
            assert secret == grants[ctx.connection.alias]
            used = 10 if ctx.connection.alias == "first" else 60
            publish(
                {
                    "pools": [
                        {
                            "poolId": "codex",
                            "state": "available",
                            "meters": [
                                {"window": "PT5H", "usedPercent": used},
                                {"window": "P7D", "usedPercent": used + 5},
                            ],
                        }
                    ]
                }
            )

        monkeypatch.setattr(gateway.driver, "generate", generate)
        monkeypatch.setattr(gateway.driver, "report", report)
        runs = []
        for branch, model in zip(branches, models, strict=True):
            runs.append(
                await actor.request(
                    "POST",
                    f"/branches/{branch}/questions",
                    {
                        "question": "hi",
                        "tip_version_id": None,
                        "harness_id": h,
                        "model": model,
                        "effort": None,
                    },
                    headers={"idempotency-key": uid()},
                    status=202,
                )
            )
        await actor.wait_jobs()
        for run, alias in zip(runs, grants, strict=True):
            state = await actor.get("/runs/" + run["run_id"])
            assert state["status"] == "completed" and state["text"] == alias, state
        quotas = await asyncio.gather(
            *(
                actor.request("POST", "/usage/quota", {"harness_id": h, "model": m})
                for m in models
            )
        )
        assert quotas[0]["pool_id"] != quotas[1]["pool_id"]
        assert [(q["five_hour_percent"], q["week_percent"]) for q in quotas] == [
            (90, 85),
            (40, 35),
        ]
        for branch, quota in zip(branches, quotas, strict=True):
            assert (await actor.get(f"/branches/{branch}/usage"))["quota"][
                "pool_id"
            ] == quota["pool_id"]
        remaining = await actor.request(
            "DELETE",
            root(h) + "/connections/" + right["id"],
            headers=condition(right["revision"]),
        )
        assert [c["id"] for c in remaining["connections"]] == [left["id"]]


async def test_side_chat_owner_admission_and_progress(monkeypatch, tmp_path):
    from timeline import runtime

    async with go_connection(monkeypatch, tmp_path) as scenario:
        _, actor, _, gateway, driver, _, _, _, branch, model, _ = scenario
        async def ready(ctx, secret):
            ctx.authorize()

        async def generate(ctx, secret, turn):
            ctx.authorize()
            execution = runtime.current.get()
            await runtime.before_prompt()
            if execution.ticket.side_chat:
                assert turn.owner_native and turn.approval_mode == "auto"
                assert "main answer" in turn.prompt
                turn.delta("side answer")
            else:
                turn.delta("main answer")

        monkeypatch.setattr(driver, "rotate", ready, raising=False)
        monkeypatch.setattr(gateway.driver, "generate", generate)
        await submit(actor, branch, model)
        await actor.wait_jobs()
        chat = await actor.request("POST", f"/branches/{branch}/side-chats", {}, status=201)
        base = "/side-chats/" + chat["id"]
        await actor.request("POST",base+"/turns", {
            "operation":uid(),"revision":0,
            "draft":{"model":model,"harness_id":"opencode","question":"side"}
        },status=202)
        for _ in range(80):
            turn = (await actor.get(base))["turns"][0]
            if turn["status"] != "running":
                break
            await asyncio.sleep(0.025)
        assert turn["answer"]=="side answer" and turn["status"]=="completed",turn
