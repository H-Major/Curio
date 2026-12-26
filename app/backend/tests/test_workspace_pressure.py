"""MU-08. Real account and workspace routes, controlled Fake generation and slow ASGI I/O."""

import asyncio
from contextlib import ExitStack, asynccontextmanager

from account_client import API, LOCAL
from leased_client import accounts
from test_realtime import CHANGED, Pipe
from test_realtime import LOCAL as SITE
from test_task_authority import until

from db import Settings
from identity.core import authenticated
from listeners import Entry


@asynccontextmanager
async def socket(actor):
    session_id = actor.view["session"]["id"]
    subject = authenticated(actor.app.state.identity.by_id(session_id), SITE)
    pipe = Pipe(subject)
    request = actor.client.build_request("GET", API + "/ws", headers={"origin": LOCAL})
    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "scheme": "wss",
        "http_version": "1.1",
        "path": request.url.path,
        "root_path": "",
        "query_string": b"",
        "headers": [(key.lower(), value) for key, value in request.headers.raw],
        "client": ("127.0.0.1", 40000),
        "server": ("localhost", 8000),
        "subprotocols": [],
    }
    task = asyncio.create_task(
        Entry(actor.app, "local")(scope, pipe.inbound.get, pipe.send)
    )
    try:
        assert (await pipe.frame())["type"] == "websocket.accept"
        pipe.put(
            {
                "type": "auth",
                "session_id": session_id,
                "csrf_token": actor.view["csrf_token"],
                "library_id": actor.library,
            }
        )
        assert await pipe.json() == {
            "type": "auth.ok",
            "question_queue": 1,
            "library_id": actor.library,
        }
        yield pipe
    finally:
        pipe.pause.set()
        pipe.inbound.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(task, 5)


@asynccontextmanager
async def saturated_uploads(actor):
    _, branch = await actor.tree()
    draft = await actor.draft(branch)
    paths = [await actor.reserve(draft, 1024) for _ in range(3)]
    stalls = [asyncio.Event(), asyncio.Event()]
    gate = asyncio.Event()

    async def partial(index):
        assert index < len(stalls), "read an over-limit upload body"
        yield b"x" * 512
        stalls[index].set()
        await gate.wait()
        yield b"x" * 512

    async def upload(index):
        return await actor.send(
            "PUT",
            paths[index] + "/content",
            content=partial(index),
            headers={"content-type": "application/octet-stream"},
        )

    streams = [asyncio.create_task(upload(index)) for index in range(2)]
    try:
        await until(lambda: all(s.is_set() for s in stalls))
        assert actor.workspace.store.active_upload_count() == 2
        over = await upload(2)
        assert over.status_code == 429 and int(over.headers["Retry-After"]) > 0
        yield streams
    finally:
        gate.set()
        await asyncio.gather(*streams, return_exceptions=True)


async def test_queue_upload_backpressure_cancel_and_disable_together(
    tmp_path, monkeypatch
):
    settings = Settings(data=tmp_path / "state", provider="fake", concurrency=3)
    async with accounts(tmp_path, settings=settings) as (admin, a, b):
        gateway = a.app.state.gateway
        pool = gateway.tasks.pool("fake")
        assert pool.capacity == 3 and pool.per_user == 8
        submitted = [await a.tree() for _ in range(12)]
        _, theirs = await b.tree()
        _, after = await b.tree()
        jobs, store = a.jobs, a.workspace.store
        starts = []
        hold = asyncio.Event()

        def block(owner):
            async def generate(*args, **kwargs):
                starts.append(owner)
                await hold.wait()

            return generate

        with monkeypatch.context() as patch, ExitStack() as cleanup:
            # Even a failed assertion must release providers before app shutdown.
            cleanup.callback(hold.set)
            patch.setattr(jobs.providers["fake"], "generate", block(a.id))
            patch.setattr(b.jobs.providers["fake"], "generate", block(b.id))
            async with saturated_uploads(a) as uploads, socket(a) as slow:
                slow.blocked.clear()
                slow.pause.clear()
                jobs.deliver(CHANGED)
                await asyncio.wait_for(slow.blocked.wait(), 5)
                # Keep the sender stalled throughout normal admission and cancellation.
                accepted = []
                for i, (_, branch) in enumerate(submitted[:-1]):
                    accepted.append(await a.submit(branch, f"private item {i}"))
                    if i == 2:
                        await until(lambda: len(starts) == 3)
                assert pool.claims[a.id] == 11 and pool.active[a.id] == 3
                full = await a.submit(submitted[-1][1], "over", status=429)
                assert full["code"] == "RATE_LIMITED"
                other = await b.submit(theirs, "other account")
                await until(lambda: len(pool.pending) == 2)
                assert starts == [a.id] * 3
                await b.request(
                    "POST",
                    f"/runs/{accepted[0]['run_id']}/cancel",
                    {"displayed_seq": 0},
                    status=404,
                )
                await a.request(
                    "POST",
                    f"/runs/{accepted[0]['run_id']}/cancel",
                    {"displayed_seq": 0},
                )
                await until(lambda: len(starts) == 4)
                assert starts[-1] == b.id
                await b.request(
                    "POST", f"/runs/{other['run_id']}/cancel", {"displayed_seq": 0}
                )
                await b.wait_jobs()
                assert (await b.get("/runs/" + other["run_id"]))[
                    "status"
                ] == "cancelled"
                await until(lambda: len(starts) == 5)
                assert starts[-1] == a.id and pool.claims[a.id] == 10
                assert jobs.listeners and not any(x.done() for x in uploads)
                for _ in range(513):
                    jobs.deliver(CHANGED)
                await slow.close(1013)
                assert not jobs.listeners
                row = next(
                    r
                    for r in (await admin.get("/admin/users"))["items"]
                    if r["id"] == a.id
                )
                await admin.request(
                    "POST",
                    f"/admin/users/{a.id}/disable",
                    headers={"if-match": f'"{row["revision"]}"'},
                )
                for response in await asyncio.wait_for(asyncio.gather(*uploads), 5):
                    assert (
                        response.status_code == 401
                        and response.json()["code"] == "SESSION_INVALID"
                    )
                await until(lambda: not gateway.tasks.busy(jobs))
                assert not pool.claims and not pool.pending and not pool.active
                assert not gateway.transfers and not gateway.capacity.reserved
                assert not store.active_upload_count() and not list(
                    store.tmp_dir.iterdir()
                )
                assert not gateway.capacity.active["upload"]
                assert (await a.send("GET", "/projects")).status_code == 401
        assert starts == [a.id, a.id, a.id, b.id, a.id]
        completed = await b.submit(after, "still available")
        await b.wait_jobs()
        assert (await b.get("/runs/" + completed["run_id"]))["status"] == "completed"
        assert (await admin.get("/projects"))["library_id"] == admin.library
