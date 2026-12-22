"""HS-01..07. Synthetic host policy, delivery and LAN tests. No external network."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from db import Fault, remote_request
from opencode.runtime import ISOLATION, Runtime
from sandbox import policy
from sandbox.models import Component
from sandbox.policy import LaunchFailure, Sandbox


@pytest.fixture
def host(monkeypatch):
    status = {"status": "ready"}

    def inspect(system, root):
        return Component.model_validate({"name": "Bubblewrap", **status})

    monkeypatch.setattr(policy, "host_platform", lambda: "linux")
    monkeypatch.setattr(policy, "inspect_host", inspect)
    return status


async def test_shared_preference_per_program_compatibility(tmp_path, host):
    service = Sandbox(tmp_path)
    a, b = service.register("a"), service.register("b")
    await service.check()
    b.incompatible = "PROGRAM_INCOMPATIBLE"
    assert a.plan.mode == "sandbox" and b.plan.mode == "direct"
    prev = a.plan
    await service.update({"download_source": "official"})
    assert a.plan == prev
    with a.active(prev):
        await service.update({"mode": "off"})
        assert a.plan.mode == b.plan.mode == "direct"
        assert a.snapshot().sandbox_tasks == 1 and b.snapshot().sandbox_tasks == 0
        await service.update({"mode": "auto"})
        assert a.plan != prev
    assert a.snapshot().sandbox_tasks == 0


@pytest.mark.parametrize(
    ("after", "remote", "expected", "failure"),
    [
        ("ready", False, ["sandbox", "sandbox"], None),
        ("missing", False, ["sandbox", "direct"], None),
        ("restricted", True, ["sandbox"], "PERMISSION_DENIED"),
        ("error", False, ["sandbox"], "SANDBOX_CHECK_FAILED"),
        ("ready", True, ["sandbox", "sandbox"], None),
    ],
)
async def test_only_preexec_failure_can_retry_once(
    tmp_path, host, monkeypatch, after, remote, expected, failure
):
    sandbox = Sandbox(tmp_path)
    program = tmp_path / "synthetic"
    program.touch()
    target = sandbox.register("test")
    await target.select(program)
    runtime = Runtime(program, tmp_path, target=target)
    attempts = []

    async def start(plan, *args, **kwargs):
        attempts.append(plan.mode)
        if len(attempts) == 1:
            host["status"] = after
            raise LaunchFailure()
        return "started"

    monkeypatch.setattr(runtime, "_launch", start)
    token = remote_request.set(remote)
    try:
        if failure:
            with pytest.raises(Fault) as error:
                await runtime.start("--version")
            assert error.value.code == failure
        else:
            assert await runtime.start("--version") == "started"
        assert attempts == expected
    finally:
        remote_request.reset(token)


@pytest.mark.parametrize(
    ("exception", "calls"),
    [
        (Fault(ISOLATION, 503), 1),
        (Fault("OPENCODE_AUTH", 503), 1),
        (asyncio.CancelledError(), 1),
        (TimeoutError(), 1),
        (LaunchFailure(), 2),
    ],
)
async def test_no_downgrade_after_ambiguous_failure(
    tmp_path, host, monkeypatch, exception, calls
):
    program = tmp_path / "binary"
    program.touch()
    runtime = Runtime(program, tmp_path / "account")
    start = AsyncMock(side_effect=exception)
    monkeypatch.setattr(runtime, "_launch", start)
    with pytest.raises(Fault if calls == 2 else type(exception)):
        await runtime.start("acp")
    assert start.await_count == calls and runtime.target.plan.mode == "sandbox"


async def test_auto_not_published_while_rechecking(tmp_path, host, monkeypatch):
    import threading

    service = Sandbox(tmp_path)
    target = service.register("managed")
    await service.ensure()
    await service.update({"mode": "off"})
    started, resume = threading.Event(), threading.Event()

    def suspended(*_):
        started.set()
        resume.wait(4)
        return Component(name="Bubblewrap", status="ready")

    monkeypatch.setattr(policy, "inspect_host", suspended)
    task = asyncio.create_task(service.update({"mode": "auto"}))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        assert not target.lan_allowed and target.plan.mode == "direct"
        token = remote_request.set(True)
        try:
            with pytest.raises(Fault) as error:
                target.authorize()
            assert error.value.status == 403
        finally:
            remote_request.reset(token)
    finally:
        resume.set()
        await task
    assert target.lan_allowed


@pytest.mark.parametrize("mode", ["auto", "off"])
async def test_runtime_rejects_changed_configuration_before_launch(
    tmp_path, host, monkeypatch, mode
):
    import os

    from opencode import runtime

    service = Sandbox(tmp_path)
    await service.update({"mode": mode})
    program = tmp_path / "binary"
    program.touch()
    target = service.register("test")
    await target.select(program)
    base = Runtime(program, tmp_path / "profiles" / "account", target=target)
    base.write_config({"tool": "none"})
    manager = base.fork()
    db = manager.validate_paths() / "opencode.db"
    launch = AsyncMock()
    monkeypatch.setattr(runtime, "launch", launch)
    base.config_path.write_text('{"tool": "bash"}')
    with pytest.raises(Fault) as failed:
        await manager.start("serve")
    assert failed.value.code == ISOLATION
    base.write_config({"tool": "none"})
    private = tmp_path / "private"
    private.write_text("unchanged")
    os.link(private, db)
    with pytest.raises(Fault) as failed:
        await base.start("serve")
    assert failed.value.code == ISOLATION
    assert private.read_text() == "unchanged"
    launch.assert_not_called()


def test_configuration_parent_must_be_private(tmp_path):
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    profiles = tmp_path / "profiles"
    try:
        profiles.symlink_to(foreign, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(Fault) as failure:
        Runtime(tmp_path / "program", profiles / "account").write_config({})
    assert failure.value.code == ISOLATION
    assert not list(foreign.iterdir())


def test_native_images_without_reader_drop_existing_reader_session(tmp_path):
    from test_attachments_api import COMBO, ClientHelper, make_png_bytes

    from codex import CodexAcpProvider
    from db import uid
    from providers import capabilities

    codex = CodexAcpProvider()
    codex.caps = capabilities({"vision": []}, "vision", None)
    codex.update_reader(False)
    assert not codex.caps["files"]["enabled"]
    codex.reader_vision = True
    codex.update_reader(False)
    files = codex.caps["files"]
    assert files["enabled"] and not files["reader_ready"] and not files["ocr_ready"]
    assert "txt" not in files["extensions"] and "png" in files["extensions"]

    with ClientHelper(tmp_path) as ui:
        _, branch = ui.create_root()
        drafts = f"branches/{branch}/drafts"
        draft = ui.http.post(drafts, json={"kind": "question"}).json()["draft_id"]
        item, revision = ui.upload_file(draft, "image.png", make_png_bytes())
        aid = item["attachment"]["attachment_id"]
        questions = f"branches/{branch}/questions"

        def submit(**values):
            result = (
                ui.http.post(
                    questions,
                    json=dict(**COMBO, question="看图", **values),
                    headers={"Idempotency-Key": uid()},
                )
                .raise_for_status()
                .json()
            )
            assert ui.wait_run(result["run_id"])["status"] == "completed"
            return result["answer_version_id"]

        # Start with an actual reader-backed session. A native-only image
        # already needs no token, even when the parser is available.
        ui.agent.model_files(COMBO["model"]).update(vision=False, native_image_extensions=[])
        answer = submit(
            tip_version_id=None,
            draft_id=draft,
            draft_revision=revision,
            attachment_ids=[aid],
            focus_attachment_ids=[aid],
        )
        pool = ui.app.state.jobs.pools["fake"]
        assert pool.session_tokens.get(branch)
        previous = pool.live[branch]
        # Dispatch through the real scheduler but use a synthetic image sink.
        ui.agent.caps["files"] = files
        ui.agent.model_files(COMBO["model"]).update(codex.model_files("vision"))
        submit(tip_version_id=answer)
        assert not pool.session_tokens.get(branch) and previous != pool.live[branch]
        assert ui.agent.image_calls[-1][0]["attachment_id"] == aid
        assert ui.agent.sessions[pool.live[branch]]  # Native input still permits search.
    codex.update_reader(True)
    assert "txt" in codex.caps["files"]["extensions"]
