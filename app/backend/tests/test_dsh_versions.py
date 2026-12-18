"""Independent test trust, bounded extraction, switching and rollback for dsh."""

import asyncio
import hashlib
import io
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from scripts.harness import approve, registry, reports
from test_harness_maintenance import event, evidence, keys
from version_samples import Samples

from db import Fault
from dsh_cli import programs, versions
from dsh_cli.login import Login
from dsh_cli.provider import DshProvider
from harness_versions import catalog, files, staging, wheel
from harness_versions import metadata as md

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
    folder = keys(samples, tmp_path)
    original = md.EMBEDDED.read_bytes()
    candidate = release(samples, "0.3.0-rc.2")
    path = tmp_path / "sample.json"
    evidence(event(candidate)).save(path)
    proposal = tmp_path / "proposal.json"
    args = (proposal, [(str(path), H)], [], [], False)
    with pytest.raises(ValueError):
        approve.draft(*args)
    approve.draft(*args, dsh=True)
    digest = hashlib.sha256(proposal.read_bytes()).hexdigest()
    monkeypatch.setattr(registry, "confirm", AsyncMock())
    with pytest.raises(ValueError):
        await approve.approve(proposal, "0" * 64, folder)
    await approve.approve(proposal, digest, folder)
    assert reports.baseline(dsh=True).signed.releases == [candidate]
    assert md.EMBEDDED.read_bytes() == original
    assert not md.ANTIGRAVITY.exists()
    with pytest.raises(ValueError):
        await approve.approve(proposal, digest, folder)
