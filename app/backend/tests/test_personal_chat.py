"""AC-50 unbound administrator and trusted-demo roles, no running site or real account."""

import os
import sys
from dataclasses import replace
from types import SimpleNamespace

import pytest

import answer_files
from acp_proxy.history import Attempt, Transcript
from attachments import BlobStore, ToolEnv
from context import format_materials_block
from db import Fault, Settings, uid
from development import host, personal
from harness_plugins import agent, experience
from harness_plugins.opencode.checkpoint import Checkpoint
from harness_plugins.registry import BUILTINS
from isolation.decisions import POLICY_VERSION
from isolation.turn import Turn
from personal_connections.driver import Operation
from personal_credentials.models import Model, NativeConnection
from reader_broker import AuthorizedBlob, ReaderBroker
from workspaces.provider import use_personal_tools
from workspaces.tasks import Target


@pytest.mark.parametrize("reader", ["empty", "exposed_token", "had_files", "revoked"])
async def test_opencode_checkpoint_reader_boundary(tmp_path, monkeypatch, reader):
    cfg = Settings(data=tmp_path / "data")
    broker = ReaderBroker(BlobStore(cfg), ToolEnv.detect(cfg))
    token = broker.register_run("run", "branch", 1, [])
    if reader == "had_files":
        undo = broker.extend_run(
            "run", token, [AuthorizedBlob("attachment", "blob", "digest", "txt", "available")]
        )
        undo()
    if reader == "revoked":
        broker.revoke_run("run")
    launch = SimpleNamespace(root=tmp_path, env={}, approval_mode="auto", secret={})
    checkpoint = Checkpoint(launch)
    checkpoint.identity = "connection"
    checkpoint.root.mkdir()
    path = checkpoint.root / "opencode.db"
    path.write_bytes(token.encode() if reader == "exposed_token" else b"history")
    monkeypatch.setattr("isolation.opencode.history.paths", lambda: (str(path),))
    record = Transcript()
    record.chunk("user", "question")
    record.chunk("assistant", "answer")
    client = SimpleNamespace(
        finished=True, sid="session", peer=SimpleNamespace(capabilities={"loadSession": True}),
        proc=SimpleNamespace(returncode=0), directory={"path": str(tmp_path)},
        record=record, launch=launch, check=lambda: None,
    )
    turn = SimpleNamespace(native=Attempt(), token=token, broker=broker, images=[])
    await checkpoint.save(client, turn)
    if reader == "empty":
        assert turn.native.state.unseal(turn.native.completed) == {str(path): b"history"}
    else:
        assert turn.native.completed is None and turn.native.state is None


def scenario(h, program, *, endpoint=None, demo=False, catalog_mode=None):
    spec = BUILTINS.require(h)
    key = uid()
    name = {"codex": "gpt-5.5", "antigravity": "gemini-3.1-pro"}.get(h, "fixture")
    kind, provider, secret = {
        "opencode": ("custom", "ct-custom", {"type": "api", "key": key}),
        "codex": ("codex", "openai", {"OPENAI_API_KEY": key}),
        "dsh": ("custom", "curio", key),
        "antigravity": ("gemini_key", "google", key),
    }[h]
    user, cid = uid(), uid()
    extra = {}
    selected = None
    if catalog_mode:
        selected = agent.identity(program, [{"id": "mode", "currentValue": catalog_mode}])
    model = Model(id=name, verified=True, program_fingerprint=program.fingerprint, agent=selected)
    if endpoint is not None:
        extra.update(
            base_url=endpoint,
            endpoint_id=uid(),
            protocol="responses" if h == "codex" else "openai_chat",
        )
    item = NativeConnection(
        connection_id=cid,
        alias="Test",
        provider=provider,
        kind=kind,
        purpose="api_key",
        models=[model],
        credential_ref=uid(),
        origin="test",
        source_revision="test",
        **extra,
    )
    target = Target(
        "answer",
        h,
        spec.selection(user, cid, model),
        1,
        1,
        connection_id=cid,
        identity_version=item.identity_version,
        connection_revision=item.execution_revision,
        endpoint_id=item.endpoint_id,
        program_fingerprint=program.fingerprint,
        policy_version=POLICY_VERSION,
        execution=True,
        agent=model.agent,
        demo_versions=(1, 1) if demo else None,
    )
    ctx = Operation(user, h, program, item, item, False, lambda: None)
    ticket = SimpleNamespace(
        targets=[target],
        grant=SimpleNamespace(role="demo" if demo else "admin", user_id=user),
        check=ctx.authorize,
    )
    stream = []

    async def approve(*args):
        return True

    turn = Turn(
        model,
        None,
        False,
        "Synthetic question",
        stream.append,
        lambda *_: None,
        approve,
        native=Attempt(),
        target=target,
        approval_mode="auto",
        personal=not demo,
    )
    jobs = SimpleNamespace(store=SimpleNamespace())
    return ctx, secret, turn, answer_files.Workspace(jobs, ticket), stream


@pytest.mark.parametrize(
    "path,key",
    [
        ("/v1/chat/completions", "messages"),
        ("/v1/messages", "system"),
        ("/backend-api/codex/responses", "instructions"),
        ("/v1beta/interactions", "system_instruction"),
        ("gemini", "systemInstruction"),
    ],
)
def test_experience_channel_preserves_history_and_upstream_rules(path, key):
    turn = scenario("opencode", SimpleNamespace(fingerprint="same"), demo=True)[2]
    user = {"role": "user", "content": turn.prompt}
    prior = {"role": "system", "content": "existing"}
    body = {"messages": [prior, user]}
    if key != "messages":
        body[key] = {
            "system": [{"type": "text", "text": "existing"}],
            "systemInstruction": {"parts": [{"text": "existing"}]},
        }.get(key, "existing")

    def update(value):
        if path == "gemini":
            experience.gemini(value, body)
        else:
            experience.apply(value, body, path)

    update(replace(turn, target=replace(turn.target, demo_versions=None)))
    assert experience.INSTRUCTIONS not in str(body)
    update(turn)
    update(replace(turn, private=True))
    assert str(body[key]).count(experience.INSTRUCTIONS) == 1
    assert "existing" in str(body[key])
    assert body["messages"][-1] == {"role": "user", "content": "Synthetic question"}


async def test_demo_cannot_enter_personal_program():
    ctx, secret, turn, workspace, _ = scenario(
        "codex", SimpleNamespace(fingerprint="same"), demo=True
    )
    async with workspace:
        workspace.make()
        with pytest.raises(Fault) as err:
            await personal.generate(ctx, secret, replace(turn, personal=True))
        assert err.value.code == "PERMISSION_DENIED"


@pytest.mark.skipif(
    sys.platform not in ("linux", "win32", "darwin"), reason="Native ACP fixture"
)
@pytest.mark.parametrize("mode,allowed", [("auto", True), ("manual", False)])
async def test_ordinary_chat_approval_and_files(monkeypatch, tmp_path, mode, allowed):
    clean = {
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "XDG_CONFIG_HOME": str(tmp_path / ".config"),
        "PATH": os.environ["PATH"],
    }
    if sys.platform == "win32":
        from harness_plugins.opencode import development
        from isolation import platforms
        from isolation.platforms.windows import PLATFORM

        clean["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        monkeypatch.setattr(platforms, "current", lambda: PLATFORM)
        configure = development.prepare

        def prepare(launch):
            configure(launch)
            launch.command = [sys.executable, "-I", "-X", "utf8", str(reader)]

        monkeypatch.setattr(development, "prepare", prepare)
    for name, value in clean.items():
        monkeypatch.setenv(name, value)
    config = tmp_path / ".config" / "opencode" / "opencode.jsonc"
    config.parent.mkdir(parents=True)
    config.write_text('{"default_agent":"plan",}')
    monkeypatch.setattr(host, "environment", clean.copy)
    reader = tmp_path / "agent"
    reader.write_text(
        """#!/usr/bin/env python3
import sys, json
from pathlib import Path
def send(**packet):
    print(json.dumps({"jsonrpc":"2.0",**packet}),flush=True)
for line in sys.stdin:
    q=json.loads(line)
    method=q.get("method")
    if method=="initialize":
        send(id=q["id"],result={"protocolVersion":1,"agentCapabilities":{}})
    elif method=="session/new":
        assert Path(q["params"]["cwd"]).resolve()==Path.cwd()
        assert (Path.cwd()/"outputs").is_dir()
        assert [s["name"] for s in q["params"]["mcpServers"]]==["curio-sessions"]
        assert next((Path.cwd().parent/"inputs").glob("*/image.png")).read_bytes()==b"fixture"
        send(id=q["id"],result={"sessionId":"session","configOptions":[{"id":"model","currentValue":"ct-custom/fixture"},{"id":"mode","currentValue":"plan"}]})
    elif method=="session/prompt":
        prompt=q["params"]["prompt"][0]["text"]
        video=next((Path.cwd().parent/"inputs").glob("*/clip.mp4"))
        assert video.read_bytes()==b"fixture"
        assert video.parent.name in prompt and video.name in prompt
        assert "read_attachment" not in prompt
        prompt_id=q["id"]
        send(id="p",method="session/request_permission",params={"sessionId":"session","toolCall":{"name":"write"},"options":[{"optionId":"ok","kind":"allow_once","name":"Once"}]})
    elif q.get("id")=="p":
        if q["result"]["outcome"]["outcome"]=="selected":
            (Path.cwd()/"outputs"/"file.txt").write_text("done")
        send(method="session/update",params={"sessionId":"session","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"ready"}}})
        send(id=prompt_id,result={"stopReason":"end_turn"})
    elif "id" in q:
        send(id=q["id"],result={})
""",
        encoding="utf-8",
    )
    if sys.platform != "win32":
        reader.chmod(0o700)
    ctx, secret, turn, workspace, stream = scenario(
        "opencode",
        SimpleNamespace(fingerprint="same", executable=reader),
        endpoint="http://127.0.0.1:1/v1",
        catalog_mode="build",
    )
    monkeypatch.setenv("CURIO_DEVELOPMENT_USER", "unavailable-delegated-user")

    async def approval(kind, persistent):
        assert kind == "execute_code" and not persistent
        return mode == "auto"

    turn.approval_mode = mode
    turn.approve = approval
    async with workspace:
        workspace.make()

        async def copy(entry, dest):
            dest.write_bytes(b"fixture")

        monkeypatch.setattr(workspace, "copy", copy)
        video_id = uid()
        await workspace.add_inputs({
            uid(): {"name": "image.png", "blob_state": "available"},
            video_id: {"name": "clip.mp4", "blob_state": "available"},
        })
        turn.prompt += "\n" + format_materials_block(
            [{"attachment_id": video_id, "name": "clip.mp4", "extension": "mp4",
              "availability": "available", "origin": "new"}],
            [],
            reader_ready=True,
        )
        await personal.generate(ctx, secret, turn)
        assert stream == ["ready"]
        assert (workspace.out / "file.txt").is_file() is allowed


@pytest.mark.parametrize("h", BUILTINS.ids)
@pytest.mark.parametrize(
    "purpose,private",
    [("answer", False), ("answer", True), ("summary", True), ("title", True)],
)
def test_frozen_owner_grants_apply_to_all_generation(h, purpose, private):
    _, _, turn, workspace, _ = scenario("codex", SimpleNamespace(fingerprint="same"))
    ticket = workspace.ticket
    ticket.ephemeral = False
    ticket.run = uid() if purpose == "answer" else None
    spec = BUILTINS.require(h)
    for binding in (None, "project"):
        target = replace(
            turn.target, purpose=purpose, harness_id=h, development=binding
        )
        ticket.targets = (target,)
        entry = SimpleNamespace(target=target, private=private)
        assert use_personal_tools(ticket, entry, spec)
        for override in ({"execution": False}, {"demo_versions": (1, 1)}):
            entry.target = replace(target, **override)
            ticket.targets = (entry.target,)
            assert not use_personal_tools(ticket, entry, spec)
        entry.target = target
        ticket.targets = (target,)
        ticket.ephemeral = True
        assert not use_personal_tools(ticket, entry, spec)
        ticket.ephemeral = False
        ticket.grant.role = "demo"
        assert not use_personal_tools(ticket, entry, spec)
        ticket.grant.role = "admin"


def test_quoted_experience_text_does_not_supply_a_system_instruction():
    turn = scenario("codex", SimpleNamespace(fingerprint="same"), demo=True)[2]
    quoted = {"role": "user", "content": experience.INSTRUCTIONS}
    body = {"input": [quoted]}
    experience.apply(turn, body, "/v1/responses")
    assert body["instructions"] == experience.INSTRUCTIONS
    body = {"messages": [quoted]}
    experience.apply(turn, body, "/v1/chat/completions")
    assert body["messages"] == [
        {"role": "system", "content": experience.INSTRUCTIONS},
        quoted,
    ]
    with pytest.raises(Fault) as error:
        experience.apply(turn, {}, "/v1/unknown")
    assert error.value.code == "HARNESS_PROTOCOL"


def test_macos_development_gate_and_posix_backend(monkeypatch):
    from development import linux
    from isolation.platforms.linux import host as posix

    monkeypatch.setattr(host.sys, "platform", "darwin")
    monkeypatch.setattr(posix.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(host, "MACOS_RELEASED", False)
    with pytest.raises(Fault) as error:
        host.backend()
    assert error.value.code == "DEVELOPMENT_PLATFORM"
    monkeypatch.setattr(host, "MACOS_RELEASED", True)
    assert host.backend() is linux
    monkeypatch.setattr(posix.platform, "machine", lambda: "x86_64")
    with pytest.raises(Fault, match="DEVELOPMENT_PLATFORM"):
        host.backend()


async def test_selected_agent_change_stops_before_delivery():
    program = SimpleNamespace(fingerprint="same")
    _, _, turn, _, _ = scenario("opencode", program)
    client = object.__new__(personal.PersonalConversation)
    client.agent = "stale"
    client.launch = SimpleNamespace(program=program, chat_mode=None)
    with pytest.raises(Fault) as error:
        await client.select(
            {"configOptions": [{"id": "agent", "currentValue": "new"}]},
            turn.effort,
        )
    assert error.value.code == "AGENT_CHANGED"
    assert not turn.native.delivered
