"""AC-46. Isolated host fixtures with a signed catalog, no host login or downloads."""

import asyncio
import sys

import pytest
from account_client import application, browser, call, initialize
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_account_programs import (
    SECRET,
    code_mode_host,
    compatible,
    native,
    sample_package,
    select_test_runtime,
)
from version_samples import Samples

from account_programs import helpers, inventory, qualification, repository, version_git
from account_programs.inventory import locations as original_locations
from account_programs.receipts import CASES, SUITE
from account_programs.workers.binding import Trust
from account_programs.workers.common import atomic, envelope
from account_programs.workers.signer import Signer
from db import Settings
from isolation import process
from personal_credentials import Vault

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux execution profiles"
)


@pytest.fixture(autouse=True)
def checkout(monkeypatch, tmp_path):
    root = tmp_path / "checkout"
    path = root / version_git.MANIFEST
    path.parent.mkdir(parents=True)
    path.write_bytes(repository.PATH.read_bytes())
    monkeypatch.setattr(version_git, "CHECKOUT", root)
    monkeypatch.setattr(repository, "PATH", path)
    repository.bundled.cache_clear()
    try:
        yield root
    finally:
        repository.bundled.cache_clear()


@pytest.fixture
def auto_site(monkeypatch, tmp_path, legacy_program_evidence):
    samples = Samples(monkeypatch, tmp_path)
    monkeypatch.setattr(process, "machine", lambda: "linux")
    monkeypatch.setattr("account_programs.workers.signer.machine", process.machine)
    monkeypatch.setattr(process, "installed", lambda: True)
    monkeypatch.setattr("personal_connections.native.scan", lambda *_: ({}, 0))
    monkeypatch.setattr(inventory, "locations", lambda _h: ())
    app = application(
        tmp_path,
        settings=Settings(data=tmp_path / "state", provider="registered"),
    )
    programs = app.state.gateway.programs
    programs.probe = compatible
    with browser(app) as client:

        def settle():
            async def wait():
                await asyncio.wait_for(
                    asyncio.gather(*programs.automatic.work.values()), 10
                )

            assert client.portal
            client.portal.call(wait)

        yield programs, client, samples, settle


def setup_codex(auto_site, tmp_path, monkeypatch, path, existing_adapter):
    programs, client, samples, settle = auto_site
    h = "codex"
    other = native(tmp_path, "second/codex")
    node = native(tmp_path, "tools/node")
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    sha = inventory.digest(node)
    select_test_runtime(monkeypatch, sha)
    monkeypatch.setattr(
        inventory,
        "locations",
        lambda name: [("cli", path), ("cli", other)] if name == h else (),
    )
    release = samples.initial[0]
    if existing_adapter:
        adapter = tmp_path / "existing/index.js"
        adapter.parent.mkdir()
        adapter.write_bytes(b"adapter 2.14.1")
        programs.selection[h].pins["adapter"] = inventory.capture(
            programs.base / h, programs.instance, adapter, "adapter", programs.catalog[h]
        )
    else:
        samples.cache(programs.base / h, release)
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "linux",
        (
            {
                h: (
                    "9.0.1",
                    inventory.digest(path),
                    sha,
                    release.adapter.version,
                    release.adapter.entry,
                )
            },
        ),
    )
    view = initialize(client, SECRET)
    settle()
    p = programs.get(h)
    assert p and p.accepted() and p.acp.read_bytes() == b"adapter 2.14.1"
    assert programs.selection[h].pins["cli"].path == str(path)
    if existing_adapter:
        assert programs.selection[h].pins["adapter"].path == str(adapter)
    return view


def test_codex_personal_chat_reuses_prepared_host(auto_site, tmp_path, monkeypatch):
    from test_personal_chat import scenario

    from db import Fault
    from development import personal
    from isolation.driver import Driver

    programs, client, _, _ = auto_site
    cli = native(tmp_path, "first/codex")
    source = code_mode_host(cli.parent)
    setup_codex(auto_site, tmp_path, monkeypatch, cli, False)
    program = programs.get("codex")
    target = program.executable.with_name(source.name)
    assert target.read_bytes() == source.read_bytes()
    original = target.stat()
    ctx, secret, turn, _, stream = scenario("codex", program)
    driver = Driver(None, programs)
    driver.qualified = True

    async def answer(ctx, secret, current):
        assert target.stat().st_ino == original.st_ino
        assert target.stat().st_mtime_ns == original.st_mtime_ns
        current.delta("ready")

    monkeypatch.setattr(personal, "generate", answer)
    client.portal.call(driver.verify_program, ctx)
    client.portal.call(driver.generate, ctx, secret, turn)
    assert stream == ["ready"]

    source.unlink()
    code_mode_host(cli.parent, b"changed")
    with pytest.raises(Fault, match="PROGRAM_CHANGED"):
        client.portal.call(driver.generate, ctx, secret, turn)
    client.portal.call(driver.verify_program, ctx)


def test_codex_desktop_move_keeps_active_program(auto_site, tmp_path, monkeypatch):
    from codex_programs import discovery
    from harness_plugins.codex import releases

    programs, client, _, settle = auto_site
    h = "codex"
    old = tmp_path / "first" / "Codex"
    moved = tmp_path / "second" / "Codex"
    path = native(old, "resources/codex")
    view = setup_codex(auto_site, tmp_path, monkeypatch, path, False)
    program = programs.get(h)
    before = programs.selection[h].model_dump_json()

    # Simulate the Store registry on Linux. Use the actual verification path
    # taken by a quota read when switching Harness.
    old.rename(moved)
    monkeypatch.setattr(discovery, "store_package", lambda path: path.parents[1])
    monkeypatch.setattr(releases, "desktop_locations", lambda: [moved])
    assert client.portal.call(programs.verify, h) is program
    settle()
    assert programs.get(h) is program and programs.readiness(h) == "ready"
    assert programs.selection[h].model_dump_json() == before
    host = call(client, view, "GET", "/admin/harnesses/codex/program").json()
    assert host["path"] == str(moved / "resources/codex") and not host["error"]


@pytest.mark.parametrize("existing_adapter", [False, True])
def test_first_setup_shared_program_one_notice_and_manual_stop(
    auto_site, tmp_path, monkeypatch, existing_adapter
):
    programs, client, _, settle = auto_site
    h = "codex"
    path = native(tmp_path, "first/codex")
    view = setup_codex(auto_site, tmp_path, monkeypatch, path, existing_adapter)
    owner = programs.automatic.admin
    assert Vault(programs.instance, owner).list(h).enabled and programs.native.active(
        owner
    )
    notices = "/admin/harnesses/activation-notices"
    assert call(client, view, "POST", notices).json() == ["Codex"]
    assert call(client, view, "POST", notices).json() == []
    revision = call(client, view, "GET", "/admin/policy").json()["revision"]
    assert call(
        client,
        view,
        "PATCH",
        "/admin/harnesses/codex",
        {"enabled": False},
        version=revision,
    ).is_success
    client.portal.call(programs.automatic.schedule, h)
    settle()
    assert (
        programs.automatic.state(h)["stopped"]
        and not programs.automatic.state(h)["enabled"]
    )
    assert not programs.automatic.pending()


def test_external_upgrade_runs_local_suite_once_and_commits_only_locally(
    auto_site, tmp_path, monkeypatch, checkout
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    git = version_git.git
    git("init")
    git("config", "user.name", "Curio test")
    git("config", "user.email", "test@example.invalid")
    git("add", version_git.MANIFEST)
    git("commit", "-m", "base")
    (checkout / "private").write_text("private")
    git("add", "private")
    baseline = repository.decode(repository.PATH.read_bytes())
    programs, client, _samples, settle = auto_site
    service = programs.acceptance
    h = "opencode"
    path = native(tmp_path, "bin/opencode")
    monkeypatch.setattr(
        inventory, "locations", lambda name: [(h, path)] if name == h else ()
    )
    keys = [Ed25519PrivateKey.generate() for _ in range(2)]
    trust = Trust(
        instance=service.instance,
        runner=keys[0].public_key().public_bytes_raw().hex(),
        signer=keys[1].public_key().public_bytes_raw().hex(),
    )
    service.workers.trust = trust
    atomic(tmp_path / "state.json", {"head": None, "pending": None})
    signer = Signer(trust, keys[1], tmp_path)
    runs = []

    async def local(role, action, **fields):
        if role == "signer":
            return await signer.dispatch(dict(action=action, **fields), None)
        if action == "status":
            return {"machine": "linux", "suite": SUITE, "ready": True}
        assert action == "run" and not fields["allow_download"]
        runs.append(fields["expected"])
        if len(runs) == 3:
            raise helpers.Rejected("test_failed")
        return envelope(
            keys[0],
            {
                "task": fields["task"],
                "nonce": fields["nonce"],
                "suite": SUITE,
                "combo": fields["local"]["combo"],
                "release": None,
                "cleaned": True,
                "created_at": int(service.now),
                "checks": [
                    {"id": c, "state": "passed", "duration_ms": 1} for c in CASES
                ],
            },
        )

    monkeypatch.setattr(service.workers, "call", local)
    monkeypatch.setattr(
        service.version_sync,
        "add",
        lambda *_: pytest.fail("Automatic report entered the remote queue"),
    )
    view = initialize(client, SECRET)
    settle()
    p = programs.get(h)
    assert p and service.decision(p)[1] == ["repository", "instance"]
    owner = programs.automatic.admin
    vault = Vault(programs.instance, owner)
    original = vault.list(h)

    def upgrade():
        path.chmod(0o700)
        with path.open("ab") as f:
            f.write(b"upgrade")
        path.chmod(0o500)
        assert client.portal.call(programs.verify, h) is None
        settle()

    upgrade()
    assert programs.get(h).fingerprint != p.fingerprint and vault.list(h) == original
    assert len(runs) == 2
    upgrade()
    assert programs.get(h) is None and programs.automatic.status(h) == "incompatible"
    client.portal.call(programs.automatic.schedule, h)
    settle()
    assert len(runs) == 3 and vault.list(h) == original
    committed = git("show", f"HEAD:{version_git.MANIFEST}")
    assert committed == repository.PATH.read_bytes()
    assert repository.decode(committed).keys() - baseline.keys() == set(runs[:2])
    assert git("rev-list", "--count", "HEAD").strip() == b"3"
    assert git("diff", "--cached", "--name-only") == b"private\n"
    assert (
        git("diff", "--name-only", "HEAD~2", "HEAD").decode().strip()
        == version_git.MANIFEST
    )
    assert (
        call(client, view, "POST", "/admin/harnesses/activation-notices").json() == []
    )


def test_existing_site_keeps_program_personal_switch_and_native_opt_out(
    tmp_path, monkeypatch
):
    from account_client import login

    h = "opencode"
    monkeypatch.setattr(process, "machine", lambda: "linux")
    monkeypatch.setattr(process, "installed", lambda: True)
    monkeypatch.setattr(inventory, "locations", lambda name: ())
    requests = []

    def sources(owner, harness):
        requests.append(harness)
        return {}, 0

    monkeypatch.setattr("personal_connections.native.scan", sources)
    db = tmp_path / "state"
    old = application(tmp_path)
    with browser(old) as client:
        admin = initialize(client, SECRET)
        programs = old.state.gateway.programs
        programs.probe = compatible
        path = native(tmp_path, "bin/opencode")
        assert call(
            client, admin, "PATCH", "/connection/opencode/program", {"path": str(path)}
        ).is_success
        rev = call(client, admin, "GET", "/admin/policy").json()["revision"]
        assert call(
            client,
            admin,
            "PATCH",
            "/admin/harnesses/opencode",
            {"enabled": True},
            version=rev,
        ).is_success
        expected = programs.get(h).fingerprint
        assert not (db / "native.json").exists()
    for i in (1, 2):
        folder = tmp_path / f"client-{i}"
        app = application(folder, settings=Settings(data=db, provider="registered"))
        with browser(app) as client:
            admin = login(client, "admin@example.org", SECRET)
            gateway = app.state.gateway
            programs = gateway.programs

            async def wait(programs=programs, gateway=gateway):
                await asyncio.gather(*programs.automatic.work.values())
                await asyncio.gather(*gateway.connections.refresh.workers)

            assert client.portal
            client.portal.call(wait)
            assert programs.get(h).fingerprint == expected
            assert not programs.automatic.pending()
            mode = call(client, admin, "GET", "/connection/native").json()
            assert mode["enabled"] == (i == 1)
            if i == 1:
                assert requests == [h]
                assert call(
                    client,
                    admin,
                    "PATCH",
                    "/connection/native",
                    {"enabled": False},
                    version=mode["revision"],
                ).is_success
                vault = Vault(db, programs.automatic.admin)
                vault.set_enabled(h, False, expected_revision=vault.list(h).revision)
                requests.clear()
            else:
                assert not requests
                assert not Vault(db, programs.automatic.admin).list(h).enabled


def test_failed_first_probe_can_recover_without_selecting_bad_program(
    auto_site, tmp_path, monkeypatch
):
    from test_account_programs import OC, finish

    from db import Fault

    programs, client, samples, settle = auto_site
    h = "opencode"
    path = native(tmp_path, "bin/opencode")
    monkeypatch.setattr(
        inventory, "locations", lambda name: [(h, path)] if name == h else ()
    )
    release = samples.initial[1]
    samples.cache(programs.base / h, release)
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "linux",
        ({h: (release.program.version, release.program.entry, None, None, None)},),
    )

    async def check(p):
        if p.source == "host":
            raise Fault("PROGRAM_INCOMPATIBLE", 422)
        return p.version

    programs.probe = check
    admin = initialize(client, SECRET)
    settle()

    def send(method, route, body=None):
        return (
            call(client, admin, method, route, body, **{"X-Harness-Contract": "2"})
            .raise_for_status()
            .json()
        )

    info = send("GET", OC + "/versions")
    assert not programs.get(h) and info["automatic"] == "incompatible"
    caps = {
        entry["harness_id"]: entry
        for entry in send("GET", "/capabilities?first_use=true")["harnesses"]
    }
    assert caps[h]["program_detected"] and not caps[h]["available"]
    assert not caps["codex"]["program_detected"]
    assert not any(entry.get("discovery_pending") for entry in caps.values())
    assert all(
        "program_detected" not in entry
        for entry in send("GET", "/capabilities")["harnesses"]
    )
    send("POST", OC + "/versions/update", {"action_id": info["repair"]["action_id"]})
    assert finish(send)["readiness"] == "ready"
    settle()
    assert programs.automatic.state(h)["enabled"] and path.is_file()
    assert Vault(programs.instance, programs.automatic.admin).list(h).enabled
    assert not programs.automatic.pending()


def test_automatic_dsh_from_nvm_without_path(auto_site, tmp_path, monkeypatch):
    programs, client, _, settle = auto_site
    h = "dsh"
    prefix = tmp_path / ".nvm/versions/node/v24.24.0"
    sample_package(prefix)
    (prefix / "bin/lib").rename(prefix / "lib")
    npm = prefix / "lib/node_modules/@deepseek-ai/dsh"
    wrapper = tmp_path / "bin/dsh"
    wrapper.parent.mkdir()
    wrapper.write_text("#!/bin/sh\nexit 1\n")
    wrapper.chmod(0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(wrapper.parent))
    monkeypatch.delenv("NVM_DIR", raising=False)
    monkeypatch.setattr(
        inventory,
        "locations",
        lambda name: original_locations(name) if name == h else (),
    )
    node = native(tmp_path, "tools/node")
    monkeypatch.setattr(inventory, "node", lambda *_: node)
    node_digest = inventory.digest(node)
    select_test_runtime(monkeypatch, node_digest)
    monkeypatch.setitem(
        qualification.QUALIFIED,
        "linux",
        ({h: ("9.0.1", inventory.digest(npm, True), node_digest, None, None)},),
    )

    initialize(client, SECRET)
    settle()

    program = programs.get(h)
    assert program and program.accepted()
    assert programs.selection[h].auto_entry == str(npm / "lib/bin.js")
    assert programs.automatic.state(h)["enabled"]


def test_automatic_desktop_after_incompatible_cli(auto_site, tmp_path, monkeypatch):
    from db import Fault
    from opencode import desktop

    programs, client, _, settle = auto_site
    h = "opencode"
    cli = native(tmp_path, "bin/opencode")
    sidecar = native(tmp_path, "OpenCode/opencode-cli")
    sidecar.chmod(0o700)
    with sidecar.open("ab") as stream:
        stream.write(b"OPENCODE_PASSWORD OPENCODE_DB")
    sha = inventory.digest(sidecar)
    monkeypatch.setitem(
        qualification.QUALIFIED, "linux", ({h: ("9.0.1", sha, None, None, None)},)
    )
    monkeypatch.setattr(desktop, "roots", lambda: [sidecar.parent])
    monkeypatch.setattr(inventory.paths, "search_dirs", lambda: [cli.parent])
    monkeypatch.setattr(inventory.Path, "home", lambda: tmp_path)
    visited = []

    async def check(program):
        visited.append(program.artifact_digest)
        if program.artifact_digest != sha:
            raise Fault("PROGRAM_INCOMPATIBLE", 422)
        return await compatible(program)

    programs.probe = check
    monkeypatch.setattr(
        inventory,
        "locations",
        lambda name: original_locations(name) if name == h else (),
    )
    initialize(client, SECRET)
    settle()
    assert visited == [inventory.digest(cli), sha]
    assert programs.selection[h].pins[h].path == str(sidecar)
    assert programs.get(h).accepted()
    cli.unlink()
    client.portal.call(programs.automatic.schedule, h)
    settle()
    assert len(visited) == 2
