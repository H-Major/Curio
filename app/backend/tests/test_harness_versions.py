"""AC-20b. Independent catalogs, failure classes and atomic host-only switches."""

import asyncio
import io
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from version_samples import Samples
from workspace_client import build

from codex_programs import discovery, probe
from codex_programs.installer import prepare_adapter
from codex_programs.manager import Programs
from codex_programs.models import Paths
from codex_programs.routes import Connection
from db import Fault, Settings
from harness_versions import catalog, download, files, staging, storage
from harness_versions import metadata as md
from harness_versions.catalog import Catalog
from harness_versions.models import Installation
from opencode.installer import EXE
from sandbox.policy import Target

LOCAL = "http://127.0.0.1:8000"
OC = "connection/opencode"
CX = "connection/codex"


@pytest.fixture
def samples(monkeypatch, tmp_path):
    signed = Samples(monkeypatch, tmp_path)
    monkeypatch.setattr(discovery, "cli_locations", list)
    monkeypatch.setattr(discovery, "search_dirs", list)
    monkeypatch.setattr(discovery, "LEGACY", tmp_path / "legacy")
    monkeypatch.setattr(discovery, "EXPERIMENT", tmp_path / "experiment")
    monkeypatch.setattr(discovery, "desktops", AsyncMock(return_value=[]))

    async def cli(path):
        return path.read_text().split()[1]

    async def adapter(path, entries=None):
        version = path.read_text().split()[1]
        if entries is not None:
            assert entries[files.entry_digest(path)] == version
        return version, None

    monkeypatch.setattr(probe, "check_cli", cli)
    monkeypatch.setattr(probe, "check_adapter", adapter)
    monkeypatch.setattr(probe, "check_pair", AsyncMock())
    monkeypatch.setattr("opencode.provider.locate", lambda *args: None)
    monkeypatch.setattr(
        catalog, "fetch", AsyncMock(side_effect=AssertionError("unexpected check"))
    )
    return signed


def connection(data):
    programs = Programs(data)
    jobs = SimpleNamespace(
        stopping=False,
        busy=lambda h: False,
        gate=asyncio.Lock(),
        provider=SimpleNamespace(selection=programs.selection),
    )

    async def reconcile():
        assert jobs.gate.locked()
        jobs.provider.selection = programs.selection

    return Connection(programs, jobs, SimpleNamespace(state="idle"), reconcile)


async def refresh(monkeypatch, service, raw):
    monkeypatch.setattr(catalog, "fetch", AsyncMock(return_value=raw))
    await service.check("manual")
    assert service.record and not service.record.error


async def finish(page):
    assert page.task
    await asyncio.wait_for(page.task, 5)
    assert page.progress.stage == "completed", page.progress


async def installed(samples, tmp_path):
    page = connection(tmp_path)
    samples.cache(page.programs.root, samples.initial[0])
    await page.install("cli")
    await finish(page)
    return page


async def test_embedded_catalog_and_hash_constraints(tmp_path):
    service = Catalog(tmp_path)
    assert service.embedded
    checked = md.verify(md.EMBEDDED.read_bytes(), service.root)
    assert checked.signed == service.embedded
    for release in checked.signed.releases:
        assert release.supports(service.app)
        for key, package in release.components().items():
            url = files.Artifact(key, package, release.platform).url("official")
            assert url.startswith(
                (
                    "https://registry.npmjs.org/",
                    "https://github.com/anomalyco/opencode/",
                )
            )
            assert package.version in url


async def test_check_coalesces_across_pages_restarts_and_failures(
    samples, tmp_path, monkeypatch
):
    now = samples.now
    monkeypatch.setattr(catalog, "time", SimpleNamespace(time=lambda: now))
    service = Catalog(tmp_path)
    fetch = AsyncMock(side_effect=httpx.ConnectError("offline"))
    monkeypatch.setattr(catalog, "fetch", fetch)
    await asyncio.gather(
        service.check("open"), service.check("open"), service.check("manual")
    )
    assert fetch.await_count == 1
    assert (
        service.record
        and service.record.error == "VERSION_NETWORK"
        and not service.record.success
    )
    now += 86399
    again = Catalog(tmp_path)
    await again.check("open")
    assert fetch.await_count == 1
    await refresh(monkeypatch, again, samples.signed(revision=2))
    assert again.record and again.record.success == now
    now += 1
    monkeypatch.setattr(catalog, "fetch", fetch)
    await Catalog(tmp_path).check("open")
    restarted = Catalog(tmp_path)
    assert fetch.await_count == 2 and restarted.revision == 2
    assert (
        restarted.record
        and restarted.record.success == now - 1
        and restarted.record.error == "VERSION_NETWORK"
    )


async def test_invalid_expired_and_replayed_lists_cannot_resurrect(
    samples, tmp_path, monkeypatch
):
    raw = samples.signed(
        revision=3,
        revoked=[
            md.Revocation(component="opencode", version="2.5.1", reason="严重问题")
        ],
    )
    service = Catalog(tmp_path)
    await refresh(monkeypatch, service, raw)
    changed = json.loads(raw)
    changed["signed"]["revision"] = 4
    for payload, code in [
        (md.canonical(changed), "VERSION_INVALID"),
        (samples.signed(revision=4, expires=samples.now - 1), "VERSION_EXPIRED"),
        (samples.signed(revision=2), "VERSION_STALE"),
        (samples.signed(revision=3), "VERSION_STALE"),
        (samples.signed(revision=4), "VERSION_STALE"),
        (raw.replace(b'"revision":3', b'"revision":3,"revision":3'), "VERSION_INVALID"),
    ]:
        monkeypatch.setattr(catalog, "fetch", AsyncMock(return_value=payload))
        await service.check("manual")
        assert service.record and service.record.error == code
        service = Catalog(tmp_path)
        assert service.match("opencode") == [] and service.revision == 3
    new = Ed25519PrivateKey.generate()
    old = samples.signer
    samples.signer = new
    assert service.record
    denied = service.record.envelope.signed.revoked
    await refresh(
        monkeypatch, service, samples.signed(revision=4, generation=2, revoked=denied)
    )
    samples.signer = old
    monkeypatch.setattr(
        catalog,
        "fetch",
        AsyncMock(return_value=samples.signed(revision=5, revoked=denied)),
    )
    await service.check("manual")
    assert service.revision == 4 and service.record.error == "VERSION_STALE"
    monkeypatch.setattr(
        catalog, "time", SimpleNamespace(time=lambda: samples.now + 86400 * 31)
    )
    assert Catalog(tmp_path).unavailable == "VERSION_EXPIRED"
    assert Catalog(tmp_path).denied[("opencode", "2.5.1")]


@pytest.mark.parametrize(
    "kind", ["url", "arch", "adapter", "feature", "range", "release", "entry"]
)
def test_reject_untrusted_instructions_and_invalid_combinations(samples, kind):
    value = json.loads(samples.signed())
    release = value["signed"]["releases"][0]
    if kind == "url":
        release["program"]["url"] = "https://untrusted.invalid"
    elif kind == "arch":
        release["platform"] = "../not-a-platform"
    elif kind == "adapter":
        release["adapter"] = None
    elif kind == "feature":
        release["capability"] = "opencode-tools-v1"
    elif kind == "range":
        release["app_until"] = release["app_from"]
    elif kind == "release":
        release["program"]["version"] = "2.5.2-beta"
    else:
        release["program"]["entry"] = "not-a-digest"
    value["signature"] = samples.signer.sign(
        md.LIST_DOMAIN + md.canonical(value["signed"])
    ).hex()
    with pytest.raises(Fault, match="VERSION_INVALID"):
        md.verify(md.canonical(value), samples.public)


@pytest.mark.parametrize(
    ("official", "mirror", "code"),
    [
        (404, 410, "INSTALL_MISSING"),
        (404, 503, "INSTALL_NETWORK"),
        (410, 200, None),
        (429, 404, "INSTALL_NETWORK"),
    ],
)
async def test_only_missing_from_every_allowed_host_permits_fallback(
    samples, official, mirror, code, monkeypatch
):
    package = samples.initial[1].program
    item = files.Artifact("opencode", package, md.system())
    calls = []

    def handle(request):
        calls.append(request.url.host)
        status = official if request.url.host == "registry.npmjs.org" else mirror
        return httpx.Response(
            status, content=samples.data[package.key] if status == 200 else b""
        )

    monkeypatch.setattr(download.asyncio, "sleep", AsyncMock())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        stream = io.BytesIO()
        if code:
            with pytest.raises(Fault, match=code):
                await download.download(http, item, stream, "auto", Installation())
        else:
            await download.download(http, item, stream, "auto", Installation())
            assert item.valid(stream)
        assert {"registry.npmjs.org", "registry.npmmirror.com"} == set(calls)
        calls.clear()
        if official == 404:
            with pytest.raises(Fault, match="INSTALL_MISSING"):
                await download.download(
                    http, item, io.BytesIO(), "official", Installation()
                )
            assert calls == ["registry.npmjs.org"]


@pytest.mark.parametrize(
    "code",
    [
        "INSTALL_INTEGRITY",
        "INSTALL_NETWORK",
        "INSTALL_PERMISSION",
        "PROGRAM_TIMEOUT",
        "INSTALL_SPACE",
        "INSTALL_MISSING",
        "INSTALL_INCOMPATIBLE",
    ],
)
async def test_fallback_limited_and_error_classes(samples, tmp_path, monkeypatch, code):
    page = connection(tmp_path)
    candidates = [samples.codex(f"0.{n}.0") for n in (185, 184, 183, 182)]
    await refresh(monkeypatch, page.programs.catalog, samples.signed(candidates, 2))
    attempted = []

    @asynccontextmanager
    async def failing(root, catalog, release, *args):
        attempted.append(release)
        raise Fault(code, 503)
        yield

    monkeypatch.setattr(staging, "staged", failing)
    await page.install("cli")
    await page.close()
    assert (
        attempted
        == candidates[: 3 if code in ("INSTALL_MISSING", "INSTALL_INCOMPATIBLE") else 1]
    )
    assert page.progress.error == code and all(
        x.error == code for x in page.progress.attempts
    )
    assert not page.programs.settings.exists()


async def test_first_install_falls_back_and_setup_only_prepares_adapter(
    samples, tmp_path, monkeypatch
):
    root = tmp_path / "setup"
    p = Programs(root)
    new = samples.codex("0.179.0", "2.15.0")
    await refresh(monkeypatch, p.catalog, samples.signed([new, *samples.initial], 2))
    original = download.download
    calls = []

    async def attempt(http, item, *args):
        calls.append((item.target, item.package.version))
        if item.package.version in ("0.179.0", "2.15.0"):
            raise Fault("INSTALL_MISSING", 503)
        await original(http, item, *args)

    monkeypatch.setattr(download, "download", attempt)
    samples.cache(p.root, samples.initial[0])
    await prepare_adapter(p)
    await prepare_adapter(Programs(root))
    assert calls == [("adapter", "2.15.0"), ("adapter", "2.14.1")]
    assert not p.prefs.cli_release and p.prefs.adapter_release
    page = connection(tmp_path / "new")
    await refresh(
        monkeypatch, page.programs.catalog, samples.signed([new, *samples.initial], 2)
    )
    samples.cache(page.programs.root, samples.initial[0])
    await page.install("cli")
    await finish(page)
    assert page.progress.reason == "INSTALL_MISSING" and page.progress.attempt == 2
    assert page.programs.state().program.version == "0.178.0"
    assert page.progress.attempts[-1].versions == {
        "cli": "0.178.0",
        "adapter": "2.14.1",
    }


async def test_update_wait_cancel_atomic_switch_restart_and_restore(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    before = p.settings.read_bytes()
    first = page.snapshot().current
    upgrade = samples.codex("0.179.0", "2.15.0")
    await refresh(monkeypatch, p.catalog, samples.signed([upgrade], 2))
    snapshot = page.snapshot()
    assert snapshot.update and snapshot.update.download_size > 0
    assert snapshot.current == first and p.settings.read_bytes() == before
    samples.cache(p.root, upgrade)
    page.jobs.busy = lambda h: True
    token = snapshot.update.action_id
    page.start("cli", "update", token)
    page.start("cli", "update", token)
    with pytest.raises(Fault, match="VERSION_BUSY"):
        await page.install("cli")
    async with asyncio.timeout(3):
        while page.progress.stage != "waiting_idle":
            await asyncio.sleep(0.01)
    assert not page.jobs.gate.locked()
    await page.cancel(page.progress.task_id)
    assert page.progress.stage == "cancelled" and p.settings.read_bytes() == before
    assert len(list((p.root / "releases").iterdir())) == 2
    page.jobs.busy = lambda h: False
    page.start("cli", "update", token)
    await finish(page)
    assert p.selection.valid()
    assert page.snapshot().current["cli"].version == "0.179.0"
    with pytest.raises(Fault, match="VERSION_CHANGED"):
        page.start("cli", "update", token)
    page = connection(tmp_path)
    await page.programs.check()
    previous = page.snapshot().rollback
    assert (
        previous
        and previous.download_size == 0
        and previous.versions == {"cli": "0.178.0", "adapter": "2.14.1"}
    )
    monkeypatch.setattr(
        download,
        "download",
        AsyncMock(side_effect=AssertionError("restore used network")),
    )
    page.start("cli", "rollback", previous.action_id)
    await finish(page)
    assert page.snapshot().current == first
    assert page.programs.selection.valid()


@pytest.mark.parametrize(
    "fault", ["INSTALL_MISSING", "INSTALL_INCOMPATIBLE", "pair", "write", "change"]
)
async def test_failed_update_never_substitutes_or_splits_programs(
    samples, tmp_path, monkeypatch, fault
):
    page = await installed(samples, tmp_path)
    p = page.programs
    upgrade = samples.codex("0.179.0", "2.15.0")
    await refresh(
        monkeypatch, p.catalog, samples.signed([upgrade, *samples.initial], 2)
    )
    before = p.settings.read_bytes()
    samples.cache(p.root, upgrade)
    if fault == "pair":
        monkeypatch.setattr(
            probe, "check_pair", AsyncMock(side_effect=ValueError("incompatible"))
        )
    elif fault == "write":

        def fail(*args):
            raise PermissionError

        monkeypatch.setattr("codex_programs.manager.write_private", fail)
    elif fault == "change":

        async def replace(*args):
            p.revision += 1

        monkeypatch.setattr(probe, "check_pair", replace)
    else:
        monkeypatch.setattr(
            download, "download", AsyncMock(side_effect=Fault(fault, 503))
        )
    action = page.snapshot().update
    assert action
    page.start("cli", "update", action.action_id)
    await page.close()
    assert page.progress.stage == "failed" and page.progress.attempt == 1
    assert p.settings.read_bytes() == before
    assert len(list((p.root / "releases").iterdir())) == 2
    again = Programs(tmp_path)
    await again.check()
    assert again.selection.valid() and again.selection == p.selection


async def test_expired_and_replaced_metadata_do_not_switch_programs(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    new = samples.codex("0.179.0", "2.15.0")
    await refresh(monkeypatch, p.catalog, samples.signed([new], 2))
    action = page.snapshot().update
    assert action
    await refresh(monkeypatch, p.catalog, samples.signed([new], 3))
    with pytest.raises(Fault, match="VERSION_CHANGED"):
        page.start("cli", "update", action.action_id)
    monkeypatch.setattr(
        catalog, "time", SimpleNamespace(time=lambda: samples.now + 86400 * 32)
    )
    assert p.selection.valid() and not page.snapshot().update
    assert page.snapshot().unavailable == "VERSION_EXPIRED"
    assert p.selection.cli and p.selection.cli.version == "0.178.0"


async def test_signed_revocation_blocks_until_explicit_restore(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    upgrade = samples.codex("0.179.0", "2.15.0")
    await refresh(monkeypatch, p.catalog, samples.signed([upgrade], 2))
    samples.cache(p.root, upgrade)
    action = page.snapshot().update
    assert action
    page.start("cli", "update", action.action_id)
    await finish(page)
    await refresh(monkeypatch, p.catalog, samples.signed([], 3))
    assert p.selection.valid() and page.snapshot().rollback
    deny = [
        md.Revocation(component="cli", version="0.179.0", reason="暂停使用这个版本")
    ]
    await refresh(
        monkeypatch, p.catalog, samples.signed([upgrade, *samples.initial], 4, deny)
    )
    assert p.selection.blocked and not p.selection.valid()
    assert page.snapshot().current["cli"].revoked == "暂停使用这个版本"
    with pytest.raises(Fault):
        p.selection.command()
    page = connection(tmp_path)
    await page.programs.check()
    assert page.programs.selection.blocked
    await page.install("cli")
    await page.close()
    assert page.programs.selection.blocked
    previous = page.snapshot().rollback
    assert previous and not previous.reversible
    page.start("cli", "rollback", previous.action_id)
    await finish(page)
    assert page.programs.selection.valid() and not page.snapshot().rollback


async def test_external_cli_is_never_replaced_by_component_update(
    samples, tmp_path, monkeypatch
):
    page = connection(tmp_path)
    p = page.programs
    external = tmp_path / "custom"
    external.write_bytes(b"cli 0.177.0")
    external.chmod(0o700)
    await p.set_paths(Paths(codex_path=str(external)))
    samples.cache(p.root, samples.initial[0])
    await page.install("adapter")
    await finish(page)
    new = samples.codex("0.179.0", "2.15.0")
    samples.cache(p.root, new)
    await refresh(monkeypatch, p.catalog, samples.signed([new], 2))
    action = page.snapshot().update
    assert action and action.versions == {"adapter": "2.15.0"}
    page.start("cli", "update", action.action_id)
    await finish(page)
    assert p.selection.cli and p.selection.cli.path == external
    assert (
        external.read_bytes() == b"cli 0.177.0"
        and p.prefs.cli
        and not p.prefs.cli_release
    )
    previous = page.snapshot().rollback
    assert previous and previous.versions == {"adapter": "2.14.1"}
    await p.set_paths(Paths(codex_path=""))
    assert not page.snapshot().rollback
    with pytest.raises(Fault):
        page.start("cli", "rollback", previous.action_id)


async def test_missing_data_and_restore_integrity(samples, tmp_path, monkeypatch):
    page = await installed(samples, tmp_path)
    p = page.programs
    new = samples.codex("0.179.0", "2.15.0")
    samples.cache(p.root, new)
    await refresh(monkeypatch, p.catalog, samples.signed([new], 2))
    action = page.snapshot().update
    assert action
    page.start("cli", "update", action.action_id)
    await finish(page)
    old = p.prefs.history.previous
    assert old
    previous = page.snapshot().rollback
    assert previous
    path = storage.entry(p.root, "adapter", old.files["adapter"].directory)
    path.write_text("adapter 2.14.1 corrupted")
    page.start("cli", "rollback", previous.action_id)
    await page.close()
    assert page.progress.error == "INSTALL_INTEGRITY" and p.selection.valid()
    path.unlink()
    assert (
        not page.snapshot().rollback
        and page.snapshot().rollback_error == "VERSION_INCOMPLETE"
    )
    another = samples.codex("0.180.0", "2.16.0", data_format=2)
    await refresh(monkeypatch, p.catalog, samples.signed([another], 3))
    update = page.snapshot().update
    assert update and not update.reversible


def poll(http, base):
    for _ in range(300):
        state = http.get(base + "/versions").raise_for_status().json()
        if state["installation"]["stage"] in (
            "failed",
            "completed",
            "cancelled",
            "idle",
        ):
            return state
        time.sleep(0.01)
    pytest.fail("task did not finish")


def test_local_api_access_source_check_and_stale_actions(
    tmp_path, samples, monkeypatch
):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty"))
    check = AsyncMock(return_value=samples.signed())
    monkeypatch.setattr(catalog, "fetch", check)
    app = build(Settings(data=tmp_path, provider="codex"))
    with TestClient(app, base_url=LOCAL + "/api/v1/") as http:
        http.get("settings").raise_for_status()
        for base in [OC, CX]:
            url = base + "/versions"
            assert http.get(url).status_code == 200 and not check.await_count
            assert (
                http.post(url + "/check", json={"trigger": "open"}).status_code == 403
            )
            remote = {"x-curio-remote": "1", "origin": LOCAL}
            assert http.get(url, headers=remote).status_code == 403
            for action in (
                "/versions/check",
                "/versions/update",
                "/versions/rollback",
                "/install",
                "/install/cancel",
            ):
                assert (
                    http.post(base + action, json={}, headers=remote).status_code == 403
                )
            assert (
                http.post(
                    url + "/update",
                    json={"action_id": "f" * 64},
                    headers={"origin": LOCAL},
                ).status_code
                == 409
            )
            assert (
                http.post(
                    url + "/update",
                    json={"action_id": "f" * 64, "url": "https://example.invalid"},
                    headers={"origin": LOCAL},
                ).status_code
                == 422
            )
        remote_state = http.get(OC, headers={"x-curio-remote": "1"}).json()
        assert (
            remote_state["installation"] is None
            and remote_state["install_version"] == ""
        )
        http.headers["origin"] = LOCAL
        http.patch(
            OC + "/download-source", json={"download_source": "official"}
        ).raise_for_status()
        assert http.get(CX).json()["download_source"] == "auto"
        for base in (OC, CX):
            assert http.post(base + "/versions/check", json={"trigger": "open"}).json()[
                "last_success"
            ]
        assert check.await_count == 1
        http.post(CX + "/versions/check", json={"trigger": "manual"}).raise_for_status()
        assert check.await_count == 2
    assert not list(tmp_path.rglob("*.part"))


def test_opencode_update_and_rollback_keep_disabled_and_legacy_file(
    tmp_path, samples, monkeypatch
):
    root = tmp_path / "opencode-home"
    legacy = root / "bin" / EXE
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"opencode 2.5.1")
    legacy.chmod(0o700)
    root.joinpath("connections.json").write_text('{"enabled":false,"connections":[]}')
    updated = samples.oc("2.6.0")
    samples.cache(root, updated)
    response = samples.signed([updated], 2)
    monkeypatch.setattr(catalog, "fetch", AsyncMock(return_value=response))

    async def verify(sandbox, path, package):
        assert files.entry_digest(path) == package.entry
        target = Target(sandbox, "opencode")
        await target.select(path)
        return target

    monkeypatch.setattr("opencode.versions.verify_program", verify)
    with TestClient(
        build(Settings(data=tmp_path)),
        base_url=LOCAL + "/api/v1/",
        headers={"origin": LOCAL},
    ) as http:
        http.get("settings").raise_for_status()
        info = (
            http.post(OC + "/versions/check", json={"trigger": "open"})
            .raise_for_status()
            .json()
        )
        assert info["current"]["opencode"]["managed"]
        http.post(
            OC + "/versions/update", json={"action_id": info["update"]["action_id"]}
        ).raise_for_status()
        result = poll(http, OC)
        assert result["installation"]["stage"] == "completed", result
        assert result["current"]["opencode"]["version"] == "2.6.0"
        assert not http.get(OC).json()["enabled"]
    with TestClient(
        build(Settings(data=tmp_path)),
        base_url=LOCAL + "/api/v1/",
        headers={"origin": LOCAL},
    ) as http:
        http.get("settings").raise_for_status()
        info = http.get(OC + "/versions").json()
        assert info["current"]["opencode"]["version"] == "2.6.0"
        http.post(
            OC + "/versions/rollback", json={"action_id": info["rollback"]["action_id"]}
        ).raise_for_status()
        result = poll(http, OC)
        assert result["current"]["opencode"]["version"] == "2.5.1"
        assert not http.get(OC).json()["enabled"]
        assert legacy.read_bytes() == b"opencode 2.5.1"


async def test_revoked_managed_does_not_discover_another_cli(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    deny = md.Revocation(component="cli", version="0.178.0", reason="请停止使用")
    await refresh(monkeypatch, page.programs.catalog, samples.signed([], 2, [deny]))
    other = tmp_path / "codex"
    other.write_text("cli 0.191.0")
    other.chmod(0o700)
    monkeypatch.setattr(discovery, "cli_locations", lambda: [other])
    probe_cli = AsyncMock(return_value="0.191.0")
    monkeypatch.setattr(probe, "check_cli", probe_cli)
    again = Programs(tmp_path)
    await again.check()
    assert again.selection.blocked and not probe_cli.await_count
    await again.set_paths(Paths(codex_path=str(other)))
    assert again.selection.cli and again.selection.cli.source == "manual"
    assert not again.selection.blocked


async def test_reuse_safe_local_recommendation_without_duplicate_button(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    upgrade = samples.codex("0.179.0", "2.15.0")
    await refresh(monkeypatch, p.catalog, samples.signed([upgrade], 2))
    samples.cache(p.root, upgrade)
    update = page.snapshot().update
    assert update
    page.start("cli", "update", update.action_id)
    await finish(page)
    restore = page.snapshot().rollback
    assert restore
    page.start("cli", "rollback", restore.action_id)
    await finish(page)
    for item in (p.root / "cache").iterdir():
        item.unlink()
    snapshot = page.snapshot()
    assert (
        snapshot.update and not snapshot.rollback and snapshot.update.download_size == 0
    )
    monkeypatch.setattr(
        download,
        "download",
        AsyncMock(side_effect=AssertionError("unexpected download")),
    )
    page.start("cli", "update", snapshot.update.action_id)
    await finish(page)
    assert page.snapshot().current["cli"].version == "0.179.0"
    assert page.snapshot().rollback


async def test_incompatible_data_requires_explicit_change_and_explains_restore(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    upgrade = samples.codex("0.180.0", "2.16.0", data_format=2)
    await refresh(monkeypatch, p.catalog, samples.signed([upgrade], 2))
    samples.cache(p.root, upgrade)
    update = page.snapshot().update
    assert update and not update.reversible
    page.start("cli", "update", update.action_id)
    await finish(page)
    assert page.snapshot().rollback_error == "VERSION_DATA"
    assert not page.snapshot().previous


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("INSTALL_NETWORK", "INSTALL_MISSING", "INSTALL_NETWORK"),
        ("INSTALL_MISSING", "INSTALL_NETWORK", "INSTALL_NETWORK"),
        ("INSTALL_MISSING", "INSTALL_MISSING", "INSTALL_MISSING"),
        ("INSTALL_INTEGRITY", "INSTALL_MISSING", "INSTALL_INTEGRITY"),
    ],
)
async def test_only_missing_from_every_format_allows_fallback(
    samples, tmp_path, monkeypatch, first, second, expected
):
    candidate = samples.initial[1]
    alternate = md.Package(
        version=candidate.program.version,
        origin="github",
        size=64,
        entry=candidate.program.entry,
        checksum="f" * 64,
        mirror=False,
    )
    candidate.alternate = alternate
    service = Catalog(tmp_path)
    await refresh(monkeypatch, service, samples.signed([candidate], 2))
    call = AsyncMock(side_effect=[Fault(first, 503), Fault(second, 503)])
    monkeypatch.setattr(download, "download", call)
    with pytest.raises(Fault, match=expected):
        async with staging.staged(
            tmp_path, service, candidate, ["opencode"], "auto", Installation()
        ):
            pytest.fail("bad candidate")
    assert call.await_count == (1 if first == "INSTALL_INTEGRITY" else 2)


async def test_program_version_mismatch_is_not_compatibility_fallback(
    samples, tmp_path, monkeypatch
):
    page = connection(tmp_path)
    newer = samples.codex("0.179.0", "2.15.0")
    await refresh(
        monkeypatch, page.programs.catalog, samples.signed([newer, *samples.initial], 2)
    )
    samples.cache(page.programs.root, newer)
    samples.cache(page.programs.root, samples.initial[0])
    monkeypatch.setattr(probe, "check_cli", AsyncMock(return_value="0.111.0"))
    await page.install("cli")
    await page.close()
    assert page.progress.stage == "failed" and page.progress.attempt == 1
    assert page.progress.error == "INSTALL_VERSION_MISMATCH"
    assert not page.snapshot().current


async def test_refresh_error_after_commit_keeps_checked_pair(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    upgrade = samples.codex("0.179.0", "2.15.0")
    samples.cache(p.root, upgrade)
    await refresh(monkeypatch, p.catalog, samples.signed([upgrade], 2))
    monkeypatch.setattr(page, "_reconcile", AsyncMock(side_effect=OSError))
    action = page.snapshot().update
    assert action
    page.start("cli", "update", action.action_id)
    await finish(page)
    assert page.progress.error == "INSTALL_REFRESH"
    again = connection(tmp_path)
    await again.programs.check()
    assert again.snapshot().current["cli"].version == "0.179.0"
    assert again.snapshot().rollback


async def test_multiple_updates_keep_latest_pair_and_protect_unknown_files(
    samples, tmp_path, monkeypatch
):
    page = await installed(samples, tmp_path)
    p = page.programs
    first = p.prefs.history.current.files
    release = samples.initial[0]
    cli_archive = files.cache_file(
        p.root, files.Artifact("cli", release.program, md.system())
    )
    assert release.adapter
    adapter_archive = files.cache_file(
        p.root, files.Artifact("adapter", release.adapter, md.system())
    )
    adapter_archive.write_bytes(b"partial")
    unknown = p.root / "releases" / ("f" * 32)
    unknown.mkdir()
    user_file = unknown / "unknown.txt"
    user_file.write_text("unknown")
    for i in (1, 2):
        upgrade = samples.codex(f"0.{178 + i}.0", f"2.{14 + i}.0")
        samples.cache(p.root, upgrade)
        await refresh(monkeypatch, p.catalog, samples.signed([upgrade], i + 1))
        action = page.snapshot().update
        assert action
        page.start("cli", "update", action.action_id)
        await finish(page)
        if i == 1:
            assert cli_archive.is_file()
    assert not cli_archive.exists()
    assert adapter_archive.read_bytes() == b"partial"
    assert user_file.read_text() == "unknown"
    assert all(not (p.root / "releases" / f.directory).exists() for f in first.values())
    assert len(storage.contained(p.prefs.history)) == 4
    last = page.snapshot().rollback
    assert last and last.versions == {"cli": "0.179.0", "adapter": "2.15.0"}
    page.start("cli", "rollback", last.action_id)
    await finish(page)
    assert page.snapshot().current["cli"].version == "0.179.0"
