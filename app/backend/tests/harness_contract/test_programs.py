"""HP-09/10. Exercise the account gateway with tiny signed, non-executable fixtures."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

from account_client import call
from test_account_programs import finish, native, remote, select_test_platform
from test_account_programs import site as site  # noqa: PLC0414 - re-export pytest fixture
from test_antigravity_versions import release as google
from test_dsh_versions import release as wheel

from account_programs import dependency, inventory, qualification
from harness_plugins.registry import BUILTINS
from harness_versions import catalog, layout
from harness_versions import metadata as md


def pair(samples, spec):
    originals = {
        "npm_pair": lambda: (samples.codex(), samples.codex("0.179.0", "2.15.0")),
        "github_cli": lambda: (samples.oc(), samples.oc("2.6.0")),
        "google_cli": lambda: (google(samples, "1.6.0"), google(samples, "1.6.1")),
        "wheel": lambda: (wheel(samples, "0.3.0-rc.2"), wheel(samples, "0.3.0-rc.3")),
    }[spec.release.profile]()
    return [
        md.Release.model_validate({**r.model_dump(), "harness": spec.id})
        for r in originals
    ]


def test_hp09_no_approved_package(harness_spec, site, monkeypatch, tmp_path):
    h = harness_spec.id
    send, service, _, app = site
    path = f"/connection/{h}"
    if h not in BUILTINS.ids:
        assert h not in service.catalog
        send("GET", path + "/versions", status=404)
        return
    host = f"/admin/harnesses/{h}/program"
    monkeypatch.setattr(dependency, "prepare", lambda *_: False)
    monkeypatch.setattr(service.catalog[h], "error", "VERSION_UNSUPPORTED")
    summary = send("GET", path + "/versions")
    assert (
        summary["install"] is None
        and summary["install_reason"] == "no_approved_package"
    )
    assert {r["id"] for r in summary["components"]} >= {
        c.id for c in harness_spec.components if c.bundled
    }
    assert all(
        r["source"] == "missing" and r["version"] is None for r in summary["components"]
    )
    if harness_spec.program.paired:
        send("POST", path + "/install", {"version": "latest"}, status=422)
        send("PATCH", path + "/program", {"path": "", "enabled": True}, status=422)
    send("POST", path + "/install", {}, status=503, v2=True)
    assert not service.tasks and not service.current
    with monkeypatch.context() as isolated:
        isolated.setattr(inventory, "discover", lambda *_: [])
        assert send("POST", host + "/check")["candidates"] == []
    assert not service.get(h)
    # Either administrator entry may select the same service-side program.
    layout = harness_spec.program
    name = layout.binary_name or h
    exe = native(tmp_path, "bin/" + name + inventory.EXE)
    monkeypatch.setattr(inventory.paths, "search_dirs", lambda: [exe.parent])
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    if layout.sdk:
        from test_workbuddy_code_cn import package

        from harness_plugins.workbuddy_code_cn import desktop

        exe = package(tmp_path / "ide")
        monkeypatch.setattr(desktop, "installed", lambda: (exe,))
        monkeypatch.setattr(desktop, "verify_source", lambda p: None)
        node = native(tmp_path, "node" + inventory.EXE)
        monkeypatch.setattr(inventory, "node", lambda *_: node)
    if layout.paired:
        native(tmp_path, "bin/codex-acp" + inventory.EXE)
        monkeypatch.setattr(inventory.discovery, "cli_locations", lambda: [exe])
        monkeypatch.setattr(inventory.discovery, "LEGACY", tmp_path / "none")
        monkeypatch.setattr(inventory.discovery, "EXPERIMENT", tmp_path / "none")
    for component in reversed([c.id for c in layout.components if c.bundled]):
        candidates = send("POST", host + "/check")["candidates"]
        chosen = next(c for c in candidates if c["component"] == component)
        body = {"candidate_id": chosen["candidate_id"]}
        send("PATCH", path + "/program", body, v2=True)
    selected = service.get(h)
    assert selected and selected.executable != exe
    select_test_platform(monkeypatch, "synthetic")
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "synthetic",
        (
            {
                h: (
                    selected.version,
                    selected.artifact_digest,
                    selected.runtime_digest,
                    selected.acp_version,
                    selected.adapter_digest,
                )
            },
        ),
    )
    assert qualification.qualified_here(selected)
    state = send("GET", path + "/versions")
    assert state["install"] is None and state["install_reason"] == "no_approved_package"
    assert state["current"][layout.entry]["version"] == selected.version
    client, view = remote(app, send)
    try:
        checked = call(client, view, "POST", host + "/check")
        assert checked.status_code == 200
        assert checked.json()["path"] == str(exe)
        response = call(client, view, "GET", path + "/versions")
        assert response.status_code == 200
        assert str(exe) not in response.text
        assert response.json()["current"][layout.entry]["version"] == selected.version
        assert (
            call(
                client, view, "PATCH", path + "/program", {"path": str(exe)}
            ).status_code
            == 200
        )
        assert call(client, view, "GET", "/admin/network").status_code == 403
    finally:
        client.close()
    send("PATCH", path + "/program", {"path": ""}, v2=True)
    assert not service.get(h) and exe.is_file() and not selected.executable.exists()


def test_hp10_atomic_maintenance(harness_spec, site, tmp_path, monkeypatch):
    h = harness_spec.id
    send, service, samples, _ = site
    path = f"/connection/{h}"
    if h not in BUILTINS.ids:
        assert h not in service.selection
        send("POST", path + "/install", {}, status=404)
        return
    monkeypatch.setattr(md, "system", lambda: "linux-x64")
    monkeypatch.setattr(catalog, "wheel_supported", lambda _: True)
    node = native(tmp_path, "node" + inventory.EXE)
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    if harness_spec.program.sdk:
        from test_workbuddy_code_cn import package

        from harness_plugins.workbuddy_code_cn import desktop

        manifest = package(tmp_path / "ide")
        monkeypatch.setattr(desktop, "verify_source", lambda p: None)
        monkeypatch.setattr(dependency, "prepare", lambda *_: False)
        send("PATCH", path + "/program", {"path": str(manifest)}, v2=True)
        active = service.get(h)
        assert active and active.script
        send("PATCH", path + "/program", {"path": str(node)}, status=422, v2=True)
        assert service.get(h) is active and active.script.is_file()
        return
    old, new = pair(samples, harness_spec)
    key = harness_spec.release.catalog_id
    opts = {
        "antigravity": harness_spec.release.format == 2,
        "dsh": harness_spec.release.format == 3,
    }
    layout.catalog_path(key).write_bytes(samples.signed([old], **opts))
    service.catalog[h] = catalog.Catalog(service.base, release=harness_spec.release)
    for r in (old, new):
        samples.cache(service.base / h, r)
    send("POST", path + "/install", {}, v2=True)
    first = finish(send, path)
    assert first["installation"]["stage"] == "completed", first
    before = service.get(h)
    assert before and before.version == old.program.version
    assert not qualification.qualified_here(before)
    # Temporary test-only admission, matching every dependency and entry digest.
    select_test_platform(monkeypatch, "synthetic")
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "synthetic",
        tuple(
            {
                h: qualification.WheelPin.from_package(r.program)
                if r.program.wheel
                else (
                    r.program.version,
                    r.program.entry,
                    before.runtime_digest,
                    r.adapter.version if r.adapter else None,
                    r.adapter.entry if r.adapter else None,
                )
            }
            for r in (old, new)
        ),
    )
    monkeypatch.setattr(
        catalog,
        "fetch",
        AsyncMock(return_value=samples.signed([new, old], revision=2, **opts)),
    )
    state = send("POST", path + "/versions/check", {"trigger": "manual"})
    update = {"action_id": state["update"]["action_id"]}
    with monkeypatch.context() as m:
        m.setattr(service, "busy", lambda target: target == h)
        assert send("GET", path + "/versions")["install_reason"] == "busy"
        send("POST", path + "/versions/update", update, status=409)
    assert service.get(h) == before
    # Signed files without execution admission must never displace a qualified set.
    allowed = qualification.QUALIFIED["synthetic"]
    with monkeypatch.context() as m:
        m.setitem(qualification.QUALIFIED, "synthetic", allowed[:1])
        blocked = AsyncMock()
        m.setattr(service, "probe", blocked)
        send("POST", path + "/versions/update", update)
        refused = finish(send, path)
        assert refused["installation"]["error"] == "PROGRAM_UNQUALIFIED"
        assert service.get(h) == before and before.executable.is_file()
        blocked.assert_not_awaited()
    samples.cache(service.base / h, new)
    send("POST", path + "/versions/update", update)
    changed = finish(send, path)
    assert changed["installation"]["stage"] == "completed", changed
    assert service.get(h).version == new.program.version
    with monkeypatch.context() as m:
        m.setitem(qualification.QUALIFIED, "synthetic", allowed[1:])
        blocked = AsyncMock()
        m.setattr(service, "probe", blocked)
        send(
            "POST",
            path + "/versions/rollback",
            {"action_id": changed["rollback"]["action_id"]},
        )
        refused = finish(send, path)
        assert refused["installation"]["error"] == "PROGRAM_UNQUALIFIED"
        assert service.get(h).version == new.program.version
        blocked.assert_not_awaited()
    send(
        "POST",
        path + "/versions/rollback",
        {"action_id": changed["rollback"]["action_id"]},
    )
    last = finish(send, path)
    assert service.get(h) == before
    sentinel = service.base / h / "releases" / "unknown"
    sentinel.write_bytes(b"unchanged")
    send("POST", path + "/uninstall", {"action_id": last["uninstall"]["action_id"]})
    assert not service.get(h) and sentinel.read_bytes() == b"unchanged"
    assert node.is_file()


def test_hp12_temporary_release(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("run_maintenance.py")),
            str(tmp_path),
        ],
        env=env,
        timeout=60,
        check=True,
    )


async def test_hp11_candidate_archive_rehearsal(harness_spec, tmp_path, monkeypatch):
    from harness_exercise import test_managed_roundtrip
    from version_samples import Samples

    monkeypatch.setattr(md, "system", lambda: "linux-x64")
    monkeypatch.setattr(catalog, "wheel_supported", lambda _: True)
    samples = Samples(monkeypatch, tmp_path)
    if harness_spec.id not in BUILTINS.ids or harness_spec.program.sdk:
        assert not catalog.Catalog(tmp_path, release=harness_spec.release).match(
            harness_spec.id
        )
        return
    old, new = pair(samples, harness_spec)
    directory = tmp_path / "artifacts"
    directory.mkdir()
    monkeypatch.setenv("CURIO_CANDIDATE", str(directory))
    for digest, data in samples.data.items():
        (directory / (digest + ".official")).write_bytes(data)
    (directory / "candidate.json").write_text(new.model_dump_json())
    for label in ("first", "upgrade"):
        if label == "upgrade":
            (directory / "current.json").write_text(old.model_dump_json())
        instance = tmp_path / label
        instance.mkdir()
        with monkeypatch.context() as local:
            await test_managed_roundtrip(instance, local)
