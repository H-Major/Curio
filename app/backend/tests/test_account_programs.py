"""M5 program management over the production identity gateway. No host discovery, install, credential or network."""

import asyncio
import json
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from account_client import application, browser, call, initialize, login
from version_samples import Samples

from account_programs import inventory
from db import Fault
from harness_versions import catalog

OC = "/connection/opencode"
HOST = "/admin/harnesses/opencode/program"
SEC = "/security/sandbox"
SECRET = "program test fixture password"


async def compatible(p):
    assert p.executable.is_file() and "programs" in p.executable.parts
    return p.version or "9.0.1"


def native(tmp, name):
    target = tmp / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(sys.executable).resolve(), target)
    target.chmod(0o500)
    return target


@pytest.fixture
def site(tmp_path, monkeypatch, legacy_program_evidence):
    with program_site(tmp_path, monkeypatch) as fixture:
        yield fixture


@contextmanager
def program_site(tmp_path, monkeypatch):
    samples = Samples(monkeypatch, tmp_path)
    app = application(tmp_path)
    with browser(app) as c:
        view = initialize(c, SECRET)
        service = app.state.gateway.programs
        service.probe = compatible

        def send(
            method, path, body=None, *, status=200, version=None, v2=False, library=None
        ):
            res = call(
                c,
                view,
                method,
                path,
                body,
                version=version,
                **({"X-Library-Id": library} if library else {}),
                **({"X-Harness-Contract": "2"} if v2 else {}),
            )
            assert res.status_code == status, (method, path, res.text)
            return res.json()

        app.state.test_portal = c.portal
        yield send, service, samples, app


def remote(app, send):
    send(
        "PUT",
        "/settings/public-domains",
        {"domains": ["chat.example.org"], "previous": []},
    )
    send(
        "PATCH",
        "/admin/network",
        {"public_access_enabled": True},
        version=send("GET", "/admin/network")["revision"],
    )
    c = browser(app, "public")
    c.portal = (
        app.state.test_portal
    )  # A single running lifespan and event loop for both entries.
    return c, login(c, "admin@example.org", SECRET)


def finish(send, prefix=OC):
    for _ in range(100):
        view = send("GET", prefix + "/versions")
        if not view["busy"]:
            return view
        time.sleep(0.02)
    pytest.fail("maintenance did not complete")


def remove_sample(path: Path):
    # Only test-created, read-only host fixtures. The managed copy is untouched.
    if sys.platform == "win32":
        path.chmod(0o600)
    path.unlink()


def select_test_runtime(monkeypatch, checksum, *, package="linux-x64"):
    from dataclasses import replace

    from isolation.platforms.catalog import NODE

    monkeypatch.setitem(NODE, package, replace(NODE[package], digest=checksum))


def select_test_platform(monkeypatch, name="test-platform"):
    from isolation import process
    from isolation.platforms.catalog import BUILDS

    monkeypatch.setitem(BUILDS, name, BUILDS["linux"])
    monkeypatch.setattr(process, "machine", lambda: name)


def approve_oc_samples(monkeypatch, *samples):
    from account_programs import qualification

    select_test_platform(monkeypatch)
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "test-platform",
        tuple(
            {"opencode": (s.program.version, s.program.entry, None, None, None)}
            for s in samples
        ),
    )


@pytest.fixture
def activatable(site, monkeypatch):
    from isolation import process

    send, service, samples, _ = site
    approve_oc_samples(monkeypatch, samples.initial[1])
    monkeypatch.setattr(process, "installed", lambda: True)
    samples.cache(service.base / "opencode", samples.initial[1])
    send("POST", OC + "/install")
    assert finish(send)["readiness"] == "ready"

    def activate(enabled, status=200):
        return send(
            "PATCH",
            "/admin/harnesses/opencode",
            {"enabled": enabled},
            version=send("GET", "/admin/policy")["revision"],
            status=status,
        )

    return send, service, activate


def test_activation_works_without_global_switch(activatable):
    send, _, legacy = activatable
    library = send("GET", "/projects")["library_id"]
    before = send("GET", OC)
    assert not before["enabled"]
    enabled = send(
        "PATCH", OC + "/activation", {"enabled": True},
        version=before["revision"], library=library,
    )
    assert enabled["enabled"] and enabled["key_supported"]
    legacy(False)
    disabled = send("GET", OC)
    assert not disabled["enabled"]
    assert send(
        "PATCH", OC + "/activation", {"enabled": True},
        version=disabled["revision"], library=library,
    )["enabled"]


def test_activation_rolls_back_on_failed_audit_or_personal_write(
    activatable, monkeypatch
):
    from personal_credentials import Vault, VaultError

    send, service, activate = activatable
    before = send("GET", OC)
    policy = send("GET", "/admin/policy")

    def fail(*args, **kwargs):
        raise VaultError()

    with monkeypatch.context() as patch:
        patch.setattr(Vault, "set_enabled", fail)
        activate(True, 503)
    assert send("GET", "/admin/policy") == policy
    assert send("GET", OC) == before
    service.auth.db.execute("""CREATE TEMP TRIGGER refuse_activation BEFORE INSERT ON audit_events
        WHEN NEW.event='harness.enable' BEGIN SELECT RAISE(ABORT,'test-only'); END""")
    activate(True, 503)
    assert send("GET", "/admin/policy") == policy
    assert send("GET", OC) == before
    assert not any(
        e["event"] == "personal.enable" for e in send("GET", "/admin/audit")["items"]
    )


def test_activation_verifies_content_outside_policy_lock(activatable, monkeypatch):
    send, service, activate = activatable
    verify = service.verify
    calls = []

    async def checked(h):
        assert not service.auth.store.gate.locked()
        assert not service.auth.db.in_transaction
        assert service.readiness(h) == "busy"
        calls.append(h)
        return await verify(h)

    monkeypatch.setattr(service, "verify", checked)
    service.discovering.add("opencode")
    activate(True, 503)
    service.discovering.clear()
    assert not calls
    policy = activate(True)
    assert activate(True) == policy
    program = service.get("opencode")
    program.executable.chmod(0o700)
    program.executable.write_bytes(b"changed")
    disabled = activate(False)
    assert activate(False) == disabled
    assert calls == ["opencode"]
    activate(True, 503)
    assert calls == ["opencode", "opencode"]
    assert not service.discovering and not service.get("opencode")
    assert send("GET", "/admin/policy") == disabled


@pytest.mark.parametrize(
    "change,status",
    [("actor", 401), ("selection", 503), ("busy", 503), ("platform", 503)],
)
def test_activation_rechecks_at_commit(activatable, monkeypatch, change, status):
    from dataclasses import replace

    from isolation import process

    send, service, activate = activatable
    auth = service.auth
    original = send("GET", "/admin/policy")
    prepare = auth.prepare_enable

    async def changed(h):
        ready = await prepare(h)
        assert ready()
        if change == "actor":
            now = auth.clock()
            monkeypatch.setattr(auth, "clock", lambda: now + 901)
        elif change == "selection":
            service.current[h] = replace(service.get(h))
        elif change == "busy":
            service.discovering.add(h)
        else:
            monkeypatch.setattr(process, "installed", lambda: False)
        return ready

    clock = auth.clock
    monkeypatch.setattr(auth, "prepare_enable", changed)
    activate(True, status)
    monkeypatch.setattr(auth, "clock", clock)
    assert send("GET", "/admin/policy") == original


def test_host_copy_private_immutable_discovery_and_maintenance(
    tmp_path, site, monkeypatch
):
    send, service, _, app = site
    exe = native(tmp_path, "bin/opencode" + inventory.EXE)
    monkeypatch.setattr(inventory.paths, "search_dirs", lambda: [exe.parent])
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert send("GET", HOST)["candidates"] == []
    candidate = send("POST", HOST + "/check")["candidates"][0]
    assert candidate["path"] == str(exe)
    body = {"candidate_id": candidate["candidate_id"]}
    send("PATCH", OC + "/program", body)
    program = service.get("opencode")
    assert (
        program
        and program.executable != exe
        and program.executable.read_bytes() == exe.read_bytes()
    )
    send("PATCH", OC + "/program", body, status=409)
    send("PATCH", OC + "/program", {"path": str(exe), "enabled": True}, status=422)
    send("PATCH", OC + "/program", {"path": str(program.executable)}, status=422)
    send("POST", OC + "/uninstall", {"action_id": "a" * 64}, status=409)
    monkeypatch.setattr(service, "busy", lambda h: True)
    send("PATCH", OC + "/program", {"path": ""}, status=409)
    monkeypatch.setattr(service, "busy", lambda h: False)
    c, view = remote(app, send)
    assert call(c, view, "GET", HOST).json()["path"] == str(exe)
    assert call(c, view, "POST", HOST + "/check").status_code == 200
    assert (
        call(
            c, view, "PATCH", OC + "/download-source", {"download_source": "official"}
        ).status_code
        == 200
    )
    assert call(c, view, "GET", OC + "/versions").json()["current"]
    assert call(c, view, "GET", SEC).status_code == 404
    assert call(c, view, "GET", "/admin/network").status_code == 403
    assert call(c, view, "POST", OC + "/local/preview").status_code == 403
    c.close()
    exe.chmod(0o700)
    exe.write_bytes(b"changed")
    assert asyncio.run(service.verify("opencode")) is None
    assert service.get("opencode") is None
    send("PATCH", OC + "/program", {"path": ""})
    assert exe.read_bytes() == b"changed" and not program.executable.exists()


def test_install_update_rollback_uninstall_and_no_private_deletion(
    tmp_path, site, monkeypatch
):
    send, service, samples, _ = site
    root = service.base / "opencode"
    samples.cache(root, samples.initial[1])
    send("POST", OC + "/install", {"url": "https://example.org"}, status=422)
    send("POST", OC + "/install")
    first = finish(send)
    assert first["installation"]["stage"] == "completed", first
    p = service.get("opencode")
    assert p and p.version == "2.5.1"
    assert asyncio.run(service.verify("opencode")) == p
    unrelated = root / "releases" / ("f" * 32)
    unrelated.mkdir()
    (unrelated / "untouched").write_bytes(b"original")
    new = samples.oc("2.5.2")
    samples.cache(root, new)
    approve_oc_samples(monkeypatch, samples.initial[1], new)

    async def fetch():
        return samples.signed([samples.initial[0], new], revision=2)

    monkeypatch.setattr(catalog, "fetch", fetch)
    refresh = send("POST", OC + "/versions/check", {"trigger": "manual"})
    update = {"action_id": refresh["update"]["action_id"]}
    send("POST", OC + "/versions/update", update)
    changed = finish(send)
    assert changed["installation"]["stage"] == "completed", changed
    assert service.get("opencode").version == "2.5.2"
    send("POST", OC + "/versions/update", update, status=409)
    send(
        "POST",
        OC + "/uninstall",
        {"action_id": first["uninstall"]["action_id"]},
        status=409,
    )
    send(
        "POST",
        OC + "/versions/rollback",
        {"action_id": changed["rollback"]["action_id"]},
    )
    last = finish(send)
    assert service.get("opencode") == p
    send("POST", OC + "/uninstall", {"action_id": last["uninstall"]["action_id"]})
    assert service.get("opencode") is None and not p.executable.exists()
    assert (unrelated / "untouched").read_bytes() == b"original"


@pytest.mark.parametrize(
    "loss", ["initial", "before_update", "after_update", "receipt"]
)
def test_rollback_rechecks_qualification_and_receipt(site, monkeypatch, loss):
    send, service, samples, _ = site
    root = service.base / "opencode"
    first = samples.initial[1]
    second = samples.oc("2.5.2")
    samples.cache(root, first)
    samples.cache(root, second)
    if loss == "initial":
        approve_oc_samples(monkeypatch, second)
    else:
        approve_oc_samples(monkeypatch, first, second)
    send("POST", OC + "/install")
    finish(send)
    old = service.get("opencode")
    assert old and old.version == first.program.version

    async def fetch():
        return samples.signed([samples.initial[0], second], revision=2)

    monkeypatch.setattr(catalog, "fetch", fetch)
    update = send("POST", OC + "/versions/check", {"trigger": "manual"})["update"]
    assert update["reversible"] == (loss != "initial")
    if loss == "before_update":
        (old.executable.parent / "receipt.json").write_bytes(b"{}")
    send("POST", OC + "/versions/update", {"action_id": update["action_id"]})
    changed = finish(send)
    active = service.get("opencode")
    assert active and active.version == second.program.version
    if loss in {"initial", "before_update"}:
        assert changed["rollback"] is None and not changed["previous"]
        # Ownership of a release with a broken receipt is unproven.
        assert old.executable.exists() == (loss == "before_update")
        return
    if loss == "after_update":
        approve_oc_samples(monkeypatch, second)
    else:
        (old.executable.parent / "receipt.json").write_bytes(b"{}")
    service.probe = lambda *_: pytest.fail("must reject before probe")
    send(
        "POST",
        OC + "/versions/rollback",
        {"action_id": changed["rollback"]["action_id"]},
    )
    refused = finish(send)
    assert refused["installation"]["error"] == (
        "PROGRAM_UNQUALIFIED" if loss == "after_update" else "INSTALL_INTEGRITY"
    )
    assert asyncio.run(service.verify("opencode")) == active


@pytest.mark.parametrize("uninstall_first", [False, True])
def test_release_invalid_mixed_pair_in_either_order(
    site, tmp_path, monkeypatch, uninstall_first
):
    send, service, samples, _ = site
    prefix = "/connection/codex"
    root = service.base / "codex"
    cli = native(tmp_path, "codex" + inventory.EXE)
    node = native(tmp_path, "node" + inventory.EXE)
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    samples.cache(root, samples.initial[0])
    send("PATCH", prefix + "/program", {"codex_path": str(cli)})
    send("POST", prefix + "/install", {"target": "adapter"})
    finish(send, prefix)
    old = service.get("codex")
    assert old and old.acp and old.acp_version
    moved = cli.rename(cli.with_name("moved" + inventory.EXE))
    original = moved.read_bytes()

    async def fetch():
        return samples.signed(
            revision=2,
            revoked=[
                {
                    "component": "adapter",
                    "version": old.acp_version,
                    "reason": "fixture",
                }
            ],
        )

    def uninstall():
        target = send("GET", prefix + "/versions")["uninstall"]
        send("POST", prefix + "/uninstall", {"action_id": target["action_id"]})

    def detach():
        send("PATCH", prefix + "/program", {"codex_path": ""})

    monkeypatch.setattr(catalog, "fetch", fetch)
    send("POST", prefix + "/versions/check", {"trigger": "manual"})
    assert service.get("codex") is None
    service.probe = lambda *_: pytest.fail("removal must not start any program")
    first, last = (uninstall, detach) if uninstall_first else (detach, uninstall)
    first()
    state = send("GET", prefix + "/versions")
    assert set(state["current"]) == ({"cli"} if uninstall_first else {"adapter"})
    assert state["readiness"] == "not_selected"
    assert not service.selection["codex"].fingerprint
    assert asyncio.run(service.verify("codex")) is None
    last()
    assert not send("GET", prefix + "/versions")["current"]
    assert not old.acp.exists() and not old.executable.exists()
    assert moved.read_bytes() == original and node.read_bytes() == original


def test_sandbox_component_routes_retired(site):
    send, *_ = site
    send("GET", SEC, status=404)
    send("POST", SEC + "/install", status=404)


def test_other_native_layouts_and_host_reselection(tmp_path, site):
    send, service, _, _ = site
    for h in ("codex", "antigravity", "dsh"):
        exe = native(tmp_path, h + inventory.EXE)
        body = {"path": str(exe)}
        if h == "codex":
            body = {
                "codex_path": str(exe),
                "acp_adapter_path": str(native(tmp_path, "adapter" + inventory.EXE)),
            }
        send("PATCH", "/connection/" + h + "/program", body)
        p = service.get(h)
        assert p and p.executable != exe and asyncio.run(service.verify(h)) == p
        if h == "codex":
            assert p.acp
            remove_sample(exe)
            remove_sample(Path(body["acp_adapter_path"]))
            assert asyncio.run(service.verify(h)) is None
            send(
                "PATCH",
                "/connection/codex/program",
                {"codex_path": "", "acp_adapter_path": ""},
            )
            assert not p.acp.exists() and not p.executable.exists()
    send(
        "PATCH",
        "/connection/dsh/program",
        {"path": str(tmp_path / "absent")},
        status=422,
    )
    assert service.get("dsh")


def code_mode_host(folder, suffix=b""):
    path = native(folder, "codex-code-mode-host" + inventory.EXE)
    path.chmod(0o700)
    with path.open("ab") as stream:
        stream.write(b"codex-code-mode-host9.0.1" + suffix)
    path.chmod(0o500)
    return path


@pytest.mark.skipif(sys.platform != "linux", reason="Linux development execution")
def test_codex_development_helper_is_bound_to_selection(tmp_path, site, monkeypatch):
    from isolation.process import image

    send, service, _, _ = site
    cli = native(tmp_path, "bin/codex")
    acp = native(tmp_path, "bin/codex-acp")
    monkeypatch.setattr(inventory.discovery, "cli_locations", lambda: [cli])
    monkeypatch.setattr(inventory.paths, "search_dirs", lambda: [cli.parent])
    source = code_mode_host(cli.parent)
    path = "/connection/codex/program"
    send("PATCH", path, {"acp_adapter_path": str(acp)})

    def candidate():
        page = send("POST", "/admin/harnesses/codex/program/check")
        row = next(c for c in page["candidates"] if c["component"] == "cli")
        return {"candidate_id": row["candidate_id"]}

    stale = candidate()
    source.unlink()
    source = code_mode_host(cli.parent, b"replacement")
    send("PATCH", path, stale, v2=True, status=409)
    send("PATCH", path, candidate(), v2=True)
    program = service.get("codex")
    assert program
    target = program.executable.with_name(source.name)
    assert target.read_bytes() == source.read_bytes() and target != source
    assert asyncio.run(service.verify("codex")) is program

    async def launch():
        return await asyncio.gather(
            *(service.verify("codex", development=True) for _ in range(2))
        )

    assert asyncio.run(launch()) == [program, program]
    assert target.stat().st_mode & 0o777 == 0o500
    assert target not in image(program, adapter=True).mounts.values()
    source.rename(source.with_suffix(".moved"))
    source.symlink_to(source.with_suffix(".moved"))
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        asyncio.run(service.verify("codex", development=True))
    source.unlink()
    source.with_suffix(".moved").rename(source)
    target.chmod(0o700)
    target.write_bytes(b"changed")
    target.chmod(0o500)
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        asyncio.run(service.verify("codex", development=True))
    assert asyncio.run(service.verify("codex")) is program


@pytest.mark.parametrize("suffix", [".mjs", ".JS"])
def test_manual_codex_script_uses_reviewed_adapter_and_node(tmp_path, suffix, site):
    from account_programs import selection
    from account_programs.models import Selection

    _, service, samples, _ = site
    source = tmp_path / ("codex-acp" + suffix)
    source.write_bytes(b"adapter 2.14.1")
    catalog = service.catalog["codex"]
    instance = service.instance
    root = service.base / "codex"
    state = Selection()
    selection.capture(state, root, instance, source, "adapter", catalog, True)
    pin = state.pins["adapter"]
    assert selection.need_node(state)
    assert pin.version == samples.initial[0].adapter.version
    target = inventory.validate_pin(root, instance, "adapter", pin, catalog)
    assert target.name == "index.js" and target.read_bytes() == source.read_bytes()
    source.write_bytes(b"unrecognized")
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        inventory.validate_pin(root, instance, "adapter", pin, catalog)
    with pytest.raises(Fault, match="PROGRAM_INCOMPATIBLE"):
        inventory.resolve(source, "adapter", instance, catalog)


def test_codex_older_import_requires_exact_helper_pair(tmp_path):
    from dataclasses import replace

    from harness_plugins.codex.spec import CODE_MODE_HOST

    instance = tmp_path / "instance"
    root = instance / "programs/codex"
    root.mkdir(mode=0o700, parents=True)
    cli = native(tmp_path, "bin/codex" + inventory.EXE)
    pin = inventory.capture(root, instance, cli, "cli", None)
    helper = code_mode_host(cli.parent)
    target = inventory.destination(root, "cli", pin).with_name(helper.name)
    inventory.prepare_development_helper(root, "cli", pin, CODE_MODE_HOST)
    assert not target.exists()
    approved = replace(CODE_MODE_HOST, legacy=((pin.digest, inventory.digest(helper)),))
    inventory.prepare_development_helper(root, "cli", pin, approved)
    assert target.read_bytes() == helper.read_bytes()
    remove_sample(helper)
    code_mode_host(cli.parent, b"unapproved")
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        inventory.prepare_development_helper(root, "cli", pin, approved)


def sample_package(tmp_path):
    npm = tmp_path / "bin/lib/node_modules/@deepseek-ai/dsh"
    for file in (
        "lib/bin.js",
        "node_modules/@deepseek-ai/dsh-base/cordis.patch.yml",
        "node_modules/@deepseek-ai/dsh-acp-app/cordis.patch.yml",
        ".npmrc",
    ):
        target = npm / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"payload")
    (npm / "package.json").write_text(
        json.dumps({"name": "@deepseek-ai/dsh", "bin": {"dsh": "lib/bin.js"}})
    )
    return npm


def test_dsh_npm_only_approved_payload_is_copied(tmp_path, site, monkeypatch):
    send, service, _, _ = site
    npm = sample_package(tmp_path)
    node = native(tmp_path, "node" + inventory.EXE)
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    send("PATCH", "/connection/dsh/program", {"path": str(npm / "lib/bin.js")})
    p = service.get("dsh")
    assert p and p.node and p.node != node and p.script.is_file()
    assert not (p.dependencies[0] / ".npmrc").exists()
    extra = p.dependencies[0] / "unreviewed"
    extra.mkdir()
    with pytest.raises(Fault, match="PROGRAM_INCOMPATIBLE"):
        inventory.digest(p.dependencies[0], True, snapshot=True)
    extra.rmdir()
    (npm / "settings.json").write_bytes(b"private")
    assert asyncio.run(service.verify("dsh")) is None


def test_failed_probe_cannot_publish(tmp_path, site, monkeypatch):
    send, service, samples, _ = site
    samples.cache(service.base / "opencode", samples.initial[1])

    async def reject(_):
        raise Fault("PROGRAM_INCOMPATIBLE", 422)

    service.probe = reject
    send("POST", OC + "/install")
    assert finish(send)["installation"]["error"] == "PROGRAM_INCOMPATIBLE"
    assert service.get("opencode") is None
    assert not list((service.base / "opencode/releases").iterdir())


def test_outstanding_install_reserves_all_users_until_session_expiry(site, monkeypatch):
    import threading

    send, service, samples, _ = site
    samples.cache(service.base / "opencode", samples.initial[1])
    entered = threading.Event()
    release = threading.Event()

    async def hold(p):
        entered.set()
        while not release.is_set():
            await asyncio.sleep(0.01)
        return p.version

    service.probe = hold
    first = send("POST", OC + "/install")
    assert entered.wait(3)
    try:
        duplicate = send("POST", OC + "/install")
        assert duplicate["installation"]["task_id"] == first["installation"]["task_id"]
        assert duplicate["busy"] and not service.get("opencode")
        send("POST", OC + "/versions/update", {"action_id": "a" * 64}, status=409)
        send("PATCH", OC + "/program", {"path": ""}, status=409)
        send("POST", OC + "/install/cancel", {"task_id": "other"}, status=409)
        # Admin operations remain valid up to the access deadline.
        (expires,) = service.auth.db.execute(
            "SELECT access_expires_at FROM web_sessions"
        ).fetchone()
        monkeypatch.setattr(service.auth, "clock", lambda: expires - 1)
    finally:
        release.set()
    view = finish(send)
    assert view["installation"]["stage"] == "completed"
    assert service.get("opencode")


def test_remote_managed_install_rejects_extra_path(site):
    send, service, samples, app = site
    samples.cache(service.base / "opencode", samples.initial[1])
    c, view = remote(app, send)
    try:
        result = call(c, view, "POST", OC + "/install")
        assert result.status_code == 200
        assert finish(send)["installation"]["stage"] == "completed"
        snapshot = call(c, view, "GET", OC + "/versions")
        assert snapshot.status_code == 200
        assert (
            "programs/" not in snapshot.text
            and snapshot.json()["installation"]
            == send("GET", OC + "/versions")["installation"]
        )
        action = snapshot.json()["uninstall"]["action_id"]
        assert (
            call(
                c,
                view,
                "POST",
                OC + "/uninstall",
                {"action_id": action, "path": "/tmp"},
            ).status_code
            == 422
        )
        assert (
            call(c, view, "POST", OC + "/uninstall", {"action_id": action}).status_code
            == 200
        )
        assert not service.get("opencode")
    finally:
        c.close()


def test_host_changed_between_discovery_and_selection(tmp_path, site, monkeypatch):
    send, service, _, _ = site
    exe = native(tmp_path, "bin/opencode" + inventory.EXE)
    monkeypatch.setattr(inventory.paths, "search_dirs", lambda: [exe.parent])
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    candidate = send("POST", HOST + "/check")["candidates"][0]
    exe.chmod(0o700)
    with exe.open("ab") as out:
        out.write(b"different")
    send(
        "PATCH",
        OC + "/program",
        {"candidate_id": candidate["candidate_id"]},
        status=409,
    )
    assert not service.get("opencode")
    assert not list((service.base / "opencode/imports").iterdir())


@pytest.mark.parametrize(
    ("reason", "attempts"),
    [
        ("PROGRAM_TIMEOUT", 1),
        ("SANDBOX_CHECK_FAILED", 1),
        ("PROGRAM_INCOMPATIBLE", 2),
    ],
)
def test_codex_pair_selective_fallback(site, tmp_path, monkeypatch, reason, attempts):
    send, service, samples, _ = site
    new = samples.codex("0.179.0", "2.15.0")
    root = service.base / "codex"
    samples.cache(root, new)
    samples.cache(root, samples.initial[0])
    node = native(tmp_path, "node" + inventory.EXE)
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    tested = []

    async def fetch():
        return samples.signed([new, *samples.initial], revision=2)

    async def check_pair(p):
        assert p.acp and p.acp.is_file() and p.node and p.node.is_file()
        tested.append((p.version, p.acp_version))
        if p.version == "0.179.0":
            if reason == "PROGRAM_TIMEOUT":
                raise TimeoutError
            raise Fault(reason, 503)
        return p.version

    service.probe = check_pair
    monkeypatch.setattr(catalog, "fetch", fetch)
    path = "/connection/codex"
    send("POST", path + "/versions/check", {"trigger": "manual"})
    send("POST", path + "/install", {"target": "cli"})
    result = finish(send, path)["installation"]
    assert result["attempt"] == attempts and result["attempts"][0]["error"] == reason, (
        result
    )
    assert tested == [("0.179.0", "2.15.0"), ("0.178.0", "2.14.1")][:attempts]
    if attempts == 2:
        assert result["stage"] == "completed"
        assert service.get("codex").version == "0.178.0"
    else:
        assert result["stage"] == "failed" and not service.get("codex")


def test_exact_digest_and_platform_qualification(tmp_path, monkeypatch):
    from dataclasses import replace

    from account_programs import Program, approved, qualification, repository
    from account_programs.qualification import LINUX_X64, SIGNED_X64, known_version

    # An independent new report may already qualify these same binaries.
    # Exercise only the historical table and its execution ABI here.
    monkeypatch.setattr(repository, "bundled", dict)
    assert known_version("opencode", "f" * 64) is None
    for h, (version, artifact, runtime, adapter_version, adapter) in [
        *LINUX_X64.items(),
        *SIGNED_X64.items(),
    ]:
        assert known_version(h, artifact) == version
        p = Program(
            h,
            tmp_path / h,
            version=version,
            artifact_digest=artifact,
            node=tmp_path / "node" if runtime else None,
            script=tmp_path / "bin.js" if h == "dsh" else None,
            runtime_digest=runtime,
            acp=tmp_path / "index.js" if adapter else None,
            acp_version=adapter_version,
            adapter_digest=adapter,
        )
        assert not approved(p, "wsl2") and not approved(p, "linux")
        with monkeypatch.context() as old:
            old.setattr(qualification, "SANDBOX_ABI", 1)
            assert approved(p, "wsl2") and approved(p, "linux")
        assert not approved(p, None)
        assert not approved(p, "windows")
        for key, different in [
            ("version", "5.6.7"),
            ("artifact_digest", "a" * 64),
            ("runtime_digest", "b" * 64),
            ("adapter_digest", "c" * 64),
        ]:
            assert not approved(replace(p, **{key: different}), "wsl2")


def test_repair_host_program_keeps_previous_selection_until_verified(
    tmp_path, site, monkeypatch
):
    send, service, samples, _ = site
    exe = native(tmp_path, "bin/opencode" + inventory.EXE)
    original = exe.read_bytes()
    selected = {"path": str(exe)}
    send("PATCH", OC + "/program", selected)
    assert not send("GET", OC + "/versions")["repair"]
    release = samples.initial[1]
    samples.cache(service.base / "opencode", release)
    approve_oc_samples(monkeypatch, release)
    plan = send("GET", OC + "/versions")["repair"]
    assert plan["versions"] == {"opencode": release.program.version}
    assert not plan["reversible"]
    action = {"action_id": plan["action_id"]}
    send("PATCH", OC + "/download-source", {"download_source": "official"})
    send("POST", OC + "/versions/update", action, status=409)
    before = service.get("opencode")
    action = {"action_id": send("GET", OC + "/versions")["repair"]["action_id"]}

    async def reject(p):
        raise Fault("PROGRAM_INCOMPATIBLE", 503)

    service.probe = reject
    send("POST", OC + "/versions/update", action)
    assert finish(send)["installation"]["stage"] == "failed"
    assert service.get("opencode") == before and send("GET", HOST)["path"] == str(exe)
    service.probe = compatible
    send("POST", OC + "/versions/update", action)
    result = finish(send)
    assert result["installation"]["stage"] == "completed"
    assert result["current"]["opencode"]["managed"] and not result["repair"]
    assert not send("GET", HOST)["path"] and exe.read_bytes() == original
    assert service.get("opencode").accepted()


def test_unqualified_managed_upgrade_preserves_approved_program(site, monkeypatch):
    from account_programs import qualification

    send, service, samples, _ = site
    root = service.base / "opencode"
    assert send("GET", OC + "/versions")["readiness"] == "not_selected"
    samples.cache(root, samples.initial[1])
    send("POST", OC + "/install")
    first = finish(send)
    assert first["readiness"] == "unqualified"
    old = service.get("opencode")
    assert old and old.artifact_digest == samples.initial[1].program.entry
    select_test_platform(monkeypatch)
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "test-platform",
        ({"opencode": (old.version, old.artifact_digest, None, None, None)},),
    )
    monkeypatch.setattr(service.auth, "can_enable", lambda h: h == "opencode")
    assert send("GET", OC + "/versions")["readiness"] == "ready"
    new = samples.oc("2.5.2")
    samples.cache(root, new)

    async def fetch():
        return samples.signed([samples.initial[0], new], revision=2)

    monkeypatch.setattr(catalog, "fetch", fetch)
    refresh = send("POST", OC + "/versions/check", {"trigger": "manual"})
    send("POST", OC + "/versions/update", {"action_id": refresh["update"]["action_id"]})
    final = finish(send)
    assert final["installation"]["error"] == "PROGRAM_UNQUALIFIED"
    assert final["readiness"] == "ready"
    assert service.get("opencode") == old and old.executable.is_file()


@pytest.mark.skipif(sys.platform != "linux", reason="Reviewed Linux runtime")
def test_shared_runtime_reuses_verified_legacy_copy(tmp_path, monkeypatch):
    from account_programs import dependency

    programs = tmp_path / "programs"
    cli = native(programs, "codex/dependencies/previous")
    checksum = inventory.digest(cli)
    legacy = cli.rename(cli.with_name(checksum))
    select_test_runtime(monkeypatch, checksum)
    monkeypatch.setattr(inventory, "node", lambda: pytest.fail("unexpected host search"))
    assert dependency.prepare(programs / "dsh", tmp_path)
    copy = dependency.verify(programs / "codex")
    assert copy == programs / "runtimes/node/linux-x64" / checksum / "node"
    assert legacy.exists() and not legacy.samefile(copy)


def test_remote_codex_prepares_reviewed_runtime(site, tmp_path, monkeypatch):
    from account_programs import dependency

    send, service, samples, app = site
    path = "/connection/codex"
    root = service.base / "codex"
    samples.cache(root, samples.initial[0])
    exe = native(tmp_path, "bin/node" + inventory.EXE)
    checksum = inventory.digest(exe)
    from isolation import process

    if sys.platform == "win32":
        monkeypatch.setattr(process, "machine", lambda: "windows")
    select_test_runtime(monkeypatch, checksum, package=samples.initial[0].platform)
    monkeypatch.setattr(inventory, "discover", lambda *_: [])
    monkeypatch.setattr(inventory, "node", lambda *_: exe)
    c, view = remote(app, send)
    try:
        result = call(c, view, "POST", "/admin/harnesses/codex/program/check")
        assert result.json()["runtime_available"]
        remove_sample(exe)
        assert (
            call(c, view, "POST", path + "/install", {"target": "cli"}).status_code
            == 200
        )
        installed = finish(send, path)
        assert installed["installation"]["stage"] == "completed", installed
        p = service.get("codex")
        assert (
            p and p.runtime_digest == checksum and p.node == dependency.location(root)
        )
        p.node.chmod(0o700)
        with p.node.open("ab") as stream:
            stream.write(b"modified")
        assert asyncio.run(service.verify("codex")) is None
        assert not call(c, view, "GET", "/admin/harnesses/codex/program").json()[
            "runtime_available"
        ]
    finally:
        c.close()


def test_program_replacement_at_open_never_becomes_an_import(tmp_path):
    executable = native(tmp_path, "opencode" + inventory.EXE)
    stamp = inventory.stamp(inventory.regular(executable))
    executable.rename(tmp_path / "previous")
    executable.write_bytes(b"changed")
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        inventory.read_file(executable, stamp)
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        inventory.copied(executable, tmp_path / "unpublished", expected=stamp)
    assert not (tmp_path / "unpublished").exists()
    if sys.platform == "linux":
        executable.unlink()
        executable.symlink_to(tmp_path / "previous")
        with pytest.raises(OSError):
            inventory.read_file(executable, stamp)
        with pytest.raises(Fault):
            inventory.digest(executable)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX reviewed-tree verifier")
def test_dsh_revalidation_rereads_file_even_with_equal_metadata(tmp_path):
    import os

    from account_programs.projection import Projection, identity

    target = tmp_path / "lib.mjs"
    target.write_bytes(b"before")
    target.chmod(0o400)
    tree = Projection(tmp_path, True)
    tree.file(target, inventory.regular(target))
    assert tree.matches()
    name, original, checksum = tree.files[0]
    target.chmod(0o600)
    target.write_bytes(b"change")
    target.chmod(0o400)
    # tmpfs can give all of these writes the same ctime tick. Make the
    # metadata mismatch explicit, then restore mtime for the content check.
    atime = target.stat().st_atime_ns
    os.utime(target, ns=(atime, original[-2] - 2_000_000_000))
    assert target.stat().st_mtime_ns != original[-2]
    assert not tree.matches()
    # Simulate an underlying filesystem that returns the same timestamp and
    # inode tuple for two different equal-length contents.
    os.utime(target, ns=(atime, original[-2]))
    current = identity(target.lstat())
    assert current[:-3] == original[:-3] and current[-2:] == original[-2:]
    tree.files[0] = name, current, checksum
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        tree.matches()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX reviewed-tree verifier")
def test_dsh_revalidation_rejects_links_extra_entries_and_unsafe_modes(tmp_path):
    import os

    from account_programs.projection import Projection, identity

    target = tmp_path / "lib.mjs"
    target.write_bytes(b"ok")
    tree = Projection(tmp_path, True)
    with pytest.raises(Fault, match="PROGRAM_PERMISSION"):
        tree.file(target, inventory.regular(target))
    target.chmod(0o400)
    tree.file(target, inventory.regular(target))
    other = tmp_path.parent / (tmp_path.name + ".outside")
    target.rename(other)
    target.symlink_to(other)
    assert not tree.matches()
    target.unlink()
    os.link(other, target)
    assert not tree.matches()
    with pytest.raises(Fault, match="PROGRAM_INCOMPATIBLE"):
        inventory.regular(target)
    target.unlink()
    other.rename(target)
    directory = Projection(tmp_path, True)
    with os.scandir(tmp_path) as entries:
        directory.directory(tmp_path, tmp_path.lstat(), list(entries))
    assert directory.matches()
    (tmp_path / "extra.js").write_bytes(b"new")
    name, _, names = directory.directories[0]
    directory.directories[0] = name, identity(tmp_path.lstat()), names
    assert not directory.matches()
    tmp_path.chmod(0o777)
    try:
        with pytest.raises(Fault, match="PROGRAM_PERMISSION"):
            directory.directory(tmp_path, tmp_path.lstat(), [])
    finally:
        tmp_path.chmod(0o700)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX execution snapshots")
@pytest.mark.parametrize("managed", [False, True])
def test_snapshot_revalidation_cannot_trust_stale_digest(
    tmp_path, site, managed, monkeypatch
):
    import os

    from harness_versions import storage

    send, service, samples, _ = site
    if managed:
        samples.cache(service.base / "opencode", samples.initial[1])
        send("POST", OC + "/install")
        assert finish(send)["installation"]["stage"] == "completed"
    else:
        exe = native(tmp_path, "bin/opencode")
        send("PATCH", OC + "/program", {"path": str(exe)})
    p = service.get("opencode")
    assert p and asyncio.run(service.verify("opencode")) == p
    target = p.executable
    info = target.stat()
    assert not info.st_mode & 0o222
    data = target.read_bytes()
    target.chmod(0o700)
    target.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    target.chmod(0o500)
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
    monkeypatch.setattr(storage, "_hash", lambda *_: p.artifact_digest)
    monkeypatch.setattr(inventory, "_hash", lambda *_: p.artifact_digest)
    assert asyncio.run(service.verify("opencode")) is None
    assert service.get("opencode") is None


async def test_cancel_capture_waits_for_files_and_removes_unpublished_imports(
    tmp_path, monkeypatch
):
    import threading

    from leased_client import accounts

    async with accounts(tmp_path, members=0) as (admin,):
        service = admin.app.state.gateway.programs
        service.probe = compatible
        exe = native(tmp_path, "bin/opencode" + inventory.EXE)
        original = inventory.copied
        entered, release = threading.Event(), threading.Event()

        def copying(*args, **kwargs):
            original(*args, **kwargs)
            entered.set()
            assert release.wait(10)

        monkeypatch.setattr(inventory, "copied", copying)
        task = asyncio.create_task(
            admin.send("PATCH", OC + "/program", {"path": str(exe)})
        )
        imports = service.base / "opencode/imports"
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            assert list(imports.iterdir())
            for _ in range(3):
                task.cancel()
                await asyncio.sleep(0)
            assert not task.done() and "opencode" in service.blocked
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not service.blocked and not list(imports.iterdir())
        assert service.get("opencode") is None and exe.exists()
        assert not service.selection["opencode"].pins
        row = service.auth.store.db.execute(
            "SELECT result FROM audit_events WHERE event='program.select' AND target_id='opencode'"
        ).fetchone()
        assert row and row[0] == "cancelled"


async def test_verify_timeout_cannot_release_before_worker_finishes(
    tmp_path, monkeypatch
):
    import threading

    from leased_client import accounts

    from account_programs import selection

    async with accounts(tmp_path, members=0) as (admin,):
        service = admin.app.state.gateway.programs
        service.probe = compatible
        exe = native(tmp_path, "bin/opencode" + inventory.EXE)
        await admin.request("PATCH", OC + "/program", {"path": str(exe)})
        original = selection.assemble
        entered, release, done = threading.Event(), threading.Event(), threading.Event()

        def assemble(*args):
            entered.set()
            assert release.wait(10)
            result = original(*args)
            done.set()
            return result

        monkeypatch.setattr(selection, "assemble", assemble)
        limits = []

        async def verified():
            async with asyncio.timeout(None) as timer:
                limits.append(timer)
                return await service.verify("opencode")

        task = asyncio.create_task(verified())
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            limits[0].reschedule(asyncio.get_running_loop().time())
            await asyncio.sleep(0.02)
            assert limits[0].expired() and not task.done() and not done.is_set()
        finally:
            release.set()
        with pytest.raises(TimeoutError):
            await task
        assert done.is_set() and service.get("opencode")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux private tree durability")
@pytest.mark.parametrize("failure", [None, "file", "directory"])
def test_grouped_import_syncs_each_descriptor_and_discards_failures(
    tmp_path, monkeypatch, failure
):
    import os
    import stat

    npm = sample_package(tmp_path)
    instance = tmp_path / "isolated"
    root = instance / "programs" / "dsh"
    members = [
        (name, inventory.stamp((npm / name).lstat()))
        for name, _ in inventory.npm_files(npm)
    ]
    monkeypatch.setattr(inventory.projection, "copy_plan", lambda *_: iter(members))
    monkeypatch.setattr(inventory, "batch_limit", lambda: 3)
    files, directories = set(), set()
    order = []
    original = inventory.write_copy

    def writing(*args):
        fd = original(*args)
        order.append("write")
        return fd

    class IO:
        def __getattr__(self, key):
            return getattr(os, key)

        def fsync(self, fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                directories.add(info.st_ino)
                kind = "directory"
            else:
                assert stat.S_ISREG(info.st_mode) and info.st_mode & 0o222 == 0
                files.add(info.st_ino)
                kind = "file"
            order.append(kind)
            if kind == failure:
                raise OSError("synthetic I/O failure")
            os.fsync(fd)

    monkeypatch.setattr(inventory, "write_copy", writing)
    monkeypatch.setattr(inventory, "os", IO())
    monkeypatch.setattr(inventory.host_files, "os", IO())
    args = (root, instance, npm / "lib/bin.js", "dsh", None)
    if failure:
        with pytest.raises(OSError, match="synthetic I/O failure"):
            inventory.capture(*args)
        assert not list((root / "imports").iterdir())
        return
    selected = inventory.capture(*args)
    destination = inventory.destination(root, "dsh", selected)
    assert order[:8] == ["write"] * 3 + ["file"] * 3 + ["write", "file"]
    assert files == {(destination / name).stat().st_ino for name, _ in members}
    assert directories == {
        p.stat().st_ino for p in (root, *root.rglob("*")) if p.is_dir()
    }


def test_expired_selection_does_not_start_a_probe_or_keep_files(
    site, tmp_path, monkeypatch
):
    send, service, _, _ = site
    exe = native(tmp_path, "bin/opencode" + inventory.EXE)
    captured = inventory.capture
    now = service.auth.clock()

    def expire(*args, **kwargs):
        pin = captured(*args, **kwargs)
        monkeypatch.setattr(service.auth, "clock", lambda: now + 901)
        return pin

    async def denied(_):
        pytest.fail("expired selection reached the probe")

    monkeypatch.setattr(inventory, "capture", expire)
    service.probe = denied
    send("PATCH", OC + "/program", {"path": str(exe)}, status=401)
    assert not service.get("opencode") and exe.is_file()
    assert not list((service.base / "opencode/imports").iterdir())


@pytest.mark.parametrize("failure", [None, "dsh", "node"])
def test_runtime_and_application_revalidate_both_pins(monkeypatch, tmp_path, failure):
    from threading import Barrier

    from account_programs import selection
    from account_programs.models import Pin, Selection

    state = Selection(
        pins={"dsh": Pin(path="/app", digest="a" * 64, directory="b" * 32, npm=True)},
        node=Pin(path="/node", digest="c" * 64, directory="d" * 32),
    )
    readers = Barrier(2, timeout=5)
    seen = []

    def check(root, instance, key, pin, catalog):
        assert pin == (state.node if key == "node" else state.pins["dsh"])
        readers.wait()
        seen.append(key)
        if key == failure:
            raise Fault("PROGRAM_CHANGED")
        return root / key

    monkeypatch.setattr(inventory, "validate_pin", check)
    for _ in range(2):
        seen.clear()
        if failure:
            with pytest.raises(Fault, match="PROGRAM_CHANGED"):
                selection.checked_paths(tmp_path, tmp_path, None, "dsh", state)
        else:
            assert selection.checked_paths(tmp_path, tmp_path, None, "dsh", state) == (
                {"dsh": tmp_path / "dsh"},
                tmp_path / "node",
            )
        assert sorted(seen) == ["dsh", "node"]


def test_instance_qualification_requires_confirmation_and_honors_disable(
    site, tmp_path, monkeypatch
):
    """Synthetic runner only. Use real receipts, durable signer, gateway and policy."""
    from uuid import uuid4

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from account_programs import helpers, qualification, version_git, version_sync
    from account_programs.receipts import CASES, SUITE, expected
    from account_programs.workers.binding import Trust
    from account_programs.workers.common import atomic, envelope
    from account_programs.workers.signer import Signer
    from isolation import process
    from private_files import write_private

    send, programs, samples, app = site
    service = programs.acceptance
    release = samples.initial[1]
    if release.platform != "linux-x64":
        pytest.skip("Linux execution ABI")
    monkeypatch.setattr(process, "machine", lambda: "linux")
    monkeypatch.setattr("account_programs.workers.signer.machine", process.machine)
    monkeypatch.setattr(process, "installed", lambda: True)
    samples.cache(programs.base / "opencode", release)
    send("POST", OC + "/install")
    assert finish(send)["readiness"] == "unqualified"
    keys = [Ed25519PrivateKey.generate() for _ in range(2)]
    runner, signer = [key.public_key().public_bytes_raw().hex() for key in keys]
    trust = Trust(
        instance=service.instance,
        runner=runner,
        signer=signer,
    )
    atomic(tmp_path / "state.json", {"head": None, "pending": None})
    authority = Signer(trust, keys[1], tmp_path)

    downloads = []
    copies = []
    monkeypatch.setattr(inventory, "discover", lambda *_: [])

    async def local(role, action, *, progress=None, **fields):
        if role == "signer":
            return await authority.dispatch(dict(action=action, **fields), None)
        if action == "status":
            return {
                "machine": "linux",
                "suite": SUITE,
                "ready": True,
            }
        if action == "latest":
            return {"version": release.program.version}
        assert action == "run"
        if fields.get("local"):
            assert not fields["allow_download"]
            copies.append(fields)
        else:
            assert fields["allow_download"]
            downloads.append(fields)
        if not fields.get("local") and len(downloads) == 1:
            assert progress
            await progress({"downloaded": 4096})
            raise helpers.Rejected("source_unavailable")
        return envelope(
            keys[0],
            {
                "task": fields["task"],
                "nonce": fields["nonce"],
                "suite": SUITE,
                "combo": fields["local"]["combo"]
                if fields.get("local")
                else expected(release, "linux"),
                "release": None if fields.get("local") else release.model_dump(),
                "cleaned": True,
                "created_at": int(service.now),
                "checks": [
                    {"id": case, "state": "passed", "duration_ms": 1} for case in CASES
                ],
            },
        )

    monkeypatch.setattr(service.workers, "call", local)
    root = "/admin/harness-qualifications"
    assert service.trust is None
    service.workers.trust = trust
    assert send("GET", root + "/environment", v2=True)["state"] == "ready"
    assert service.trust == trust

    published = []

    def publish(record, target):
        assert target == "a" * 64
        published.append(record)
        if len(published) == 1:
            raise OSError("offline")

    monkeypatch.setattr(version_git, "publish", publish)

    async def finish_sync():
        if service.version_sync.task:
            await service.version_sync.task

    def post(path, status=202, version=None, **body):
        return send(
            "POST",
            root + path,
            {"request_id": str(uuid4())} | body,
            v2=True,
            status=status,
            version=version,
        )

    def final(path, entry):
        for _ in range(50):
            result = send("GET", root + path + "/" + entry["id"], v2=True)
            if any(i.get("stage") == "needs_choice" for i in result.get("items", [])):
                return result
            if result["state"] not in ("running", "pending", "signing", "committed"):
                return result
            time.sleep(0.01)
        pytest.fail("No terminal status")

    request = {"targets": [{"harness_id": "opencode"}], "request_id": str(uuid4())}
    job = final("/jobs", post("/jobs", **request))
    assert job["items"][0]["stage"] == "passed", (
        job["items"][0]["reason"],
        send("GET", root + "/environment", v2=True),
    )
    assert not downloads and copies[0]["copy_program"] == programs.current["opencode"]
    assert not published and not service.version_sync.config
    first = job["items"][0]["report_id"]
    enrollment = version_sync.Enrollment(
        publisher=version_sync.publisher(runner), destination="a" * 64, since=1
    )
    write_private(service.workers.root / version_sync.CONFIG, enrollment.model_dump())
    assert not version_sync.enrollment(service.workers.root, signer)
    app.state.test_portal.call(service.version_sync.start)
    app.state.test_portal.call(finish_sync)
    assert service.report(first)["repository_status"] == "failed"
    # Restart the publisher. No new acceptance or instance grant is needed.
    service.version_sync = version_sync.VersionSync(service)
    app.state.test_portal.call(service.version_sync.start)
    app.state.test_portal.call(finish_sync)
    assert service.report(first)["repository_status"] == "published"
    assert published[0] == published[1]
    assert post("/jobs", **request)["id"] == job["id"]
    assert (
        final("/jobs", post("/jobs", targets=request["targets"]))["items"][0]["reason"]
        == "in_range"
    )
    assert len(copies) == 1
    wrong = final(
        "/jobs",
        post("/jobs", targets=[{"harness_id": "opencode", "version": "v2.99.1"}]),
    )

    def choose_target(batch, action):
        item = batch["items"][0]
        assert (
            item["reason"] == "missing_target"
            and item["candidates"][0]["cli_version"] == "2.99.1"
        )
        return final(
            "/jobs",
            post(
                "/jobs/" + batch["id"] + "/choose",
                version=batch["revision"],
                action=action,
                item_id=item["id"],
                candidate_id=item["candidate_id"],
            ),
        )

    wrong = choose_target(wrong, "recheck")
    assert not downloads
    wrong = choose_target(wrong, "download")
    first, retry = downloads
    assert retry["nonce"] != first["nonce"] and retry["deadline"] == first["deadline"]
    assert retry["version"] == "2.99.1" and retry["expected"] is None
    assert wrong["items"][0]["reason"] == "file_mismatch"
    manual = final(
        "/jobs",
        post("/jobs", targets=[{"harness_id": "opencode", "version": "2.99.1"}]),
    )
    original = programs.current["opencode"]
    updated = native(tmp_path, "bin/opencode" + inventory.EXE)

    async def reprobe(candidate):
        assert candidate.executable != updated
        return "2.99.1"

    with monkeypatch.context() as manual_update:
        from account_programs.models import Candidate

        manual_update.setattr(programs, "probe", reprobe)
        manual_update.setattr(
            inventory,
            "discover",
            lambda *_: [
                Candidate(
                    candidate_id="1" * 64, component="opencode", path=str(updated)
                )
            ],
        )
        checked = choose_target(manual, "recheck")
        assert checked["items"][0]["stage"] == "passed", checked["items"][0]
        assert copies[-1]["version"] == "2.99.1" and len(downloads) == 2
        assert programs.current["opencode"] is original
    current = final("/jobs", post("/jobs", targets=request["targets"], force=True))
    assert copies[-1]["version"] == release.program.version
    assert copies[-1]["expected"] == job["items"][0]["execution_id"]
    assert current["items"][0]["stage"] == "passed"
    app.state.test_portal.call(finish_sync)
    assert len(published) == 3 and published[-1].cli_version == "2.99.1"
    assert programs.readiness("opencode") == "unqualified"
    report = job["items"][0]["report_id"]

    def read_report():
        return send("GET", root + "/reports/" + report, v2=True)

    # The report survives the former 14-day cleanup even before publication.
    key = job["items"][0]["execution_id"]
    future = service.now + 5 * 365 * 86400
    with monkeypatch.context() as clock:
        clock.setattr(type(service), "now", property(lambda _: future))
        app.state.test_portal.call(service.load_heads)
        assert key in service.tested
        assert "grant" in service.report(report)["actions"]
    match = post("/reports/" + report + "/match", 200)

    def approve(revision, **body):
        preview = post("/previews", 201, **body)
        publication = post(
            "/publications",
            version=revision,
            preview_id=preview["id"],
            preview_digest=preview["digest"],
        )
        assert final("/publications", publication)["state"] == "active"

    approve(
        0,
        action="grant",
        items=[
            {
                "report_id": report,
                "candidate_id": match["candidates"][0]["candidate_id"],
            }
        ],
    )
    assert programs.readiness("opencode") == "ready"
    result = read_report()
    assert result["actions"] == ["submit"] and "expires_at" not in result
    post("/previews", 422, action="renew", deploy=True, items=[{"report_id": report}])
    program = programs.current["opencode"]
    with monkeypatch.context() as clock:
        clock.setattr(type(service), "now", property(lambda _: future))
        app.state.test_portal.call(service.load_heads)
        assert service.decision(program)[1] == ["instance"]
        assert service.report(report)["checks"] == result["checks"]
    with monkeypatch.context() as update:
        update.setattr(qualification, "SANDBOX_ABI", 2)
        app.state.test_portal.call(service.load_heads)
        assert not service.resolver.suspended and key not in service.tested
        assert service.decision(program)[2] == "retest_required"
        history = read_report()
        assert history["reason"] == "retest_required" and not history["actions"]
        post(
            "/previews", 409, action="grant", deploy=True, items=[{"report_id": report}]
        )
    app.state.test_portal.call(service.load_heads)
    approve(1, action="disable", reason="incompatible", items=[{"execution_id": key}])
    assert not service.allows(program)
    assert read_report()["reason"] == "revoked"
    assert service.snapshot().decisions[0].reason == "incompatible"
    # Advance storage maintenance last, since it also expires web sessions.
    app.state.test_portal.call(service.auth.store.prune, future)
    assert service.report(report)["checks"] == result["checks"]


def test_existing_signed_grants_survive_time_but_not_dependency_changes(site):
    from dataclasses import replace

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from account_programs.execution import Resolver, checked, combo, release_program
    from account_programs.receipts import proposal
    from account_programs.workers.common import envelope
    from harness_versions import metadata as md

    _, _, samples, _ = site
    # This historical snapshot is explicitly for Linux, even on a Windows host.
    release = samples.initial[0].model_copy(update={"platform": "linux-x64"})
    program = release_program(release)
    data = combo(program, "linux")
    key = md.digest(data)
    signer = Ed25519PrivateKey.generate()
    public = signer.public_key().public_bytes_raw().hex()
    original = {
        "purpose": "curio.execution",
        "format": 1,
        "scope": "instance",
        "instance_id": "test",
        "issuer": md.digest(public),
        "generation": 1,
        "revision": 1,
        "previous_digest": None,
        "issued_at": 10,
        "expires_at": 100,
        "decisions": [],
        "grants": [
            {
                "execution_id": key,
                "combo": data,
                "evidence_id": "a" * 64,
                "valid_until": 100,
            }
        ],
    }
    old = checked(envelope(signer, original), public, "test", 1000)
    assert old.model_dump() == original
    new = proposal(
        old,
        "test",
        public,
        "disable",
        [{"execution_id": "b" * 64, "reason": "incompatible"}],
        "",
        "linux",
        1000,
    )
    assert new.previous_digest == md.digest(original)
    assert (
        "expires_at" not in new.model_dump()
        and "valid_until" not in new.model_dump()["grants"][0]
    )
    for snapshot in (old, new):
        resolver = Resolver((snapshot,))
        assert "instance" in resolver.resolve(program, "linux", 10**10)[1]
        for field in ("artifact_digest", "runtime_digest", "adapter_digest"):
            changed = replace(program, **{field: "e" * 64})
            assert "instance" not in resolver.resolve(changed, "linux", 10**10)[1]


def test_native_program_shared_only_after_confirmation(tmp_path, site, monkeypatch):
    from dataclasses import replace

    from account_programs import qualification
    from isolation import process
    from personal_connections import native as host_mode

    monkeypatch.setattr(process, "installed", lambda: True)
    if sys.platform == "win32":
        monkeypatch.setattr(process, "machine", lambda: "windows")
    send, service, _, _ = site
    exe = native(tmp_path, "bin/opencode" + inventory.EXE)
    assert not send("GET", "/connection/native")["enabled"]
    assert not service.acceptance.trust
    send("PATCH", OC + "/program", {"path": str(exe)})
    assert send("GET", OC + "/versions")["readiness"] == "ready"
    assert not send("GET", "/connection/native")["enabled"]
    confirmed = service.get("opencode")
    assert confirmed.accepted()
    with monkeypatch.context() as update:
        update.setattr(qualification, "SANDBOX_ABI", 2)
        assert service.acceptance.decision(confirmed)[2] == "retest_required"
    assert not replace(confirmed, fingerprint="0" * 64).accepted()
    assert not replace(confirmed, artifact_digest="0" * 64).accepted()
    send(
        "PATCH",
        "/admin/harnesses/opencode",
        {"enabled": True},
        version=send("GET", "/admin/policy")["revision"],
    )
    assert service.acceptance.decision(service.get("opencode"))[1] == ["native"]
    send("PATCH", "/connection/native", {"enabled": True}, version=1)
    monkeypatch.setattr(host_mode, "scan", lambda *_: ({}, 0))
    remove_sample(exe)
    page = send("POST", OC + "/native/refresh", {}, v2=True)
    assert page["program_changed"] and service.get("opencode") is None


def test_version_interval_tracks_verified_bytes_and_current_requirements(
    site, monkeypatch
):
    from dataclasses import replace

    from account_programs import qualification
    from account_programs.execution import combo, release_program
    from isolation import process

    _, service, samples, _ = site
    monkeypatch.setattr(process, "machine", lambda: "wsl2")
    release = samples.oc("2.5.2")
    monkeypatch.setattr(catalog.Catalog, "match", lambda self, h: [release])
    ledger = service.acceptance
    center = release_program(release)
    assert ledger.decision(center)[1] == ["range"]
    assert not ledger.allows(replace(center, artifact_digest="1" * 64))
    assert not ledger.allows(replace(center, version="2.5.0"))
    assert not ledger.allows(replace(center, version="spring"))
    later = release_program(samples.oc("2.9.0"))
    monkeypatch.setattr(catalog.Catalog, "match", lambda self, h: [samples.oc("2.9.0")])
    assert not ledger.allows(later)
    point = combo(replace(later, version="2.10.0"), "wsl2")
    ledger.remember(point)
    assert ledger.decision(later)[1] == ["range"]
    monkeypatch.setattr(qualification, "SANDBOX_ABI", 2)
    assert not ledger.allows(later)


async def test_official_version_targets_are_owned_by_each_plugin():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from account_programs.acceptance_routes import Target
    from harness_plugins.registry import BUILTINS
    from harness_versions.files import Artifact

    for h in BUILTINS.ids:
        spec = BUILTINS.require(h)
        plugin = spec.release.acceptance
        assert plugin
        with pytest.raises(ValueError):
            Target(harness_id=h, version="../latest")
        version = "0.3.0rc2" if h == "dsh" else "v1.6.1"
        target = Target(
            harness_id=h,
            version=version,
            adapter_version="2.14.1" if spec.program.paired else None,
        )
        api = SimpleNamespace()
        source = SimpleNamespace(
            spec=spec, platform="linux-x64", client=None, registry=api
        )
        if h == "dsh":
            api.dsh_package = AsyncMock(
                return_value=SimpleNamespace(version="0.3.0-rc.2")
            )
        url = ""
        if h == "antigravity":
            name = "agy_cli_linux_x64.tar.gz"
            url = f"https://github.com/google-antigravity/antigravity-cli/releases/download/1.6.1/{name}"
            api.metadata = AsyncMock(
                return_value={
                    "tag_name": "1.6.1",
                    "draft": False,
                    "prerelease": False,
                    "assets": [
                        {
                            "name": name,
                            "state": "uploaded",
                            "size": 123,
                            "digest": "sha256:" + "0" * 64,
                            "browser_download_url": url,
                        }
                    ],
                }
            )
        versions, package = await plugin.resolve(
            source, target.version, target.adapter_version
        )
        assert versions[spec.program.entry] == target.version
        if spec.program.paired:
            assert versions["adapter"] == "2.14.1"
        if h == "dsh":
            api.dsh_package.assert_awaited_once_with(None, "linux-x64", "0.3.0rc2")
            rc, final = plugin.order(version), plugin.order("0.3.0")
            assert rc and final and rc == plugin.order("0.3.0-rc.2") and rc < final
        if h == "antigravity":
            assert (
                Artifact(spec.program.entry, package, "linux-x64").url("official")
                == url
            )


async def test_joint_acceptance_rechecks_runtime_before_reusing_report(
    site, tmp_path, monkeypatch
):
    from account_programs import acceptance_parts, qualification
    from account_programs.acceptance_parts import Local, Plan
    from harness_plugins.registry import BUILTINS

    _, programs, _, _ = site
    spec = BUILTINS.require("codex")
    cli, binary, runtime, adapter, script = qualification.LINUX_X64["codex"]
    parts = {
        "cli": Local(cli, tmp_path / "app", binary),
        "adapter": Local(adapter, tmp_path / "bridge", script),
    }
    plan = Plan({k: v.version for k, v in parts.items()}, parts)
    monkeypatch.setattr(acceptance_parts, "machine", lambda: "linux")
    monkeypatch.setattr(inventory, "node", lambda: tmp_path / "node")
    monkeypatch.setattr(inventory, "digest", lambda _: runtime)
    assert await plan.tested(programs.acceptance, spec)
    monkeypatch.setattr(inventory, "digest", lambda _: "f" * 64)
    assert not await plan.tested(programs.acceptance, spec)


def test_component_acceptance_reuses_sibling_and_binds_consent(
    site, tmp_path, monkeypatch
):
    from uuid import uuid4

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from account_programs import acceptance_parts
    from account_programs.receipts import CASES, SUITE, expected
    from account_programs.workers.binding import Trust
    from account_programs.workers.common import envelope
    from isolation import process

    send, programs, samples, _ = site
    initial = samples.initial[0]
    if initial.platform != "linux-x64":
        pytest.skip("Linux execution ABI")
    monkeypatch.setattr(process, "machine", lambda: "linux")
    monkeypatch.setattr(process, "installed", lambda: True)
    node = native(tmp_path, "bin/node")
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    monkeypatch.setattr(acceptance_parts, "locations", lambda *_: [])
    samples.cache(programs.base / "codex", initial)
    send("POST", "/connection/codex/install", {"target": "cli"})
    finish(send, "/connection/codex")
    current = programs.current["codex"]
    service = programs.acceptance
    runner = Ed25519PrivateKey.generate()
    service.workers.trust = Trust(
        instance=service.instance,
        runner=runner.public_key().public_bytes_raw().hex(),
        signer="1" * 64,
    )
    versions = {"cli": "0.182.0", "adapter": "2.17.0"}
    checks, runs = [], []

    async def call(role, action, **fields):
        if action == "status":
            return {
                "machine": "linux",
                "suite": SUITE,
                "ready": True,
            }
        if action == "latest":
            key = fields["component_id"]
            checks.append(key)
            return {"component_id": key, "version": versions[key]}
        assert action == "run"
        runs.append(fields)
        targets = fields["parts"]["versions"]
        pair = samples.codex(targets["cli"], targets["adapter"])
        return envelope(
            runner,
            {
                "task": fields["task"],
                "nonce": fields["nonce"],
                "suite": SUITE,
                "combo": expected(pair, "linux"),
                "release": None,
                "downloaded": fields["parts"]["download"],
                "cleaned": True,
                "created_at": int(service.now),
                "checks": [
                    {"id": c, "state": "passed", "duration_ms": 1} for c in CASES
                ],
            },
        )

    monkeypatch.setattr(service.workers, "call", call)
    root = "/admin/harness-qualifications"

    def post(path, data, rev=None):
        return send(
            "POST",
            root + path,
            {"request_id": str(uuid4()), **data},
            v2=True,
            status=202,
            version=rev,
        )

    def settle(job):
        for _ in range(80):
            job = send("GET", root + "/jobs/" + job["id"], v2=True)
            if job["items"][0]["stage"] == "needs_choice" or job["state"] != "running":
                return job
            time.sleep(0.01)
        pytest.fail("unfinished component acceptance")

    def choose(job, action):
        item = job["items"][0]
        return settle(
            post(
                "/jobs/" + job["id"] + "/choose",
                {
                    "item_id": item["id"],
                    "candidate_id": item["candidate_id"],
                    "action": action,
                },
                job["revision"],
            )
        )

    def parts():
        q = send("GET", "/connection/codex/versions", v2=True)["qualification"]
        return {c["id"]: c for c in q["components"]}

    listed = parts()
    assert set(listed) == {"cli", "adapter"}
    assert listed["cli"]["current_version"] == current.version
    assert listed["adapter"]["current_version"] == current.acp_version
    check = send(
        "POST",
        root + "/components/check",
        {"harness_id": "codex", "component_id": "adapter"},
        v2=True,
    )
    assert (
        check["local_version"] == current.acp_version
        and check["latest_version"] == versions["adapter"]
    )
    assert check["update_available"] and checks == ["adapter"] and not runs
    send(
        "POST",
        root + "/components/check",
        {"harness_id": "codex", "component_id": "node"},
        v2=True,
        status=422,
    )

    for key, sibling in (("adapter", "cli"), ("cli", "adapter")):
        task = post(
            "/jobs",
            {"targets": [{"harness_id": "codex", "versions": {key: versions[key]}}]},
        )
        pending = settle(task)
        candidate = pending["items"][0]["candidates"][0]
        assert [p["name"] for p in candidate["components"] if p["download"]] == [key]
        before = len(runs)
        pending = choose(pending, "recheck")
        assert len(runs) == before
        result = choose(pending, "download")
        assert result["items"][0]["stage"] == "passed", result["items"][0]
        run = runs[-1]
        assert run["allow_download"] and run["parts"]["download"] == [key]
        assert list(run["copy_files"]) == [sibling]
        assert run["parts"]["versions"][sibling] == listed[sibling]["current_version"]
        assert programs.current["codex"] is current
    assert checks == ["adapter"]
    assert {k: c["max_version"] for k, c in parts().items()} == versions
    # Both endpoints are known, but they have never been run together.
    target = samples.codex(versions["cli"], versions["adapter"])
    from account_programs.execution import release_program

    assert not service.allows(release_program(target))
    both = settle(
        post("/jobs", {"targets": [{"harness_id": "codex", "versions": versions}]})
    )
    assert both["items"][0]["stage"] == "needs_choice"
    assert len(runs) == 2
    post("/jobs/" + both["id"] + "/cancel", {}, both["revision"])


@pytest.mark.parametrize("missing", ["cli", "adapter"])
async def test_runner_only_retrieves_missing_component(tmp_path, monkeypatch, missing):
    from scripts.harness import registry

    from account_programs.workers import runner

    samples = Samples(monkeypatch, tmp_path)
    release = samples.initial[0]
    if release.platform != "linux-x64":
        pytest.skip("Linux execution ABI")
    packages = release.components()
    local = "cli" if missing == "adapter" else "adapter"
    node = native(tmp_path, "node-test")
    monkeypatch.setattr(inventory, "node", lambda: node)
    select_test_runtime(monkeypatch, inventory.digest(node))
    monkeypatch.setattr(runner, "machine", lambda: "linux")
    selected = tmp_path / ("codex" if local == "cli" else "index.js")
    selected.write_bytes(f"{local} {packages[local].version}".encode())
    selected.chmod(0o500)
    parts = {
        "local": {local: packages[local].entry},
        "versions": {k: p.version for k, p in packages.items()},
        "download": [missing],
    }
    msg = {
        "harness": "codex",
        "parts": parts,
        "confirmed": True,
        "allow_download": True,
    }
    calls = []

    async def package(client, key, platform, version):
        assert key == missing and version == packages[missing].version
        return packages[key]

    async def fetch(client, folder, item, **kwargs):
        calls.append(item.target)
        archive = folder / "download.tgz"
        archive.write_bytes(samples.data[item.key])
        return archive

    monkeypatch.setattr(registry, "npm", package)
    monkeypatch.setattr(registry, "retrieve", fetch)
    with pytest.raises(ValueError):
        await runner.receive_parts(dict(msg, allow_download=False), tmp_path, None)
    data = await runner.assemble_parts(msg, tmp_path, {local: selected})
    assert calls == [missing]
    assert {
        c["name"]: c["sha256"]
        for c in data["combo"]["components"]
        if c["name"] in packages
    } == {k: p.entry for k, p in packages.items()}


@pytest.mark.skipif(sys.platform != "linux", reason="Linux worker IPC")
def test_acceptance_workers_start_on_demand_restart_and_stop(tmp_path, monkeypatch):
    import os
    from uuid import uuid4

    from account_programs.workers import binding
    from harness_versions import metadata as md
    from isolation import process

    if not process.machine():
        pytest.skip("unsupported platform")
    with program_site(tmp_path, monkeypatch) as (send, programs, _, app):
        api = "/admin/harness-qualifications/environment"
        service = programs.acceptance
        workers = service.workers
        assert not workers.root.exists()
        result = send("GET", api, v2=True)
        assert "signer" not in result["missing"]
        assert (result["state"] == "ready") == process.installed(), result
        trust = service.trust
        assert trust and trust.instance == service.instance
        runner = workers.children["runner"].child
        signer = workers.children["signer"].child
        assert runner and signer and len({runner.pid, signer.pid, os.getpid()}) == 3

        async def interrupt_signing():
            operation = str(uuid4())
            snapshot = await workers.call(
                "signer",
                "prepare",
                operation=operation,
                decision="disable",
                changes=[{"execution_id": "f" * 64, "reason": "security"}],
                issued=int(time.time()),
                base=0,
            )
            assert snapshot["signed"]["revision"] == 1
            signer.kill()
            await signer.wait()
            status, second = await asyncio.gather(
                workers.call("signer", "status"), workers.call("signer", "status")
            )
            assert status == second and status["pending"] == operation
            await service.load_heads()
            assert not service.resolver.suspended
            status = await workers.call("signer", "status")
            assert status["pending"] is None and status["digest"] is None

        app.state.test_portal.call(interrupt_signing)
        replacement = workers.children["signer"].child
        assert replacement and replacement.pid != signer.pid
        assert workers.children["runner"].child is runner
    assert runner.returncode == replacement.returncode == 0
    assert binding.create(workers.root, trust.instance) == trust
    with pytest.raises(ValueError, match="identity"):
        binding.load(workers.root, str(uuid4()))
    assert not md.strict_json((workers.root / "signer/state.json").read_bytes())["head"]


@pytest.mark.parametrize("h", ["antigravity", "codex", "opencode", "dsh"])
def test_install_latest_only_selected_harness(site, monkeypatch, h):
    from test_antigravity_versions import release as agy
    from test_dsh_versions import release as dsh

    from account_programs import dependency
    from harness_versions import metadata as md
    from harness_versions import upstream

    send, service, samples, _ = site
    prefix = "/connection/" + h
    root = service.base / h
    if h == "antigravity":
        release = agy(samples, "1.6.7")
        md.ANTIGRAVITY.write_bytes(samples.signed([release], antigravity=True))
        service.catalog[h] = catalog.Catalog(service.base, antigravity=True)
        monkeypatch.setattr("antigravity_cli.programs.entries", list)
        monkeypatch.setattr("antigravity_cli.desktop.detected", lambda: True)
        assert send("GET", "/admin/harnesses/antigravity/program")["desktop_only"]
    elif h == "dsh":
        if md.system() not in md.WHEEL_TAGS:
            pytest.skip("no wheel")
        release = dsh(samples, "0.3.0-rc.2")
        md.EMBEDDED.with_name("dsh.json").write_bytes(
            samples.signed([release], dsh=True)
        )
        service.catalog[h] = catalog.Catalog(service.base, dsh=True)
    elif h == "opencode":
        release = samples.oc("2.7.0")
    else:
        release = samples.codex("0.180.0")
        # The fixture adapter is the one shipped in the signed test catalog.
        samples.cache(root, samples.initial[0])
        monkeypatch.setattr(dependency, "ensure", lambda *_: True)
        monkeypatch.setattr(dependency, "verify", lambda *_: Path(sys.executable))
    samples.cache(root, release)
    requested = []

    async def resolve(client, key, platform):
        requested.append(key)
        return release.program.model_copy(update={"entry": "0" * 64})

    async def different_version(program):
        assert program.executable.is_file()
        return "0.0.1-beta"

    service.probe = different_version
    monkeypatch.setattr(upstream, "primary", resolve)
    assert send("GET", prefix + "/versions")["latest_install"]
    send("POST", prefix + "/install", {"channel": "latest", "url": "x"}, status=422)
    send("POST", prefix + "/install", {"channel": "latest"})
    view = finish(send, prefix)
    assert view["installation"]["stage"] == "completed", view["installation"]
    assert requested == [next(iter(release.components()))]
    program = service.get(h)
    assert program.version == release.program.version
    assert asyncio.run(service.verify(h)) == program
    if h == "antigravity":
        assert not send("GET", "/admin/harnesses/antigravity/program").get(
            "desktop_only"
        )
    if h == "codex":
        assert program.acp_version == samples.initial[0].adapter.version
    send("POST", prefix + "/uninstall", {"action_id": view["uninstall"]["action_id"]})
    assert not program.executable.exists()


def test_latest_failed_start_keeps_existing_selection(site, monkeypatch):
    from harness_versions import upstream

    send, service, samples, _ = site
    root = service.base / "opencode"
    samples.cache(root, samples.initial[1])
    send("POST", OC + "/install")
    assert finish(send)["installation"]["stage"] == "completed"
    before = service.get("opencode")
    release = samples.oc("2.7.0")
    samples.cache(root, release)

    async def resolve(*args):
        return release.program

    async def failed_start(program):
        raise Fault("PROGRAM_INCOMPATIBLE", 503)

    monkeypatch.setattr(upstream, "primary", resolve)
    service.probe = failed_start
    send("POST", OC + "/install", {"channel": "latest"})
    result = finish(send)
    assert result["installation"]["error"] == "PROGRAM_INCOMPATIBLE"
    assert service.get("opencode") is before and before.executable.is_file()
    assert list((root / "releases").iterdir()) == [before.executable.parent]


async def test_managed_agy_accepts_changed_output_and_acp_version(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from account_programs import Program
    from isolation import antigravity, probe

    program = Program("antigravity", tmp_path / "agy", source="managed", version="1.6.7")
    plan = SimpleNamespace(command=[])
    monkeypatch.setattr(probe, "image", lambda _: plan)
    monkeypatch.setattr(antigravity, "image", lambda _: plan)
    monkeypatch.setattr(probe.Process, "output", AsyncMock(return_value=b"new format!"))
    reply = {
        "agentInfo": {"name": "Antigravity ACP Server", "version": "1.6.6"},
        "authMethods": [{"id": "oauth-personal"}],
    }
    monkeypatch.setattr(antigravity, "initialize_acp", AsyncMock(return_value=reply))
    assert await probe.inspect_program(program) == "1.6.7"
    reply["agentInfo"]["name"] = "unknown"
    with pytest.raises(Fault, match="PROGRAM_INCOMPATIBLE"):
        await probe.inspect_program(program)
