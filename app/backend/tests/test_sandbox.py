"""HS-01..07. Synthetic host policy, delivery and LAN tests. No external network."""

import asyncio
import json
import time
from unittest.mock import AsyncMock

import pytest
import test_opencode
from test_api import WS, Browser, subscribe
from test_opencode import REMOTE, ROOT, add, caps, default, send, set_lan, tree

from db import Fault, remote_request
from opencode.connection import Connection
from opencode.runtime import ISOLATION, Runtime
from sandbox import policy
from sandbox.models import Component
from sandbox.policy import LaunchFailure, Sandbox

BASE = "security/sandbox"
native = test_opencode.native


@pytest.fixture
def host(monkeypatch):
    status = {"status": "ready"}

    def inspect(system, root):
        return Component.model_validate({"name": "Bubblewrap", **status})

    monkeypatch.setattr(policy, "host_platform", lambda: "linux")
    monkeypatch.setattr(policy, "inspect_host", inspect)
    return status


def save(ui, **changes):
    return ui.http.patch(BASE, json=changes).raise_for_status().json()


def test_local_only_strict_atomic_preferences(tmp_path, host, monkeypatch):
    with Browser(tmp_path) as ui:
        state = ui.get(BASE)
        assert state["mode"] == "auto" and state["download_source"] == "domestic_first"
        assert [x["harness_id"] for x in state["harnesses"]] == [
            "opencode",
            "antigravity",
            "dsh",
            "codex",
        ]
        assert not (tmp_path / "sandbox.json").exists()
        assert str(tmp_path) not in json.dumps(state)
        assert not (tmp_path / "opencode-home").exists()
        for verb, path in [
            ("GET", ""),
            ("PATCH", ""),
            ("POST", "/check"),
            ("POST", "/install"),
            ("POST", "/install/cancel"),
        ]:
            response = ui.http.request(verb, BASE + path, json={}, headers=REMOTE)
            assert response.status_code == 403
            assert response.json()["code"] == "PERMISSION_DENIED"
        for body in [
            {"mode": "required"},
            {"download_source": None},
            {"mode": "off", "path": "/tmp"},
            {"mode": "off", "download_source": "other"},
        ]:
            assert ui.http.patch(BASE, json=body).status_code == 422
        for action in ("/check", "/install", "/install/cancel"):
            assert (
                ui.http.post(
                    BASE + action, json={"url": "https://invalid.test"}
                ).status_code
                == 422
            )
        assert ui.http.patch("settings", json={"mode": "off"}).status_code == 422
        assert ui.get(BASE)["mode"] == "auto"
        assert save(ui, mode="off", download_source="official")["mode"] == "off"
        del ui.http.headers["origin"]
        assert ui.get(BASE)["mode"] == "off"
        assert ui.http.patch(BASE, json={"mode": "auto"}).status_code == 403
        assert ui.http.post(BASE + "/install", json={}).status_code == 403
    path = tmp_path / "sandbox.json"
    assert json.loads(path.read_bytes()) == {
        "mode": "off",
        "download_source": "official",
    }
    with Browser(tmp_path) as ui:
        assert ui.get(BASE)["harnesses"][0]["next_run"] == "direct"
        assert ui.post(BASE + "/check", {}, 200)["mode"] == "off"
        monkeypatch.setattr(
            policy, "write_private", lambda *_: (_ for _ in ()).throw(OSError("hidden"))
        )
        response = ui.http.patch(BASE, json={"mode": "auto"})
        assert response.status_code == 503 and "hidden" not in response.text
        assert ui.get(BASE)["mode"] == "off"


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


@pytest.mark.parametrize("reason", ["off", "missing", "restricted"])
def test_pause_lan_preserve_grants_and_filter_usage(
    tmp_path, host, native, reason, monkeypatch
):
    with Browser(tmp_path) as ui:
        go = add(ui)[3]
        other = add(ui, "free")[0]
        default(ui, go).raise_for_status()
        set_lan(ui, go)
        branch = tree(ui)

        def available():
            remote = ui.http.get("capabilities", headers=REMOTE).json()
            return {
                m["id"]
                for c in remote["harnesses"]
                if c["harness_id"] == "opencode"
                for m in c["models"]
                if m["available"]
            }

        assert go["id"] in available() and other["id"] not in available()
        if reason == "off":
            save(ui, mode="off")
        else:
            host["status"] = reason
            ui.post(BASE + "/check", {}, 200)
        assert ui.get(BASE)["harnesses"][0]["lan_paused"]
        assert caps(ui)["models"][0]["available"]
        assert not available()
        assert ui.get(ROOT)["connections"][0]["lan_enabled"]
        shared = ui.http.get(ROOT, headers=REMOTE).json()["connections"][0]
        assert (
            shared["quota"] is None
            and not shared["budgets"]
            and shared["go"] == "unknown"
        )
        refresh = AsyncMock()
        monkeypatch.setattr(Connection, "refresh_usage", refresh)
        ui.http.headers.update(REMOTE)
        assert send(ui, branch, "拒绝远端", 403)["code"] == "PERMISSION_DENIED"
        assert ui.get(f"branches/{branch}/usage")["quota"]["monthly_percent"] is None
        del ui.http.headers["X-Curio-Remote"]
        with (
            ui.http.websocket_connect(WS) as local,
            ui.http.websocket_connect(WS, headers=REMOTE) as ws,
        ):
            subscribe(ws, branch)
            ui.http.get(f"branches/{branch}/usage", headers=REMOTE).raise_for_status()
            time.sleep(0.05)
            assert not refresh.await_count
            assert not native.calls
            set_lan(ui, go, False)
            assert local.receive_json() == {"type": "capabilities.changed"}
        host["status"] = "ready"
        if reason == "off":
            save(ui, mode="auto")
        else:
            ui.post(BASE + "/check", {}, 200)
        assert not available()
        set_lan(ui, go)
        assert go["id"] in available() and other["id"] not in available()
        assert not native.calls


def test_remote_rechecked_when_dequeued_and_local_rebuilt(tmp_path, host, native):
    with Browser(tmp_path) as ui:
        model = add(ui)[3]
        default(ui, model).raise_for_status()
        set_lan(ui, model)
        b = tree(ui)
        ui.wait("runs/" + send(ui, b, "first")["run_id"])
        jobs = ui.app.state.jobs
        jobs.limits["opencode"] = asyncio.Semaphore(0)
        ui.http.headers.update(REMOTE)
        queue = send(ui, b, "queued")
        del ui.http.headers["X-Curio-Remote"]
        save(ui, mode="off")
        assert ui.http.portal is not None
        ui.http.portal.call(jobs.limits["opencode"].release)
        assert (
            ui.wait("runs/" + queue["run_id"])["error"]["code"] == "PERMISSION_DENIED"
        )
        ui.http.headers.update(REMOTE)
        assert (
            ui.post("runs/" + queue["run_id"] + "/retry", {}, 403)["code"]
            == "PERMISSION_DENIED"
        )
        del ui.http.headers["X-Curio-Remote"]
        assert len(native.calls) == 1
        assert (
            ui.wait("runs/" + send(ui, tree(ui), "local")["run_id"])["status"]
            == "completed"
        )
        assert len(native.calls) == 2 and native.calls[0][0] != native.calls[1][0]
        assert native.tools == [{"websearch"}, {"websearch"}]


def test_install_singleton_cancellation_recheck_and_redaction(
    tmp_path, host, monkeypatch
):
    host.update(status="missing", installable=True)
    calls = []

    async def install(service, source, progress):
        calls.append(source)
        if len(calls) == 1:
            progress.stage, progress.cancellable = "downloading", True
            await asyncio.sleep(30)
        if len(calls) == 2:
            raise RuntimeError("private detail")
        host.update(status="ready", installable=False)

    monkeypatch.setattr("sandbox.packages.install", install)
    with Browser(tmp_path) as ui:

        def wait_for(stage):
            for _ in range(120):
                state = ui.get(BASE)
                if state["installation"]["stage"] == stage:
                    return state
                time.sleep(0.01)
            raise AssertionError(stage)

        save(ui, mode="off")
        ui.post(BASE + "/install", {}, 200)
        wait_for("downloading")
        ui.post(BASE + "/install", {}, 200)
        assert calls == ["domestic_first"]
        ui.post(BASE + "/install/cancel", {}, 200)
        wait_for("cancelled")
        save(ui, download_source="official")
        ui.post(BASE + "/install", {}, 200)
        failed = wait_for("failed")
        assert "private detail" not in json.dumps(failed)
        assert failed["installation"]["error"] == "INSTALL_FAILED"
        ui.post(BASE + "/install", {}, 200)
        assert wait_for("completed")["mode"] == "off"
        ui.post(BASE + "/install", {}, 200)
        assert calls == ["domestic_first", "official", "official"]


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


def test_component_removal_and_restore_without_changing_grants(
    tmp_path, host, native, monkeypatch
):
    version = [1]
    monkeypatch.setattr(Sandbox, "fingerprint", lambda _: version[0])
    with Browser(tmp_path) as ui:
        go = add(ui)[3]
        default(ui, go).raise_for_status()
        set_lan(ui, go)
        branch = tree(ui)
        first = send(ui, branch, "历史问题")
        assert ui.wait("runs/" + first["run_id"])["status"] == "completed"
        for status, expected in [("missing", "direct"), ("ready", "sandbox")]:
            host["status"] = status
            version[0] += 1
            # Fail closed on the LAN even before the background check completes.
            assert not ui.app.state.sandbox.targets["opencode"].lan_allowed
            for _ in range(80):
                snapshot = ui.get(BASE)
                if snapshot["harnesses"][0]["next_run"] == expected:
                    break
                time.sleep(0.05)
            else:
                pytest.fail("No automatic component refresh")
            assert ui.get(ROOT)["connections"][0]["lan_enabled"]
            assert snapshot["mode"] == "auto"
            assert len(native.calls) == 1
        ui.http.headers.update(REMOTE)
        again = send(ui, branch, "继续")
        assert ui.wait("runs/" + again["run_id"])["status"] == "completed"
        assert native.calls[1][0] != native.calls[0][0]
        assert "历史问题" in native.calls[1][2]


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


def test_program_save_failure_restores_selected_target(tmp_path, host, monkeypatch):
    from opencode import provider

    old = tmp_path / "previous"
    new = tmp_path / "next"
    old.touch()
    new.touch()
    monkeypatch.setattr(provider, "locate", lambda root, path: type(old)(path))
    monkeypatch.setattr(Runtime, "version", AsyncMock(return_value="2.5.1"))
    with Browser(tmp_path) as ui:
        url = ROOT + "/program"
        ui.http.patch(url, json={"path": str(old), "enabled": True}).raise_for_status()
        oc = ui.app.state.jobs.resolve("opencode")
        assert oc.target.binary == old
        monkeypatch.setattr(
            provider, "write_private", lambda *_: (_ for _ in ()).throw(OSError())
        )
        assert ui.http.patch(url, json={"path": str(new)}).status_code == 503
        assert oc.target.binary == oc.binary == old
        assert not oc.target.changed and ui.get(ROOT)["path"] == str(old)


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


def test_invalid_host_preferences_need_explicit_local_repair(tmp_path, host):
    path = tmp_path / "sandbox.json"
    path.write_text('{"mode":"off"')
    with Browser(tmp_path) as ui:
        first = ui.get(BASE)["harnesses"][0]
        assert first["lan_paused"] and first["next_run"] == "blocked"
        assert first["reason"] == "PREFERENCES_INVALID"
        assert (
            ui.http.patch(BASE, json={"download_source": "official"}).status_code == 503
        )
        assert path.read_text() == '{"mode":"off"'
        assert (
            ui.http.patch(BASE, json={"mode": "auto"}, headers=REMOTE).status_code
            == 403
        )
        assert save(ui, mode="off")["harnesses"][0]["next_run"] == "direct"
        assert save(ui, mode="auto")["harnesses"][0]["next_run"] == "sandbox"
