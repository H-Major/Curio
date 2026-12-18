"""Opt-in, disposable candidate runner called only by scripts.harness.audit."""

import asyncio
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_codex_native import verify_stream
from test_harness_versions import connection
from version_samples import Samples

from codex_programs import discovery
from harness_versions import catalog, files, staging
from harness_versions import metadata as md
from opencode.provider import OpenCodeAcpProvider
from opencode.versions import Versions

pytest_plugins = ("test_codex_native",)


@pytest.fixture
def pair(tmp_path, monkeypatch):
    directory = Path(os.environ["CURIOTREE_CANDIDATE"])
    old, new = [
        md.Release.model_validate_json((directory / f"{name}.json").read_bytes())
        for name in ("current", "candidate")
    ]
    assert new.platform == old.platform == md.system() and new.harness == old.harness
    # Trust only this test's random, ephemeral root, never a production key.
    sample = Samples(monkeypatch, tmp_path)
    md.EMBEDDED.write_bytes(sample.signed([old]))
    monkeypatch.setattr(
        catalog, "fetch", AsyncMock(return_value=sample.signed([new, old], 2))
    )
    monkeypatch.setattr(discovery, "cli_locations", list)
    monkeypatch.setattr(discovery, "search_dirs", list)
    monkeypatch.setattr(discovery, "LEGACY", tmp_path / "not-installed")
    monkeypatch.setattr(discovery, "EXPERIMENT", tmp_path / "none")
    monkeypatch.setattr(discovery, "desktops", AsyncMock(return_value=[]))
    monkeypatch.setattr("opencode.provider.locate", lambda *_: None)
    return directory, old, new, sample


async def test_candidate_roundtrip(tmp_path, pair):
    directory, old, new, _ = pair

    async def open_page():
        if old.harness == "codex":
            page = connection(tmp_path)
            await page.programs.check()
            return page
        provider = OpenCodeAcpProvider(tmp_path)
        await provider.check({})
        jobs = SimpleNamespace(
            stopping=False, busy=lambda _: False, gate=asyncio.Lock()
        )
        return Versions(jobs, provider, AsyncMock())

    async def verify(page, release):
        assert page.task
        await asyncio.wait_for(page.task, 180)
        assert page.progress.stage == "completed", page.progress
        assert {k: x.version for k, x in page.snapshot().current.items()} == {
            k: p.version for k, p in release.components().items()
        }
        if release.harness == "codex":
            assert page.programs.selection.valid()
        else:
            assert not page.service.enabled
            if page.service.target.owner.component.status != "ready":
                pytest.skip("Native system isolation component unavailable")
            assert page.service.target.plan.mode == "sandbox"

    page = await open_page()
    root = page.plans().root
    for release in (old, new):
        for key in release.components():
            sources = [
                (item, directory / (item.key + "." + source))
                for item in staging.packages(root, release, key, "auto")
                for source in (
                    ("official", "domestic") if item.package.mirror else ("official",)
                )
            ]
            for item, archive in sources:
                if not archive.is_file():
                    continue
                with archive.open("rb") as stream:
                    if not item.valid(stream):
                        continue
                destination = files.cache_file(root, item)
                destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                if not destination.exists():
                    shutil.copyfile(archive, destination)
                break
            else:
                pytest.fail("No verified archive available for the roundtrip")
    target = "cli" if old.harness == "codex" else "opencode"
    page.start(target)
    await verify(page, old)
    await page.plans().catalog.check("manual")
    update = page.snapshot().update
    assert update
    page.start(target, "update", update.action_id)
    await verify(page, new)
    await page.close()
    page = await open_page()
    assert page.snapshot().current[target].version == new.program.version
    rollback = page.snapshot().rollback
    assert rollback
    page.start(target, "rollback", rollback.action_id)
    await verify(page, old)
    await page.close()


async def test_candidate_codex_stream(pair, tmp_path, monkeypatch, offline_responses):
    _, _, candidate, sample = pair
    md.EMBEDDED.write_bytes(sample.signed([candidate]))
    await verify_stream(tmp_path, monkeypatch, offline_responses)


async def test_antigravity_roundtrip(tmp_path, monkeypatch):
    """Real checked package in an empty application, no account and no network."""
    from antigravity_cli import programs
    from antigravity_cli.login import Login
    from antigravity_cli.provider import AntigravityProvider
    from antigravity_cli.versions import Versions as AntigravityVersions

    directory = Path(os.environ["CURIOTREE_CANDIDATE"])
    new = md.Release.model_validate_json((directory / "candidate.json").read_bytes())
    previous = directory / "current.json"
    old = (
        md.Release.model_validate_json(previous.read_bytes())
        if previous.is_file()
        else None
    )
    sample = Samples(monkeypatch, tmp_path)
    md.ANTIGRAVITY.write_bytes(sample.signed([old or new], antigravity=True))
    monkeypatch.setattr(programs, "entries", list)
    jobs = SimpleNamespace(stopping=False, busy=lambda _: False, gate=asyncio.Lock())

    async def open_page():
        provider = AntigravityProvider(tmp_path)
        await provider.check({})
        return AntigravityVersions(jobs, provider, Login(provider))

    async def finish(page, expected):
        assert page.task
        await asyncio.wait_for(page.task, 180)
        assert page.progress.stage == "completed", page.progress
        assert page.service.ready and not page.service.connections
        assert page.service.target.plan.mode == "sandbox"
        assert page.service.selected().version == expected.program.version

    page = await open_page()
    for release in [old, new]:
        if not release:
            continue
        assert release.platform == md.system() and release.harness == "antigravity"
        artifact = files.Artifact("antigravity", release.program, release.platform)
        destination = files.cache_file(page.service.root, artifact)
        destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copyfile(directory / (artifact.key + ".official"), destination)
    page.start("antigravity")
    await finish(page, old or new)
    if old:
        monkeypatch.setattr(
            catalog,
            "fetch",
            AsyncMock(return_value=sample.signed([new, old], 2, antigravity=True)),
        )
        await page.service.catalog.check("manual")
        action = page.snapshot().update
        assert action
        page.start("antigravity", "update", action.action_id)
        await finish(page, new)
    await page.close()
    await page.service.close()
    page = await open_page()
    assert page.service.selected().version == new.program.version
    if old:
        action = page.snapshot().rollback
        assert action
        page.start("antigravity", "rollback", action.action_id)
        await finish(page, old)
    else:
        selected = page.service.selected()
        await page.service.choose(None)
        await page.service.scan()
        assert (
            not page.service.ready and page.service.candidates[selected.key] == selected
        )
        await page.service.choose(selected)
        assert page.service.ready
    await page.close()
    await page.service.close()
