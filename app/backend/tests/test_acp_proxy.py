"""AC-27 and AC-41: exact native boundary, grant checks and one delivery."""

import json
import os
import sys
from types import SimpleNamespace

import pytest
from leased_client import accounts
from test_development import create

from acp_proxy.client import Client, Unsupported
from acp_proxy.history import Attempt, History, Transcript
from acp_proxy.native import InternalFork, Native
from db import Fault, uid
from isolation.opencode.transcript import after_history


def reference():
    capture = Transcript()
    capture.chunk("user", "first")
    capture.chunk("assistant", "one")
    work = Attempt(auth=(("file", "blob", "available"),))
    capture.save("parent", "native", work)
    assert work.completed
    return work.completed


def test_positions_restart_owner_version_and_deletion(tmp_path):
    store = SimpleNamespace(root=tmp_path, secret=os.urandom(32))
    owner, library, branch, version = uid(), uid(), uid(), uid()
    cache = History(store, owner, library)
    ref = reference()
    cache.put("scope", branch, version, ref)
    assert b"parent" not in (cache.folder(branch) / version).read_bytes()
    reopened = History(store, owner, library)
    assert reopened.get("scope", branch, version) == ref
    assert not reopened.get("changed", branch, version)
    assert not reopened.get("scope", branch, uid())
    assert not History(store, owner, uid()).get("scope", branch, version)
    assert not History(store, uid(), library).get("scope", branch, version)
    assert not ref.allows({("file", "other", "available")})
    assert ref.allows({("file", "blob", "available")})
    cache.forget(branch)
    assert not reopened.get("scope", branch, version)


def test_opencode_checkpoint_rebinds_only_the_new_private_layout(monkeypatch, tmp_path):
    from dataclasses import replace

    from cryptography.exceptions import InvalidTag

    from isolation.opencode import history
    from isolation.platforms.contract import Image

    def select(name):
        paths = SimpleNamespace(
            data=tmp_path / name, work=str(tmp_path / name / "work")
        )
        monkeypatch.setattr(history, "target", lambda: SimpleNamespace(paths=paths))
        return history.paths()

    ref = reference()
    database, wal = select("original")
    state = history.Storage.seal({database: b"db", wal: b"wal"}, ref)
    assert state
    database, wal = select("fresh")
    for other in (replace(ref, session="other"), replace(ref, digest="different")):
        with pytest.raises(InvalidTag):
            state.mount(Image([]), other)
    with pytest.raises(InvalidTag):
        replace(state, cwd="wrong").mount(Image([]), ref)
    image = Image([])
    with pytest.raises(InvalidTag):
        replace(state, pages=(state.pages[0], b"damaged")).mount(image, ref)
    assert not image.files
    state.mount(image, ref)
    assert image.files == {database: b"db", wal: b"wal"}


def test_egress_proves_fork_history_before_prompt():
    rows = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "one", "reasoning_content": ""},
        {"role": "user", "content": "The working directory has been changed to /old."},
        {
            "role": "user",
            "content": "The working directory has been changed to /test.\n"
            "<system-update>\nprivate location\n</system-update>",
        },
        {"role": "user", "content": "<fork-notice>\nlocal-only"},
        {"role": "user", "content": "new"},
    ]
    assert after_history(rows, 0, "/chat/completions", reference()) == 2
    assert len(rows) == 3 and rows[2]["content"] == "new"
    assert "reasoning_content" not in rows[1]
    literal = "The working directory has been changed to /mine."
    rows[2]["content"] = literal
    assert after_history(rows, 0, "/chat/completions", reference()) == 2
    assert rows[2]["content"] == literal
    rows[1]["reasoning_content"] = "not a public answer"
    with pytest.raises(Fault):
        after_history(rows, 0, "/chat/completions", reference())
    del rows[1]["reasoning_content"]
    rows[1]["content"] = "another branch"
    with pytest.raises(Fault):
        after_history(rows, 0, "/chat/completions", reference())


async def test_negotiation_and_internal_version_pin():
    async def no_send(packet):
        pytest.fail("unnegotiated extension called")

    client = Client(no_send, lambda: None)
    with pytest.raises(Unsupported):
        await client.call("_cn.curio/forkAtAnswer")
    impl = InternalFork(no_send, frozenset({("1", "binary", "acp")}))
    program = SimpleNamespace(version="1", fingerprint="binary", adapter_digest="acp")
    assert impl.applies_to(program)
    program.version = "2"
    assert not impl.applies_to(program)


@pytest.mark.parametrize(
    "mode",
    [
        "cursor",
        "before-next",
        "supplement",
        "tail-only",
        "ignored",
        "changed",
        "lost",
        "rejected",
    ],
)
async def test_exact_fork_or_rebuild(mode):
    calls = []

    class Peer:
        replaying: tuple[str, Transcript] | None = None

        async def exchange(self, packet):
            method, params = packet["method"], packet["params"]
            reply = {}
            if method == "initialize":
                assert params["clientCapabilities"]["session"]["cursors"] == {}
                reply = {
                    "protocolVersion": 1,
                    "agentCapabilities": {
                        "loadSession": True,
                        "sessionCapabilities": {"fork": {}},
                    },
                }
            elif method == "session/load":
                assert self.replaying
                sid, transcript = self.replaying
                transcript.chunk("user", "first")
                transcript.chunk(
                    "assistant", "changed" if mode == "changed" else "one", "a1"
                )
                if mode in ("cursor", "ignored", "lost", "rejected"):
                    transcript.observe(
                        {
                            "sessionUpdate": "cursor_update",
                            "cursorId": "exact",
                            "anchor": {"position": "after", "messageId": "a1"},
                            "capabilities": {"fork": {}},
                        }
                    )
                if sid == "parent" or mode == "ignored":
                    transcript.chunk("user", "later", "q2")
                    if mode == "before-next":
                        transcript.observe(
                            {
                                "sessionUpdate": "cursor_update",
                                "cursorId": "exact",
                                "anchor": {
                                    "position": "before",
                                    "type": "user_message",
                                    "messageId": "q2",
                                },
                                "capabilities": {"fork": {}},
                            }
                        )
            elif method == "session/fork":
                calls.append(params["cursorId"])
                if mode == "lost":
                    raise EOFError
                if mode == "rejected":
                    return {
                        "jsonrpc": "2.0",
                        "id": packet["id"],
                        "error": {"code": -32602},
                    }
                reply = {"sessionId": "child"}
            else:
                pytest.fail(method)
            return {"jsonrpc": "2.0", "id": packet["id"], "result": reply}

    async def before(session, message, proxy):
        assert session == "parent"
        calls.append(message)
        return "child"

    proxy = Native(
        Peer(),
        lambda: None,
        "/work",
        supplement=before if mode in ("supplement", "lost", "rejected") else None,
    )
    await proxy.client.initialize()
    if mode == "lost":
        with pytest.raises(EOFError):
            await proxy.fork(reference(), "op")
        assert proxy.created and calls == ["exact"]
        with pytest.raises(Fault):
            await proxy.fork(reference(), "op")
        assert calls == ["exact"]
    elif mode in ("tail-only", "ignored", "changed"):
        with pytest.raises(Unsupported):
            await proxy.fork(reference(), "op")
        assert calls == (["exact"] if mode == "ignored" else [])
    else:
        assert (await proxy.fork(reference(), "op")).session == "child"
        assert calls == {"supplement": ["q2"], "rejected": ["exact", "q2"]}.get(
            mode, ["exact"]
        )


# A fresh subprocess per turn, native storage external to Curio's SQLite DB.
AGENT = r"""#!/usr/bin/env python3
import json,sys,uuid
from pathlib import Path
def send(**x):
    print(json.dumps({"jsonrpc":"2.0",**x}),flush=True)
model="initial"
for line in sys.stdin:
    msg=json.loads(line)
    method=msg["method"]
    args=msg["params"]
    sid=args.get("sessionId")
    result={}
    if method=="initialize":
        result={"protocolVersion":1,"agentCapabilities":{"loadSession":True,"sessionCapabilities":{"fork":{}}}}
    elif method=="session/new":
        sid=uuid.uuid4().hex
        Path(sid).write_text("[]")
        result={"sessionId":sid}
    elif method=="session/load":
        with open("loads","a") as log:print(sid,file=log)
        if not Path(sid).exists():
            send(id=msg["id"],error={"code":-32602,"message":"gone"})
            continue
        for role,text in json.loads(Path(sid).read_text()):
            send(method="session/update",params={"sessionId":sid,"update":{"sessionUpdate":role+"_message_chunk","content":{"type":"text","text":text}}})
    elif method=="session/fork":
        new=uuid.uuid4().hex
        Path(new).write_text(Path(sid).read_text())
        result={"sessionId":new}
        with open("forks","a") as log:print(new,file=log)
    elif method=="session/set_config_option":
        model=args["value"]
    elif method=="session/prompt":
        text=args["prompt"][0]["text"]
        with open("models","a") as log:print(model,file=log)
        with open("prompts","a") as log:print(json.dumps([sid,text]),file=log)
        history=json.loads(Path(sid).read_text())
        history.extend([["user",text],["agent","answer"]])
        Path(sid).write_text(json.dumps(history))
        send(method="session/update",params={"sessionId":sid,"update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"answer"}}})
        result={"stopReason":"end_turn"}
    else:sys.exit(2)
    if method in ("session/new","session/load","session/set_config_option"):
        result["configOptions"]=[{"id":"model","currentValue":model}]
    send(id=msg["id"],result=result)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="deployment subprocess")
async def test_user_branch_reuses_only_proved_history(tmp_path, monkeypatch):
    for name in ("opencode", "agy"):
        stub = tmp_path / name
        stub.write_text(AGENT)
        stub.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("CURIO_DEVELOPMENT_USER", raising=False)
    root = tmp_path / "project"
    root.mkdir()
    async with accounts(tmp_path, members=0) as (admin,):
        project = (await create(admin, root))["project"]
        tree = await admin.request(
            "POST",
            "/trees",
            {"project_id": project["id"], "harness_id": "opencode", "title": "test"},
            status=201,
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str(
                    (await admin.get("/projects"))["catalog_revision"]
                ),
            },
        )
        b = tree["root_branch"]["id"]
        pref = "/branches/" + b
        target = {
            "harness_id": "opencode",
            "development_id": project["development"]["id"],
            "model": "@native",
        }

        async def ask(question, tip=None):
            result = await admin.request(
                "POST",
                pref + "/questions",
                dict(target, question=question, tip_version_id=tip),
                status=202,
                headers={"idempotency-key": uid()},
            )
            await admin.wait_jobs()
            assert (await admin.get("/runs/" + result["run_id"]))[
                "status"
            ] == "completed"
            return result["answer_version_id"]

        async def branch(answer, **selection):
            payload = dict(
                target,
                title="child",
                question="follow",
                revision=(await admin.get(pref))["revision"],
                anchor={"kind": "answer", "message_version_id": answer},
                **selection,
            )
            key = uid()
            r = await admin.request(
                "POST",
                pref + "/children",
                payload,
                status=202,
                headers={"idempotency-key": key},
            )
            await admin.wait_jobs()
            ready = await admin.get("/requests/" + r["request_id"])
            assert ready["status"] == "ready", ready
            assert (await admin.get("/runs/" + ready["run_id"]))[
                "status"
            ] == "completed"
            await admin.request(
                "POST",
                pref + "/children",
                payload,
                status=202,
                headers={"idempotency-key": key},
            )
            return ready["branch_id"]

        answer = await ask("original")
        child = await branch(answer, model="@native/alternative")
        prompts = [
            json.loads(row) for row in (root / "prompts").read_text().splitlines()
        ]
        parent, copy = prompts[0][0], prompts[1][0]
        assert len(prompts) == 2 and parent != copy and "original" not in prompts[1][1]
        assert "follow" in prompts[1][1] and (
            root / "forks"
        ).read_text().splitlines() == [copy]
        assert (root / "models").read_text().splitlines() == ["initial", "alternative"]
        # The same program behavior in another plugin must not authorize
        # looking up or loading the immediate parent's native session.
        loads = (root / "loads").read_text()
        await branch(answer, harness_id="antigravity")
        assert (root / "loads").read_text() == loads
        assert "original" in (root / "prompts").read_text().splitlines()[-1]
        # Add a foreign continuation. A tail-only peer cannot copy the older prefix.
        path = root / parent
        path.write_text(
            json.dumps([*json.loads(path.read_text()), ["user", "outside"]])
        )
        await branch(answer)
        prompts = [
            json.loads(row) for row in (root / "prompts").read_text().splitlines()
        ]
        assert (
            len(prompts) == 4
            and "original" in prompts[-1][1]
            and "outside" not in prompts[-1][1]
        )
        assert (root / "forks").read_text().splitlines() == [copy]
        assert child != b
        cache = admin.jobs.history
        assert cache.folder(child).exists()
        rev = (await admin.get("/branches/" + child))["revision"]
        await admin.request(
            "DELETE", "/branches/" + child, headers={"if-match": str(rev)}, status=204
        )
        assert not (cache.root / cache.owner / child).exists()
        assert (root / copy).exists() and path.exists()


@pytest.mark.parametrize("resume", [False, True])
async def test_managed_client_forwards_bound_results_and_turns(monkeypatch, resume):
    from acp_proxy import managed
    from isolation import process
    from isolation.turn import Turn
    from personal_connections.driver import Result
    from personal_credentials import Model

    model = Model(
        id="model", agent="native", function_tools=True, catalog_status="observed"
    )
    secret = {"key": "temporary"}

    async def inspect(ctx, key):
        return Result("account", key, [model])

    async def generate(ctx, key, turn):
        assert key is secret and turn.prompt == "question"
        turn.delta("a")
        assert await turn.approve()
        turn.usage(15, 100)
        turn.delta("b")

    ctx = SimpleNamespace(harness_id="sample", authorize=lambda: None)
    monkeypatch.setattr(
        managed,
        "adapter",
        lambda h: SimpleNamespace(inspect=inspect, generate=generate),
    )
    data = await managed.manage("sample", "inspect", ctx.authorize, ctx, secret)
    assert isinstance(data, Result)
    assert data.models == [model] and data.secret is secret
    events = []

    async def allow():
        events.append("approved")
        return True

    turn = Turn(
        model,
        None,
        False,
        "question",
        events.append,
        lambda start, end: events.append((start, end)),
        allow,
    )
    directory = "D:\\private\\project"
    monkeypatch.setattr(
        process,
        "target",
        lambda: SimpleNamespace(paths=SimpleNamespace(work=directory)),
    )
    original = managed.Proxy.exchange
    starts = []

    async def exchange(self, packet):
        if packet["method"] in ("session/new", "session/load"):
            starts.append((packet["method"], packet["params"]["cwd"]))
        return await original(self, packet)

    monkeypatch.setattr(managed.Proxy, "exchange", exchange)
    if resume:
        turn.native = SimpleNamespace(source=SimpleNamespace(session="prior"))
    await managed.generate(ctx, secret, turn)
    assert starts == [("session/load" if resume else "session/new", directory)]
    assert events == ["a", "approved", (15, 100), "b"]


def test_unshown_tools_preserve_authorized_history():
    def capture(value):
        transcript = Transcript()
        transcript.chunk("user", "q")
        transcript.observe(
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "t",
                "kind": "read",
                "rawInput": {"file": "report"},
            }
        )
        transcript.observe(
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "t",
                "status": "completed",
                "rawOutput": value,
            }
        )
        transcript.chunk("assistant", "summary")
        attempt = Attempt()
        transcript.save("s", "id", attempt)
        return attempt.completed

    source = capture({"a": 1})
    assert source and source == capture({"a": 1}) and source != capture({"a": 2})
