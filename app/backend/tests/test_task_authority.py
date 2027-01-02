"""MU-03/04/05/08 with real ASGI users, personal libraries and controlled Fake jobs."""

import asyncio
import json
from contextlib import AsyncExitStack, contextmanager

import pytest
from account_client import application
from test_identity_races import devices, initialize, visitors

from db import Fault, Settings, current_principal, require, task_check, uid
from identity.common import Revocation
from identity.core import authenticated
from identity.security import RateLimit
from maintenance import preferences
from records import create
from workspaces.authorization import request_check
from workspaces.tasks import FairPool

MODEL = "gpt-6-luna"
QUESTION = {"harness_id":"fake","tip_version_id": None, "question": "Q", "model": MODEL, "effort": "low"}


async def until(test):
    async with asyncio.timeout(5):
        while not test():
            await asyncio.sleep(0.005)


class Actor:
    def __init__(self, site, client, password=None):
        self.client = client
        self.password = password
        self.auth = site.state.identity
        self.who = authenticated(
            self.auth.by_id(client.view["session"]["id"]),
            client.site,
        )

    async def open(self, handle):
        self.workspace = handle
        self.db = handle.db
        self.jobs = handle.app.state.jobs
        self.authority = self.jobs.authority
        self.provider = self.jobs.providers["fake"]
        self.provider.delay = 0.005
        self.events = []
        deliver = self.jobs.deliver

        def record(event):
            self.events.append(event)
            deliver(event)

        self.jobs.deliver = record
        await self.db.call(preferences, {"first_use_confirmed": True})

    @contextmanager
    def request(self):
        who = current_principal.set(self.who)
        check = request_check.set(
            lambda: require(self.auth.live(self.who), "SESSION_INVALID", 401)
        )
        try:
            yield
        finally:
            request_check.reset(check)
            current_principal.reset(who)

    async def ask(self, text="Q", title="T", key=None):
        def root(d):
            tid = create(d, d.value("select id from projects"), title, "fake")
            return d.value("SELECT id FROM branches WHERE tree_id=?", tid)

        with self.request():
            branch = await self.db.call(root)
            return await self.submit(
                "questions", branch, {**QUESTION, "question": text}, key or uid()
            )

    async def submit(self, op, branch, body, key):
        scope = {
            "type": "http",
            "method": "POST",
            "path": f"/api/v1/branches/{branch}/{op}",
            "headers": [],
        }
        if body.get("model") == MODEL:
            body = dict(body, model=self.provider.caps["default_model"])
        async with self.jobs.broker.capacity.request(scope, self.workspace):
            return await self.jobs.submit(op, branch, body, key)

    async def approval(self, mode):
        from harness_plugins.preferences import set_demo_mode

        row = self.auth.by_id(self.who.session_id)
        await self.db.call(
            set_demo_mode, self.who, mode, self.auth.clock(), row["absolute_expires_at"]
        )

    async def row(self, result):
        return await self.db.read(lambda d: d.get("runs", result["run_id"]))


@pytest.fixture
async def pair(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys" / "site.json"))
    cfg = Settings(
        provider="fake",
        data=tmp_path / "site",
        concurrency=1,
        flush_interval=60,
        queue_user_waiting=2,
        queue_total_waiting=3,
    )
    app = application(tmp_path, settings=cfg)
    async with (
        app.router.lifespan_context(app),
        devices(app, 1) as (owner,),
        AsyncExitStack() as stack,
    ):
        await initialize(owner)
        (guest,) = await stack.enter_async_context(visitors(app, owner, 1, fake=True))
        left, right = Actor(app, owner), Actor(app, guest)
        registry = app.state.workspaces.registry
        async with registry.lease(left.who) as one, registry.lease(right.who) as two:
            await left.open(one)
            await right.open(two)
            yield left, right


def pause(actor, monkeypatch):
    entered = asyncio.Event()
    release = asyncio.Event()
    generate = actor.provider.generate

    async def pending(*args, **kwargs):
        assert current_principal.get() is None and request_check.get() is None
        assert task_check.get() is not None
        entered.set()
        await release.wait()
        await generate(*args, **kwargs)

    monkeypatch.setattr(actor.provider, "generate", pending)
    return entered, release


async def test_fifo_round_robin_and_waiter_cancellation():
    pool = FairPool(1, 8, 64)
    seen = []

    async def queued(who, n):
        pool.reserve(who)
        try:
            async with pool.slot(who):
                seen.append(n)
                await asyncio.sleep(0)
        finally:
            pool.release(who)

    pool.reserve("A")
    async with pool.slot("A"):
        group = [
            asyncio.create_task(queued(name, index))
            for index, name in enumerate("AAABBC")
        ]
        await asyncio.sleep(0)
        group[1].cancel()
    pool.release("A")
    await asyncio.gather(*group, return_exceptions=True)
    assert seen == [3, 5, 0, 4, 2]
    assert not pool.active and not pool.pending and not pool.claims


async def test_job_snapshots_fairness_limits_and_receipt_replay(pair, monkeypatch):
    admin, user = pair
    entered, release = pause(user, monkeypatch)
    first = await user.ask("first", key="first")
    await until(entered.is_set)
    queued = await user.ask("second")
    third = await user.ask("third")
    with pytest.raises(RateLimit):
        await user.ask("saturated")
    with user.request():
        replay = await user.submit(
            "questions", first["branch_id"], {**QUESTION, "question": "first"}, "first"
        )
    assert replay == first
    next_user = await admin.ask("next")
    with pytest.raises(RateLimit):
        await admin.ask("full")
    assert await admin.db.read(lambda d: d.value("select count(*) from requests")) == 1
    data = json.loads(
        await user.db.read(
            lambda d: d.value("select execution_json from requests where key='first'")
        )
    )
    assert data["user_id"] == user.who.user_id
    assert data["task_epoch"] == user.who.task_epoch
    assert data["access_epoch"] == user.who.access_epoch
    assert data["entry"] == "public"
    assert data["library_id"] == await user.db.read(
        lambda d: d.value("select library_id from catalog_state")
    )
    assert data["targets"][0]["demo_versions"]
    assert "connection_id" not in data["targets"][0]
    own = json.loads(
        await admin.db.read(
            lambda d: d.value("SELECT execution_json FROM requests LIMIT 1")
        )
    )
    assert own["targets"][0]["program_revision"] > 0
    assert own["targets"][0]["personal_revision"] > 0
    assert user.who.session_id not in str(data)
    with user.request():
        assert (await user.jobs.cancel(third["run_id"], 0))["status"] == "cancelled"
    assert not admin.provider.calls
    order = []
    for actor, result in ((admin, next_user), (user, queued)):
        actor.jobs.jobs[result["run_id"]].add_done_callback(
            lambda _, owner=actor: order.append(owner)
        )
    release.set()
    await until(lambda: not admin.jobs.jobs and not user.jobs.jobs)
    await until(lambda: len(order) == 2)
    assert order == [admin, user]
    assert (await user.row(first))["status"] == "completed"
    assert (await admin.row(next_user))["status"] == "completed"
    assert all(x.get("run_id") != first["run_id"] for x in admin.events)
    assert all(x.get("run_id") != next_user["run_id"] for x in user.events)
    assert not user.authority.pool("fake").claims


async def test_flush_retains_checks_and_deltas_without_idle_writes(pair, monkeypatch):
    _, user = pair
    entered, release = pause(user, monkeypatch)
    job = await user.ask()
    await until(entered.is_set)
    jobs = user.jobs
    ticket = jobs.tickets[job["run_id"]]
    row = jobs.runs[ticket.run]
    calls = []
    checks = []
    original, check = user.db.call, ticket.check

    def checked():
        checks.append(True)
        return check()

    async def interleave(fn, *args):
        result = await original(fn, *args)
        if fn == jobs.flush_one:
            calls.append(result)
            if len(calls) == 1:
                jobs.delta(row, "next")
        return result

    try:
        with monkeypatch.context() as patch:
            patch.setattr(ticket, "check", checked)
            patch.setattr(user.db, "call", interleave)
            jobs.delta(row, "first")
            await jobs.flush_ticket(ticket)
            assert (await user.row(job))["partial_text"] == "first"
            await jobs.flush_ticket(ticket)
            assert (await user.row(job))["partial_text"] == "firstnext"
            assert calls == [row["seq"] - 1, row["seq"]]
            checks.clear()
            await jobs.flush_ticket(ticket)
            assert checks and len(calls) == 2
            jobs.replace_text(row, "replacement")
            await jobs.flush_ticket(ticket)
            assert (await user.row(job))["partial_text"] == "replacement"
            assert len(calls) == 3
    finally:
        release.set()
    await until(lambda: not jobs.jobs)


@pytest.mark.parametrize(
    "reason", ["logout", "logout-all", "gate", "policy", "personal"]
)
async def test_device_logout_keeps_accepted_jobs_forced_revocation_does_not(
    pair, monkeypatch, reason
):
    admin, user = pair
    if reason in ("personal", "logout-all"):
        admin, user = user, admin
    entered, release = pause(user, monkeypatch)
    first = await user.ask()
    await until(entered.is_set)
    second = await user.ask()
    control = await admin.ask()
    live = user.jobs.runs[first["run_id"]]
    user.jobs.delta(live, "saved")
    await user.db.call(user.jobs.flush_one, user.jobs.tickets[first["run_id"]])
    user.jobs.delta(live, "discard")
    if reason == "gate":
        await admin.client.demo(False)
        await admin.client.demo(True)
    elif reason == "policy":
        config = await admin.client.read("/admin/policy")
        response = await admin.client.send(
            "/admin/harnesses/fake",
            {"enabled": False},
            method="PATCH",
            version=config["revision"],
        )
        assert response.status_code == 200
    elif reason == "personal":
        vault = user.authority.vault(user.jobs)
        vault.set_enabled("fake", False, expected_revision=vault.list("fake").revision)
        user.authority.revoke(
            Revocation(
                "personal",
                user_id=user.who.user_id,
                harness_id="fake",
                cancel_work=True,
            )
        )
    else:
        assert (await user.client.send("/auth/" + reason)).status_code == 204
    release.set()
    await user.authority.drain()
    await until(lambda: not user.jobs.jobs and not admin.jobs.jobs)
    row = await user.row(first)
    if reason == "logout":
        assert (
            row["status"] == "completed"
            and (await user.row(second))["status"] == "completed"
        )
    else:
        assert row["status"] == "cancelled" and row["partial_text"] == "saved"
        assert not row["answer_version_id"]
        assert (await user.row(second))["status"] == "cancelled"
        assert not user.jobs.pools["fake"].live and not user.provider.sessions
        count = len(user.events)
        user.jobs.delta(live, "late")
        assert len(user.events) == count
        assert not user.provider.calls
    # A delegated demo depends on the owner's source. Revoking that source
    # cancels its dependents, while closing demo leaves the owner unaffected.
    assert (await admin.row(control))["status"] == (
        "cancelled" if reason in ("policy", "personal", "logout-all") else "completed"
    )


@pytest.mark.parametrize("reason", ["gate", "logout-all"])
async def test_revocation_preserves_every_delivered_fragment_but_no_late_write(
    pair, monkeypatch, reason
):
    from test_realtime import Pipe

    from workspaces.tasks import current_ticket

    admin, user = pair
    if reason == "logout-all":
        admin, user = user, admin
    entered, release = pause(user, monkeypatch)
    result = await user.ask()
    await until(entered.is_set)
    jobs = user.jobs
    ticket = jobs.tickets[result["run_id"]]
    run = jobs.runs[ticket.run]
    path = "/runs/" + ticket.run
    pipe = Pipe(user.who)
    hub = user.workspace.app.state.runtime.gateway.realtime
    user.auth.bind_entry(pipe.ws.scope)
    task = asyncio.create_task(hub.handle(pipe.ws, user.who, user.workspace, jobs))

    def emit(fn, text):
        ctx = current_ticket.set(ticket)
        try:
            fn(run, text)
        finally:
            current_ticket.reset(ctx)

    try:
        assert (await pipe.frame())["type"] == "websocket.accept"
        pipe.put(
            {
                "type": "auth",
                "library_id": user.workspace.library_id,
                "session_id": user.who.session_id,
                "csrf_token": user.client.view["csrf_token"],
            }
        )
        assert (await pipe.json())["type"] == "auth.ok"
        branch = run["branch_id"]
        assert await pipe.subscribe(branch) == [branch]
        previous = await user.client.read(path)
        emit(jobs.delta, "one")
        # The periodic writer is held at its normal test barrier. Neither
        # a snapshot nor a WS frame may get ahead of the private database.
        view = await user.client.read(path)
        assert (view["text"], view["seq"]) == (previous["text"], previous["seq"])
        first = (await user.client.read(f"/branches/{branch}/preview"))["first_turn"]
        assert first["answer"] is None and first["seq"] == view["seq"]
        assert pipe.out.empty()
        await jobs.flush_ticket(ticket)
        frame = await pipe.json()
        if reason == "logout-all":
            assert frame["type"] == "timeline.batch" and frame["execution_id"] == ticket.run
            assert [c["body"]["append"] for c in frame["changes"] if c["type"] == "text.delta"] == ["one"]
        else:
            assert frame["type"] == "run.delta" and frame["delta"] == "one"
        emit(jobs.replace_text, "corrected")
        assert (await user.client.read(path))["text"] == "one"
        assert pipe.out.empty()
        await jobs.flush_ticket(ticket)
        frame = await pipe.json()
        if reason == "logout-all":
            assert frame["type"] == "timeline.batch" and frame["execution_id"] == ticket.run
            assert [c["body"]["text"] for c in frame["changes"] if c["type"] == "text.replace"] == ["corrected"]
        else:
            assert frame["type"] == "run.replace" and frame["text"] == "corrected"
        emit(jobs.delta, "not yet committed")
        assert (await user.client.read(path))["text"] == "corrected"
        assert pipe.out.empty()
        if reason == "gate":
            await admin.client.demo(False)
            await pipe.close(4401)
            await admin.client.demo(True)
        else:
            assert (await user.client.send("/auth/logout-all")).status_code == 204
            await pipe.close(4401)
        emit(jobs.delta, "late")
        await jobs.flush_ticket(ticket)
        await user.authority.drain()
        assert await user.client.check() == "anonymous"
        if reason == "gate":
            await user.client.enter(admin.client)
        else:
            from test_identity_races import ADMIN

            assert (
                await user.client.login(ADMIN, user.client.password)
            ).status_code == 200
        final = await user.client.read(path)
        assert final["text"] == "corrected" and final["status"] == "cancelled"
        assert not (await user.row(result))["answer_version_id"]
        assert pipe.out.empty()
    finally:
        release.set()
        pipe.inbound.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 5)


async def test_approval_choice_is_frozen_before_queue_and_scoped_to_request(pair, monkeypatch):
    _, user = pair
    entered, release = pause(user, monkeypatch)
    user.provider.approval = True
    await user.ask("first")
    await until(entered.is_set)
    queued = await user.ask("queued")
    await user.approval("manual")
    release.set()
    await until(lambda: not user.jobs.jobs)
    assert (await user.row(queued))["status"] == "completed"
    assert not any(event["type"] == "approval.requested" for event in user.events)


async def test_persistent_permission_needs_explicit_consent_even_in_auto(pair, monkeypatch):
    _, user = pair
    await user.db.call(preferences, {"search_enabled": False})
    async def generate(sid, model, effort, prompt, delta, usage, approve, **kwargs):
        assert not await approve("search", False)
        assert await approve("attachment", False)
        assert await approve("attachment", True)
        delta("ok")
    monkeypatch.setattr(user.provider, "generate", generate)
    result = await user.ask()
    await until(lambda: bool(user.jobs.pending))
    info, _ = user.jobs.pending[result["run_id"]]
    assert info["persistent"] and info["capability"] == "attachment"
    with user.request():
        with pytest.raises(Fault, match="PERMISSION_DENIED"):
            user.jobs.reply(info["approval_id"], "allow_once")
        user.jobs.reply(info["approval_id"], "allow_always")
    await until(lambda: not user.jobs.jobs)
    assert (await user.row(result))["status"] == "completed"
    assert any(event.get("resolved_approval_id") == info["approval_id"] for event in user.events)


async def test_approval_scoped_to_current_user_and_stale_approval_rejected(pair):
    admin, user = pair
    await user.approval("manual")
    user.provider.approval = True
    user.jobs.listeners[asyncio.Queue()] = set()
    result = await user.ask()
    next(iter(user.jobs.listeners.values())).add(result["branch_id"])
    await until(lambda: bool(user.jobs.pending))
    approval = user.jobs.pending[result["run_id"]][0]["approval_id"]
    await user.approval("auto")
    assert user.jobs.pending[result["run_id"]][0]["approval_id"] == approval
    with admin.request():
        with pytest.raises(Fault, match="NOT_FOUND"):
            admin.jobs.reply(approval, "allow_once")
        with pytest.raises(Fault, match="SESSION_INVALID"):
            user.jobs.reply(approval, "allow_once")
    with user.request():
        user.jobs.reply(approval, "allow_once")
    await until(lambda: not user.jobs.jobs)
    with user.request(), pytest.raises(Fault, match="PERMISSION_DENIED"):
        user.jobs.reply(approval, "allow_once")
    assert (await user.row(result))["status"] == "completed"
    await user.jobs.stop()
    with user.request(), pytest.raises(Fault, match="NOT_FOUND"):
        user.jobs.reply(approval, "allow_once")


@pytest.mark.parametrize("action", ["revocation", "cancelled_open", "continue"])
async def test_child_preparation_rechecks_scope_before_commit_and_releases_draft(
    pair, monkeypatch, action
):
    from drafts import create_or_get_draft

    admin, user = pair
    root = await user.ask()
    await until(lambda: not user.jobs.jobs)
    anchor = {"kind": "answer", "message_version_id": root["answer_version_id"]}
    branch = root["branch_id"]
    draft, _ = await user.db.call(create_or_get_draft, branch, "child", anchor)
    draft_id = draft["draft_id"]
    tree = await user.db.read(
        lambda d: d.get("trees", d.get("branches", branch)["tree_id"])
    )
    entered, release = asyncio.Event(), asyncio.Event()
    prior = user.provider.open_for

    async def paused(*args, **kwargs):
        assert task_check.get() and current_principal.get() is None
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            # A late native open must not commit the branch after policy closes.
            pass
        if action == "cancelled_open":
            raise asyncio.CancelledError
        return await prior(*args, **kwargs)

    monkeypatch.setattr(user.provider, "open_for", paused)
    data = {
        "title": "new",
        "question": "child",
        "model": MODEL,
        "effort": "low",
        "anchor": anchor,
        "revision": tree["revision"],
        "draft_id": draft_id,
        "draft_revision": draft["draft_revision"],
        "attachment_ids": [],
        "focus_attachment_ids": [],
    }
    with user.request():
        admitted = await user.submit("children", branch, data, uid())
    rid = admitted["request_id"]
    await until(entered.is_set)
    assert (
        await user.db.read(lambda d: d.get("drafts", draft_id)["preparing_request_id"])
        == rid
    )
    if action == "revocation":
        await admin.client.demo(False)
        await admin.client.demo(True)
    release.set()
    await user.authority.drain()
    await until(lambda: not user.authority.busy(user.jobs))
    status = await user.db.read(lambda d: d.get("requests", rid))
    if action != "continue":
        assert (
            status["state"] == "failed" and status["error_code"] == "SUMMARY_CANCELLED"
        )
        assert (
            await user.db.read(
                lambda d: d.get("drafts", draft_id)["preparing_request_id"]
            )
            is None
        )
        assert (
            await user.db.read(
                lambda d: d.value(
                    "SELECT count(*) FROM branches WHERE parent_id=?", branch
                )
            )
            == 0
        )
        assert len(user.provider.calls) == 1
        if action == "revocation":
            assert not user.provider.sessions
    else:
        assert status["state"] == "ready"
        run = await user.db.read(lambda d: d.get("runs", status["result_id"]))
        assert run["status"] == "completed" and len(user.provider.calls) == 2
    assert not user.authority.pool("fake").claims


async def test_title_rechecks_revocation_even_if_provider_ignores_cancellation(
    pair, monkeypatch
):
    admin, user = pair
    config = {
        "harness_id": "fake",
        "model": user.provider.caps["default_model"],
        "effort": "low",
    }
    await user.db.call(preferences, {"title_config": config})
    entered, release = asyncio.Event(), asyncio.Event()

    async def title(*args, **kwargs):
        assert task_check.get() and current_principal.get() is None
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            pass
        return "stale label"

    monkeypatch.setattr(user.provider, "private_prompt", title)
    root = await user.ask(text="fallback", title="新建会话")
    await until(entered.is_set)
    snapshot = json.loads(
        await user.db.read(
            lambda d: d.value(
                "SELECT execution_json FROM requests WHERE result_id=?", root["run_id"]
            )
        )
    )
    assert [r["purpose"] for r in snapshot["targets"]] == ["answer", "title"]
    await admin.client.demo(False)
    release.set()
    await user.authority.drain()
    await until(lambda: not user.authority.busy(user.jobs))
    assert (
        await user.db.read(lambda d: d.get("branches", root["branch_id"])["title"])
        == "fallback"
    )
    assert (await user.row(root))["status"] == "completed"


async def test_pending_approval_cannot_restart_after_access_reopens(pair):
    admin, user = pair
    await user.approval("manual")
    user.provider.approval = True
    user.jobs.listeners[asyncio.Queue()] = set()
    result = await user.ask()
    next(iter(user.jobs.listeners.values())).add(result["branch_id"])
    await until(lambda: bool(user.jobs.pending))
    approval = user.jobs.pending[result["run_id"]][0]["approval_id"]
    await admin.client.demo(False)
    await user.authority.drain(user.jobs)
    await admin.client.demo(True)
    assert not user.jobs.pending
    assert (await user.row(result))["status"] == "cancelled"
    with user.request(), pytest.raises(Fault, match="SESSION_INVALID"):
        user.jobs.reply(approval, "allow_once")


async def test_documented_wait_limits_are_independent_per_harness():
    from contextlib import AsyncExitStack

    cfg = Settings(provider="fake")
    assert (cfg.concurrency, cfg.queue_user_waiting, cfg.queue_total_waiting) == (
        5,
        8,
        64,
    )
    pool = FairPool(5, 8, 64)
    another = FairPool(5, 8, 64)
    async with AsyncExitStack() as stack:
        for _ in range(5):
            pool.reserve("A")
            await stack.enter_async_context(pool.slot("A"))
        for user in "ABCDEFGH":
            for _ in range(8):
                pool.reserve(user)
            with pytest.raises(RateLimit):
                pool.reserve(user)
        with pytest.raises(RateLimit):
            pool.reserve("Z")
        another.reserve("A")
        async with another.slot("A"):
            assert another.active["A"] == 1 and pool.active["A"] == 5
        another.release("A")
    for owner, total in list(pool.claims.items()):
        for _ in range(total):
            pool.release(owner)
    assert not pool.claims and not pool.active


async def test_transient_cleanup_failure_retries_only_retirement(pair, monkeypatch):
    import commands

    admin, user = pair
    entered, release = pause(user, monkeypatch)
    first = await user.ask()
    await until(entered.is_set)
    work = user.db.call
    retries = []

    async def injected(fn, *args):
        if fn is commands.revoke_job:
            retries.append(args)
            if len(retries) == 1:
                raise OSError("injected")
        return await work(fn, *args)

    monkeypatch.setattr(user.db, "call", injected)
    await admin.client.demo(False)
    release.set()
    await user.authority.drain()
    assert len(retries) == 2 and retries[0] == retries[1]
    assert (await user.row(first))["status"] == "cancelled"
    assert not user.authority.busy(user.jobs)
    assert not user.provider.calls


async def test_late_quota_callback_cannot_repopulate_usage(pair, monkeypatch):
    admin, user = pair
    entered, release = pause(user, monkeypatch)
    first = await user.ask()
    await until(entered.is_set)
    ticket = user.jobs.tickets[first["run_id"]]
    old = user.jobs.pools["fake"].quota.copy()
    await admin.client.demo(False)
    release.set()
    await user.authority.drain()
    from workspaces.tasks import current_ticket

    ctx = current_ticket.set(ticket)
    try:
        user.provider.on_quota("fake", 95, 99)
    finally:
        current_ticket.reset(ctx)
    assert user.jobs.pools["fake"].quota == old


async def test_resource_failure_logs_only_reasons_for_this_run(pair, monkeypatch, caplog):
    from harness_plugins import activity as clock

    _, user = pair
    marker = "private question"

    async def fail(row):
        user.jobs.delta(row, "kept")
        async with clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT"):
            clock.reserve(clock.REPLAY_MEMORY + 1)

    monkeypatch.setattr(user.jobs, "prompt", fail)
    result = await user.ask(marker)
    await until(lambda: not user.authority.busy(user.jobs))
    row = await user.row(result)
    assert row["error_code"] == "EXECUTION_RESOURCE_LIMIT"
    assert row["partial_text"] == "kept"
    assert "limits_hit=replay_memory" in caplog.text and marker not in caplog.text


async def test_budget_tracks_utf8_peak_until_failure_without_publishing_excess(
    pair, monkeypatch
):
    from workspaces.capacity import SQL_MARGIN, usage

    admin, user = pair
    capacity = user.jobs.broker.capacity
    capacity.cfg.user_storage_bytes = usage(user.workspace.cfg.data).total + 4 * 1024**2
    entered, release = pause(user, monkeypatch)
    result = await user.ask()
    await until(entered.is_set)
    item = user.jobs.runs[result["run_id"]]
    owner = user.who.user_id
    user.jobs.delta(item, "🌳" * 6000)
    assert capacity.reserved[owner] == 2 * SQL_MARGIN
    user.jobs.replace_text(item, "kept")
    assert capacity.reserved[owner] == 2 * SQL_MARGIN
    marker = "do not publish"
    with pytest.raises(Fault, match="STORAGE_LIMIT"):
        user.jobs.delta(item, marker + "x" * 1024**2)
    release.set()
    await until(lambda: not user.authority.busy(user.jobs))
    row = await user.row(result)
    assert row["status"] == "failed" and row["error_code"] == "STORAGE_LIMIT"
    assert row["partial_text"] == "kept" and not row["answer_version_id"]
    assert marker not in str(user.events)
    assert owner not in capacity.reserved and not admin.events


async def test_disconnect_between_commit_and_dispatch_cannot_orphan_an_accepted_run(
    pair, monkeypatch
):
    _, user = pair
    published, resume = asyncio.Event(), asyncio.Event()
    original = user.db.transact

    async def slow(fn, *args, **kwargs):
        result = await original(fn, *args, **kwargs)
        if fn.__name__ == "admission":
            published.set()
            await resume.wait()
        return result

    monkeypatch.setattr(user.db, "transact", slow)
    request = asyncio.create_task(user.ask(key="uncertain"))
    await until(published.is_set)
    request.cancel()
    await asyncio.sleep(0)
    resume.set()
    with pytest.raises(asyncio.CancelledError):
        await request
    await until(lambda: not user.authority.busy(user.jobs))
    row = await user.db.read(
        lambda d: d.one(
            "select r.status from runs r join requests q on q.result_id=r.id where q.key='uncertain'"
        )
    )
    assert row["status"] == "completed" and len(user.provider.calls) == 1
    assert not user.jobs.broker.capacity.reserved


async def test_configuration_model_compares_for_admin_only(
    legacy_program_evidence, pair, monkeypatch
):
    from isolation import process

    monkeypatch.setattr(process, "machine", lambda: "wsl2")
    admin, member = pair
    endpoint = "/admin/harness-qualifications/compare"
    for actor in (admin, member):
        actor.client.client.headers.update(
            {"X-Harness-Contract": "2", "X-Library-Id": actor.workspace.library_id}
        )
    config = {
        "configuration_model": {"harness_id": "fake", "model": MODEL, "effort": "low"}
    }

    async def save(actor):
        state = await actor.client.read("/settings")
        return await actor.client.send(
            "/settings", config, method="PATCH", version=state["settings_revision"]
        )

    assert (await save(member)).status_code == 403
    saved = await save(admin)
    assert saved.status_code == 200, saved.text
    data = {
        "harness_id": "antigravity",
        "version": "Spring-release_2026",
        "settings_revision": saved.json()["settings_revision"],
    }
    assert (await member.client.send(endpoint, data)).status_code == 403
    admin.provider.approval = True
    for text, answer in (("true", True), (" false\n", False), ('"true"', None)):
        admin.provider.response = text
        result = await admin.client.send(endpoint, data)
        if answer is None:
            assert result.status_code == 503
        else:
            assert result.status_code == 200, result.text
            assert result.json() is answer
    _, model, effort, question = admin.provider.calls[-1]
    assert (model, effort) == (MODEL, "low")
    # Compare the actual accepted range. The repository advances independently
    # of this permission test, including when new patch versions are added.
    bounds = admin.workspace.app.state.runtime.gateway.programs.acceptance.summary(
        data["harness_id"]
    )
    payload = json.loads(question.splitlines()[-1])
    assert (payload["minimum"], payload["maximum"], payload["candidate"]) == (
        bounds["min_version"], bounds["max_version"], data["version"]
    )
    admin.provider.response = "true"
    data.update(harness_id="codex", component_id="adapter")
    assert (await admin.client.send(endpoint, data)).json() is True
    question = admin.provider.calls[-1][-1]
    assert (
        "Codex ACP" in question and "2.14.1" in question and "0.179.0" not in question
    )
    assert (
        await admin.client.send(endpoint, dict(data, component_id="node"))
    ).status_code == 422
    assert not member.provider.calls and not admin.provider.sessions
    assert not admin.authority.pool("fake").claims
