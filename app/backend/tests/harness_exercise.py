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
    new = md.Release.model_validate_json((directory / "candidate.json").read_bytes())
    previous = directory / "current.json"
    old = (
        md.Release.model_validate_json(previous.read_bytes())
        if previous.is_file()
        else None
    )
    assert new.platform == md.system()
    assert old is None or (old.platform == new.platform and old.harness == new.harness)
    # Trust only this test's random, ephemeral root, never a production key.
    sample = Samples(monkeypatch, tmp_path)
    md.EMBEDDED.write_bytes(sample.signed([old or new]))
    if old:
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
    assert old is not None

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

    await independent_roundtrip(
        tmp_path,
        monkeypatch,
        "antigravity",
        programs,
        Login,
        AntigravityProvider,
        AntigravityVersions,
    )


async def test_wheel_roundtrip(tmp_path, monkeypatch):
    """Exercise the actual wheel through the same first-install and restore checks."""
    from dsh_cli import programs
    from dsh_cli.login import Login
    from dsh_cli.provider import DshProvider
    from dsh_cli.versions import Versions as DshVersions

    await independent_roundtrip(
        tmp_path,
        monkeypatch,
        "dsh",
        programs,
        Login,
        DshProvider,
        DshVersions,
    )


async def independent_roundtrip(
    tmp_path, monkeypatch, harness, programs, login, provider_cls, versions_cls
):
    directory = Path(os.environ["CURIOTREE_CANDIDATE"])
    new = md.Release.model_validate_json((directory / "candidate.json").read_bytes())
    previous = directory / "current.json"
    old = (
        md.Release.model_validate_json(previous.read_bytes())
        if previous.is_file()
        else None
    )
    sample = Samples(monkeypatch, tmp_path)
    path = (
        md.ANTIGRAVITY
        if harness == "antigravity"
        else md.EMBEDDED.with_name(harness + ".json")
    )
    path.write_bytes(sample.signed([old or new], **{harness: True}))
    monkeypatch.setattr(programs, "entries", list)
    jobs = SimpleNamespace(stopping=False, busy=lambda _: False, gate=asyncio.Lock())

    async def open_page():
        provider = provider_cls(tmp_path)
        await provider.check({})
        return versions_cls(jobs, provider, login(provider))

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
        assert release.platform == md.system() and release.harness == harness
        artifact = files.Artifact(harness, release.program, release.platform)
        destination = files.cache_file(page.service.root, artifact)
        destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        shutil.copyfile(directory / (artifact.key + ".official"), destination)
    page.start(harness)
    await finish(page, old or new)
    if old:
        monkeypatch.setattr(
            catalog,
            "fetch",
            AsyncMock(return_value=sample.signed([new, old], 2, **{harness: True})),
        )
        await page.service.catalog.check("manual")
        action = page.snapshot().update
        assert action
        page.start(harness, "update", action.action_id)
        await finish(page, new)
    await page.close()
    await page.service.close()
    page = await open_page()
    assert page.service.selected().version == new.program.version
    if old:
        action = page.snapshot().rollback
        assert action
        page.start(harness, "rollback", action.action_id)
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


async def test_managed_roundtrip(tmp_path, monkeypatch):
    """All profiles must stage and recover the actual candidate with test trust."""
    from account_programs import selection
    from account_programs.models import Selection
    from harness_plugins.registry import BUILTINS
    from harness_versions import layout, storage
    from harness_versions.models import History, Installation

    directory = Path(os.environ["CURIOTREE_CANDIDATE"])
    new = md.Release.model_validate_json((directory / "candidate.json").read_bytes())
    previous = directory / "current.json"
    old = (
        md.Release.model_validate_json(previous.read_bytes())
        if previous.exists()
        else None
    )
    assert new.platform == md.system() and (old is None or old.harness == new.harness)
    spec = BUILTINS.require(new.harness)
    root = tmp_path / "programs" / spec.id
    root.mkdir(parents=True)
    sample = Samples(monkeypatch, tmp_path)
    baseline = layout.catalog_path(spec.release.catalog_id)
    selection_state = Selection()
    index = None
    for revision, release in enumerate([old, new] if old else [new], 1):
        assert release
        for key in release.components():
            for item in staging.packages(root, release, key, "auto"):
                for route in (
                    ("official", "domestic") if item.package.mirror else ("official",)
                ):
                    archive = directory / (item.key + "." + route)
                    if archive.is_file():
                        with archive.open("rb") as stream:
                            assert item.valid(stream)
                        cached = files.cache_file(root, item)
                        cached.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        shutil.copyfile(archive, cached)
                        break
                else:
                    continue
                break
            else:
                pytest.fail("No verified candidate archive")
        baseline.write_bytes(
            sample.signed(
                [release],
                revision=revision,
                antigravity=spec.release.format == 2,
                dsh=spec.release.format == 3,
            )
        )
        index = catalog.Catalog(tmp_path, release=spec.release)
        plans = selection.plans(spec.id, index, root, selection_state)
        choice = (
            plans.candidates(plans.install_target())[0]
            if revision == 1
            else plans.switches()[0]
        )
        assert choice and choice.release == release
        async with staging.staged(
            root, index, release, choice.components, "auto", Installation()
        ) as staged:
            selection_state.history = plans.after(choice, staged)
        # Re-read both the catalog and the state from their serialized forms.
        index = catalog.Catalog(tmp_path, release=spec.release)
        selection_state = Selection.model_validate_json(
            selection_state.model_dump_json()
        )
        await storage.verify_files(root, index, selection_state.history.current.files)
    assert index
    current = selection_state.history.current
    if old:
        plans = selection.plans(spec.id, index, root, selection_state)
        rollback = plans.rollback()[0]
        assert rollback and rollback.restore
        restored = plans.after(rollback, {})
        assert restored.current == selection_state.history.previous
        await storage.verify_files(root, index, restored.current.files)
    else:
        assert not selection_state.history.previous
        retained = selection_state.model_dump_json()
        selection_state = Selection()
        assert not selection_state.history.current.files
        selection_state = Selection.model_validate_json(retained)
        await storage.verify_files(root, index, selection_state.history.current.files)
    storage.cleanup(root, selection_state.history, History(), index)
    assert not any(
        (root / "releases" / file.directory).exists() for file in current.files.values()
    )
