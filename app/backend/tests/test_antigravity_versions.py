"""Independent trust, installer, update and restore for Antigravity."""

import asyncio
import hashlib
import io
import os
import tarfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from scripts.harness import approve, registry, reports
from test_harness_maintenance import event, evidence, keys
from version_samples import Samples

from antigravity_cli import programs, versions
from antigravity_cli.login import Login
from antigravity_cli.provider import AntigravityProvider
from codex_programs.paths import fingerprint
from db import Fault
from harness_versions import catalog, files, staging
from harness_versions import metadata as md

H = "antigravity"


def archive(binary, entries=("antigravity",)):
    blob = io.BytesIO()
    with tarfile.open(fileobj=blob, mode="w:gz") as tf:
        for path in entries:
            item = tarfile.TarInfo(path)
            item.size = len(binary)
            item.mode = 0o755
            tf.addfile(item, io.BytesIO(binary))
    return blob.getvalue()


def release(samples, version):
    binary = ("fake agy " + version).encode()
    data = binary if os.name == "nt" else archive(binary)
    pkg = md.Package(
        version=version,
        build="1234567890123456",
        origin="google",
        size=len(data),
        checksum=hashlib.sha512(data).hexdigest(),
        entry=hashlib.sha256(binary).hexdigest(),
        mirror=False,
    )
    samples.data[pkg.key] = data
    return md.Release(
        harness=H,
        platform=md.system(),
        app_from=md.application(),
        app_until="1.0.0",
        data_format=1,
        capability="antigravity-acp-v1",
        program=pkg,
        adapter=None,
    )


@pytest.fixture
def samples(monkeypatch, tmp_path):
    return Samples(monkeypatch, tmp_path)


@pytest.mark.parametrize("platform", reports.PLATFORMS)
async def test_google_metadata_reconstructs_only_expected_official_urls(
    samples, platform
):
    pkg = release(samples, "1.6.0").program
    url = files.google_path(platform, pkg.version, str(pkg.build))

    def response(request, url=url):
        if request.method == "HEAD":
            assert str(request.url) == url
            return httpx.Response(200, headers={"content-length": str(pkg.size)})
        assert str(request.url).startswith(registry.GOOGLE)
        return httpx.Response(
            200, json={"url": url, "version": pkg.version, "sha512": pkg.checksum}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        found = await registry.google(client, platform)
    assert found.model_copy(update={"entry": pkg.entry}) == pkg
    artifact = files.Artifact(H, found, platform)
    assert artifact.url("official") == url
    with pytest.raises(Fault):
        artifact.url("domestic")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: response(
                req, url.replace("storage.googleapis.com", "other.example")
            )
        )
    ) as client:
        with pytest.raises(ValueError, match="unexpected Google path"):
            await registry.google(client, platform)


@pytest.mark.parametrize(
    "entries", [(), ("../../bad",), ("antigravity", "extra"), ("other",)]
)
def test_google_single_safe_executable_only(tmp_path, samples, entries):
    item = files.Artifact(H, release(samples, "1.6.0").program, "linux-x64")
    with pytest.raises(Fault, match="INSTALL_INTEGRITY"):
        staging.unpack(
            io.BytesIO(archive(b"sample", entries)), tmp_path / "stage", item
        )


async def test_separate_review_requires_matching_evidence_and_preserves_old_list(
    samples, tmp_path, monkeypatch
):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    from dataclasses import replace

    from scripts.harness import targets

    # Replay first issuance, before the catalog was bundled.
    folder = keys(samples, tmp_path)
    lookup = targets.catalog

    def before_publication(key):
        selected = lookup(key)
        return replace(selected, published=False) if key == H else selected

    monkeypatch.setattr(targets, "catalog", before_publication)
    v1 = md.EMBEDDED.read_bytes()
    r = release(samples, "1.6.0")
    path = tmp_path / "report.json"
    evidence(event(r)).save(path)
    proposal = tmp_path / "proposal.json"
    args = (proposal, [(str(path), H)], [], [], False)
    with pytest.raises(ValueError):
        approve.draft(*args)
    approve.draft(*args, ids=(H,))
    digest = hashlib.sha256(proposal.read_bytes()).hexdigest()
    monkeypatch.setattr(registry, "confirm", AsyncMock())
    with pytest.raises(ValueError):
        await approve.approve(proposal, "0" * 64, folder)
    assert not md.ANTIGRAVITY.exists()
    await approve.approve(proposal, digest, folder)
    assert reports.baseline(H).signed.releases == [r]
    assert md.EMBEDDED.read_bytes() == v1
    assert reports.baseline().signed.format == 1
    with pytest.raises(Fault):
        md.verify(md.ANTIGRAVITY.read_bytes(), samples.public)
    with pytest.raises(Fault):
        md.verify(v1, samples.public, antigravity=True)
    with pytest.raises(ValueError):
        await approve.approve(proposal, digest, folder)


async def test_google_install_update_restore_and_revoke(tmp_path, samples, monkeypatch):
    old = release(samples, "1.5.30")
    new = release(samples, "1.6.0")
    md.ANTIGRAVITY.write_bytes(samples.signed([old], antigravity=True))
    monkeypatch.setattr(programs, "entries", list)
    tested = []

    async def probe(path, _owner, _catalog, source, managed=None):
        assert source == "app" and managed is not None
        assert path.read_bytes() == ("fake agy " + managed.package.version).encode()
        tested.append(path)
        return programs.Candidate(
            path, managed.package.version, fingerprint(path), source, managed
        )

    monkeypatch.setattr(programs, "probe", probe)
    monkeypatch.setattr(versions, "probe", probe)
    jobs = SimpleNamespace(stopping=False, busy=lambda _: False, gate=asyncio.Lock())

    async def page():
        service = AntigravityProvider(tmp_path)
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
    official = AsyncMock(return_value=samples.signed([new, old], 2, antigravity=True))
    monkeypatch.setattr(catalog, "fetch", official)
    await p.service.catalog.check("manual")
    official.assert_awaited_once_with(md.ANTIGRAVITY_URL)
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
        antigravity=True,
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


def test_embedded_signatures_use_distinct_formats_and_journals(tmp_path):
    public = bytes.fromhex(md.PUBLIC.read_text().strip())
    legacy = md.verify(md.EMBEDDED.read_bytes(), public)
    google = md.verify(md.ANTIGRAVITY.read_bytes(), public, antigravity=True)
    assert legacy.signed.format == 1 and google.signed.format == 2
    assert all(r.harness != H for r in legacy.signed.releases)
    assert all(
        r.harness == H and r.program.origin == "google" and r.program.build
        for r in google.signed.releases
    )
    a, b = catalog.Catalog(tmp_path), catalog.Catalog(tmp_path, antigravity=True)
    assert (
        a.path != b.path and a.embedded == legacy.signed and b.embedded == google.signed
    )
    with pytest.raises(Fault):
        md.verify(md.ANTIGRAVITY.read_bytes(), public)
    with pytest.raises(Fault):
        md.verify(md.EMBEDDED.read_bytes(), public, antigravity=True)
