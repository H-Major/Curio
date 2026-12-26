"""Independent test trust, bounded extraction, switching and rollback for dsh."""

import asyncio
import hashlib
import io
import zipfile
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from scripts.harness import approve, registry, reports, targets
from test_harness_maintenance import (
    before_wheel_publication,
    event,
    evidence,
    keys,
    wheel_evidence,
)
from version_samples import Samples

from account_programs import Program, approved, qualification
from account_programs.service import AccountCatalog
from db import Fault
from dsh_cli import programs, versions
from dsh_cli.login import Login
from dsh_cli.provider import DshProvider
from harness_versions import catalog, files, staging, wheel
from harness_versions import metadata as md
from isolation import dsh, process

H = "dsh"
TAGS = md.WHEEL_TAGS


@pytest.fixture
def samples(monkeypatch, tmp_path):
    if md.system() not in TAGS:
        pytest.skip("no supported dsh wheel")
    return Samples(monkeypatch, tmp_path)


def release(samples, version, extra=""):
    binary = ("fake dsh " + version).encode()
    name = wheel.runtime(md.system())
    helper = (
        name.removesuffix(".exe") + "-rg" + (".exe" if name.endswith(".exe") else "")
    )
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as z:
        z.writestr("deepseek_harness_runtime/runtime/" + name, binary)
        z.writestr("deepseek_harness_runtime/runtime/" + helper, b"helper")
        z.writestr("deepseek_harness_runtime/__init__.py", b"raise AssertionError")
        if extra:
            z.writestr(extra, b"unexpected")
    data = blob.getvalue()
    pkg = md.Package(
        version=version,
        origin="pypi",
        size=len(data),
        checksum=hashlib.sha256(data).hexdigest(),
        entry=hashlib.sha256(binary).hexdigest(),
        mirror=True,
        wheel=md.Wheel.model_validate(
            {
                "version": str(md.program_version(version)),
                "location": "aa/bb/" + "c" * 60,
                "tag": TAGS[md.system()],
                "bridge": 1,
                "helpers": {helper: hashlib.sha256(b"helper").hexdigest()},
            }
        ),
    )
    samples.data[pkg.key] = data
    return md.Release(
        harness=H,
        platform=md.system(),
        app_from=md.application(),
        app_until="1.0.0",
        data_format=1,
        capability="dsh-acp-v1",
        program=pkg,
        adapter=None,
    )


def test_windows_wheel_uses_pypi_names_and_binds_helper(samples, tmp_path, monkeypatch):
    monkeypatch.setattr(md, "system", lambda: "windows-x64")
    candidate = release(samples, "0.3.0-rc.2")
    item = files.Artifact(H, candidate.program, candidate.platform)
    folder = tmp_path / "stage"
    staging.unpack(io.BytesIO(samples.data[item.key]), folder, item)
    assert {path.name for path in folder.iterdir()} == {
        "deepseek-harness-sdk-runtime-win-x64.exe",
        "deepseek-harness-sdk-runtime-win-x64-rg.exe",
    }
    invalid = candidate.model_dump()
    invalid["program"]["wheel"]["helpers"] = {
        "deepseek-harness-sdk-runtime-linux-x64-rg": "0" * 64
    }
    with pytest.raises(ValueError):
        md.Release.model_validate(invalid)


@pytest.mark.parametrize(
    "extra",
    ["../escape", "/absolute", "extra.exe", "C:/another", "unexpected\\payload"],
)
def test_reject_unsafe_wheel(samples, tmp_path, extra):
    r = release(samples, "0.3.0-rc.3", extra)
    item = files.Artifact(H, r.program, r.platform)
    with pytest.raises(Fault, match="INSTALL_INTEGRITY"):
        staging.unpack(io.BytesIO(samples.data[item.key]), tmp_path / "stage", item)


def test_signed_dsh_catalog_is_independent(samples):
    r = release(samples, "0.3.0-rc.3")
    raw = samples.signed([r], dsh=True)
    for flags in [{}, {"antigravity": True}]:
        with pytest.raises(Fault):
            md.verify(raw, samples.public, **flags)
    assert md.verify(raw, samples.public, dsh=True).signed.releases == [r]
    item = files.Artifact(H, r.program, r.platform)
    assert item.url("official").startswith("https://files.pythonhosted.org/packages/")
    assert item.url("domestic").startswith("https://mirrors.aliyun.com/")
    assert item.url("official").split("/")[-1] == item.url("domestic").split("/")[-1]


def test_wheel_admission_requires_exact_managed_files(samples, tmp_path, monkeypatch):
    monkeypatch.setattr(md, "system", lambda: "linux-x64")
    monkeypatch.setattr(catalog, "wheel_supported", lambda _: True)
    candidate = release(samples, "0.3.0-rc.2")
    package = candidate.program
    assert package.wheel
    md.EMBEDDED.with_name("dsh.json").write_bytes(samples.signed([candidate], dsh=True))
    index = AccountCatalog(tmp_path, dsh=True)
    program = Program(
        H,
        tmp_path / wheel.runtime(candidate.platform),
        source="managed",
        version=package.version,
        artifact_digest=package.entry,
        wheel_package=package,
        dependencies=tuple(tmp_path / name for name in package.wheel.helpers),
    )
    monkeypatch.setattr(process, "machine", lambda: "wsl2")
    assert not index.match(H) and not approved(program, "wsl2")
    wheel_evidence(monkeypatch, candidate)
    assert index.match(H) == [candidate]
    assert approved(program, "wsl2") and dsh.supports_login(program)
    helper = next(iter(package.wheel.helpers))
    changed = package.wheel.model_copy(update={"helpers": {helper: "a" * 64}})
    for invalid in (
        replace(program, source="host"),
        replace(program, wheel_package=None),
        replace(program, artifact_digest="0" * 64),
        replace(program, dependencies=()),
        replace(program, version="0.3.0-rc.3"),
        replace(program, node=tmp_path / "node"),
        replace(
            program, wheel_package=package.model_copy(update={"checksum": "0" * 64})
        ),
        replace(program, wheel_package=package.model_copy(update={"wheel": changed})),
    ):
        assert not approved(invalid, "wsl2") and not dsh.supports(invalid)
    monkeypatch.setattr(process, "machine", lambda: "linux")
    assert not index.match(H) and not dsh.supports(program)
    assert not qualification.qualified_here(program)


async def test_dsh_install_update_restore_and_revoke(tmp_path, samples, monkeypatch):
    old = release(samples, "0.3.0-rc.2")
    new = release(samples, "0.3.0-rc.3")
    md.EMBEDDED.with_name("dsh.json").write_bytes(samples.signed([old], dsh=True))
    monkeypatch.setattr(programs, "entries", list)

    def candidate(path, managed):
        return programs.Candidate(
            path,
            None,
            path,
            "app",
            (path,),
            (path,),
            programs.stamp((path,)),
            managed.package.version,
            managed,
        )

    monkeypatch.setattr(programs, "layout", candidate)
    tested = []

    async def probe(path, _owner, _catalog, managed=None):
        assert managed is not None
        assert path.read_bytes() == ("fake dsh " + managed.package.version).encode()
        tested.append(path)
        return candidate(path, managed)

    monkeypatch.setattr(programs, "probe", probe)
    monkeypatch.setattr(versions, "probe", probe)
    jobs = SimpleNamespace(stopping=False, busy=lambda _: False, gate=asyncio.Lock())

    async def page():
        service = DshProvider(tmp_path)
        await service.check({})
        return versions.Versions(jobs, service, Login(service))

    async def check(p, expected):
        assert p.task
        await p.task
        assert p.progress.stage == "completed", p.progress
        assert p.service.selected().version == expected.program.version
        assert not p.service.connections

    p = await page()
    for r in old, new:
        item = files.Artifact(H, r.program, r.platform)
        path = files.cache_file(p.service.root, item)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(samples.data[item.key])
    assert p.snapshot().recommended == {H: old.program.version}
    p.start(H)
    first = p.task
    p.start(H)
    assert p.task is first
    await check(p, old)
    official = AsyncMock(return_value=samples.signed([new, old], 2, dsh=True))
    monkeypatch.setattr(catalog, "fetch", official)
    await p.service.catalog.check("manual")
    official.assert_awaited_once_with(
        md.CATALOG_URL.removesuffix("catalog.json") + "dsh.json"
    )
    action = p.snapshot().update
    assert action
    p.start(H, "update", action.action_id)
    await check(p, new)
    await p.service.close()
    p = await page()
    assert p.service.selected().version == new.program.version
    action = p.snapshot().rollback
    assert action
    p.start(H, "rollback", action.action_id)
    await check(p, old)
    assert tested
    official.return_value = samples.signed(
        [new],
        3,
        dsh=True,
        revoked=[
            md.Revocation(component=H, version=old.program.version, reason="stop")
        ],
    )
    await p.service.catalog.check("manual")
    assert not p.service.ready
    with pytest.raises(Fault, match="VERSION_REVOKED"):
        p.service.selected()
    await p.service.close()
    p = await page()
    assert not p.service.ready
    assert p.snapshot().current[H].revoked == "stop"
    action = p.snapshot().update or p.snapshot().rollback
    assert action
    p.start(H, "update" if p.snapshot().update else "rollback", action.action_id)
    await check(p, new)
    await p.service.close()


async def test_dsh_review_requires_its_own_approval(samples, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    before_wheel_publication(monkeypatch)
    monkeypatch.setattr(md, "system", lambda: "linux-x64")
    folder = keys(samples, tmp_path)
    original = md.EMBEDDED.read_bytes()
    candidate = release(samples, "0.3.0-rc.2")
    path = tmp_path / "sample.json"
    result = event(candidate)
    evidence(result).save(path)
    proposal = tmp_path / "proposal.json"
    args = (proposal, [(str(path), H)], [], [], False)
    with pytest.raises(ValueError):
        approve.draft(*args)
    with pytest.raises(ValueError, match="缺少账号版"):
        approve.draft(*args, ids=(H,))
    result.isolation = wheel_evidence(monkeypatch, candidate)
    for change in (
        {"cases": result.isolation.cases[:-1]},
        {"cases": [*result.isolation.cases, result.isolation.cases[0]]},
        {"release": "0" * 64},
        {"machine": "linux"},
    ):
        bad = result.model_copy(
            update={"isolation": result.isolation.model_copy(update=change)}
        )
        evidence(bad).save(path)
        with pytest.raises(ValueError, match="隔离证据"):
            approve.draft(*args, ids=(H,))
    evidence(result).save(path)
    approve.draft(*args, ids=(H,))
    digest = hashlib.sha256(proposal.read_bytes()).hexdigest()
    monkeypatch.setattr(registry, "confirm", AsyncMock())
    with pytest.raises(ValueError):
        await approve.approve(proposal, "0" * 64, folder)
    await approve.approve(proposal, digest, folder)
    assert reports.baseline(H).signed.releases == [candidate]
    first = md.EMBEDDED.with_name("dsh.first.json")
    assert first.read_bytes() == md.EMBEDDED.with_name("dsh.json").read_bytes()
    original_first = first.read_bytes()
    first.unlink()
    with pytest.raises(ValueError, match="首次签发"):
        reports.baseline(H)
    first.write_bytes(original_first)
    selected = targets.catalog(H)
    with pytest.raises(ValueError, match="插件声明"):
        await approve.verify_release(proposal, digest)
    with monkeypatch.context() as m:
        m.setattr(targets, "catalog", lambda _: replace(selected, published=True))
        await approve.verify_release(proposal, digest)
        remote = AsyncMock(return_value=original_first)
        m.setattr(catalog, "fetch", remote)
        await approve.verify_release(proposal, digest, True)
        remote.assert_awaited_once_with(
            md.CATALOG_URL.removesuffix("catalog.json") + "dsh.json"
        )
        remote.return_value = samples.signed([candidate], revision=2, dsh=True)
        with pytest.raises(ValueError, match="公开清单"):
            await approve.verify_release(proposal, digest, True)
        with pytest.raises(ValueError, match="摘要"):
            await approve.verify_release(proposal, "0" * 64)
    assert md.EMBEDDED.read_bytes() == original
    assert not md.ANTIGRAVITY.exists()
    with pytest.raises(ValueError):
        await approve.approve(proposal, digest, folder)
