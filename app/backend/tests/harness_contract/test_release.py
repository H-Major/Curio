"""HP-11/12. Offline evidence only. No network, production key or program is used."""

import json
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import AsyncMock

import pytest
from scripts.harness import __main__ as cli
from scripts.harness import approve, audit, registry, reports, targets
from test_antigravity_versions import release as google
from test_dsh_versions import release as wheel
from test_harness_maintenance import (
    before_wheel_publication,
    checksum,
    event,
    evidence,
    keys,
    wheel_evidence,
)
from version_samples import Samples

from db import Fault
from harness_plugins.registry import BUILTINS, Registry
from harness_versions import metadata as md


def test_hp11_matrix_and_old_selectors(capsys):
    from isolation.platforms.catalog import BUILDS

    assert set(reports.PLATFORMS) == {b.package for b in BUILDS.values()} | {
        "linux-x64-musl"
    }
    assert cli.main(["matrix"]) == 0
    tasks = json.loads(capsys.readouterr().out)["include"]
    assert len(tasks) == len(BUILTINS.ids) * len(reports.PLATFORMS)
    assert {(task["harness"], task["platform"]) for task in tasks} == {
        (h, p) for h in BUILTINS.ids for p in reports.PLATFORMS
    }
    assert all(task["native"] != task["platform"].endswith("-musl") for task in tasks)
    for key in targets.catalogs():
        catalog = targets.catalog(key)
        # A first issuance must be marked as published in the same release.
        # The application must never treat loss of the file as a new bootstrap.
        assert catalog.published == catalog.path.is_file()
        if not catalog.published:
            assert catalog.bootstrap
    for h in ("antigravity", "dsh"):
        if not BUILTINS.get(h):
            continue
        assert cli.main(["list", "--" + h]) == 0
        old = capsys.readouterr().out
        assert cli.main(["list", "--harness", h]) == 0
        assert capsys.readouterr().out == old
    assert cli.main(["list", "--all"]) == 0
    text = capsys.readouterr().out
    assert all(h in text for h in BUILTINS.ids)


def test_hp11_hp12_registration_generates_every_platform(harness_spec):
    directory = Registry((harness_spec,))
    jobs = reports.matrix(directory)["include"]
    assert [row["harness"] for row in jobs] == [harness_spec.id] * len(
        reports.PLATFORMS
    )
    assert targets.members(harness_spec.release.catalog_id, directory) == (
        harness_spec.id,
    )
    assert reports.matrix(Registry(())) == {"include": []}
    if harness_spec.id not in BUILTINS.ids:
        with pytest.raises(KeyError):
            targets.group((harness_spec.id,))


@pytest.fixture
def fixtures(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)  # Temporary keys only.
    monkeypatch.setattr(md, "system", lambda: "linux-x64")
    samples = Samples(monkeypatch, tmp_path)
    md.ANTIGRAVITY.write_bytes(
        samples.signed([google(samples, "1.6.0")], antigravity=True)
    )
    return samples


def candidate(samples, spec):
    original = {
        "npm_pair": lambda: samples.codex("0.179.0", "2.15.0"),
        "github_cli": lambda: samples.oc("2.6.0"),
        "google_cli": lambda: google(samples, "1.6.1"),
        "wheel": lambda: wheel(samples, "0.3.0-rc.3"),
    }[spec.release.profile]()
    if spec.id != original.harness and spec.id in BUILTINS.ids:
        return md.Release.model_validate(
            {**original.model_dump(), "harness": spec.id, "app_from": md.application()}
        )
    return original


async def test_hp11_discovery_and_approval(
    harness_spec, fixtures, tmp_path, monkeypatch
):
    before_wheel_publication(monkeypatch)
    spec = harness_spec
    h = spec.id
    if spec.program.sdk:
        assert not spec.release.published
        assert not any(registry.supports(spec, p) for p in reports.PLATFORMS)
        return
    release = candidate(fixtures, spec)
    versions = event(release).versions
    monkeypatch.setattr(registry, "sources", AsyncMock(return_value={}))
    monkeypatch.setattr(registry, "latest", AsyncMock(return_value=versions))
    monkeypatch.setattr(registry, "google", AsyncMock(return_value=release.program))
    monkeypatch.setattr(
        registry, "dsh_package", AsyncMock(return_value=release.program)
    )
    assert (await registry.discover(None, spec, md.system()))[0] == versions
    if h not in BUILTINS.ids:
        # A test-only plugin can use a discovery profile, never production signing.
        with pytest.raises((KeyError, ValueError)):
            approve.draft(tmp_path / "x", [], [], [], True, ids=(h,))
        return
    # A native runner that started but skipped a prerequisite is never evidence.
    with monkeypatch.context() as native:
        native.setenv("CURIO_TEST_SECRET", "must-not-leak")

        def skipped(args, *, env, **_):
            assert "CURIO_TEST_SECRET" not in env
            assert "tests/harness_exercise.py::test_managed_roundtrip" in args
            tests = [arg for arg in args if arg.startswith("tests/")]
            # Exercise a partial result without assuming how native tests are named.
            assert len(tests) > 1
            xml = "<testsuite>" + "<testcase/>" * (len(tests) - 1)
            xml += "<testcase><skipped/></testcase></testsuite>"
            (Path(env["HOME"]) / "suite.xml").write_text(xml)
            return CompletedProcess(args, 0)

        native.setattr(audit.subprocess, "run", skipped)
        result = reports.Result(harness=h)
        audit.execute(tmp_path, release, result)
        assert result.error and not result.evidence and result.state != "passed"
    monkeypatch.setattr(registry, "candidate", AsyncMock(return_value=release))
    monkeypatch.setattr(registry, "retrieve_previous", AsyncMock())
    monkeypatch.setattr(registry, "confirm", AsyncMock())

    def execute(folder, new, result):
        assert new == release
        result.state = "passed"
        result.evidence = event(new).evidence
        if new.program.wheel:
            result.isolation = wheel_evidence(monkeypatch, new)

    monkeypatch.setattr(audit, "execute", execute)
    report = tmp_path / "reports" / h / (md.system() + ".json")
    group = spec.release.catalog_id
    key_dir = keys(fixtures, tmp_path)
    tested = [(str(report), h)]
    proposal = tmp_path / "draft"
    base = reports.baseline(group)
    await audit.audit(report, False, ids=(h,))
    with pytest.raises(ValueError):
        approve.draft(proposal, tested, [], [], False, ids=(h,))
    data = await audit.audit(report, True, ids=(h,))
    assert data.get(h, base, data.created) == release
    with pytest.raises(ValueError):
        data.get(h, base, data.created + reports.MAX_AGE + 1)
    for required in reports.REQUIRED:
        partial = data.model_copy(deep=True)
        partial.results[0].evidence.pop(required)
        with pytest.raises(ValueError):
            partial.get(h, base, data.created)
    data.commit = "0" * 40
    with pytest.raises(ValueError):
        data.get(h, base, data.created)
    approve.draft(proposal, tested, [], [], False, ids=(h,))
    with pytest.raises(ValueError):
        await approve.approve(proposal, "0" * 64, key_dir)
    assert reports.baseline(group) == base
    with monkeypatch.context() as changed:
        changed.setattr(registry, "confirm", AsyncMock(side_effect=ValueError))
        with pytest.raises(ValueError):
            await approve.approve(proposal, checksum(proposal), key_dir)
        assert reports.baseline(group) == base
    await approve.approve(proposal, checksum(proposal), key_dir)
    approved = reports.baseline(group)
    assert reports.current(approved, md.system(), h) == release
    assert (await audit.audit(report, False, ids=(h,))).results[0].state == "unchanged"
    renewal = tmp_path / "renewal"
    approve.draft(renewal, [], [], [], True, ids=(h,))
    await approve.approve(renewal, checksum(renewal), key_dir)
    renewed = reports.baseline(group)
    renewed.successor(approved)
    assert renewed.signed.releases == approved.signed.releases
    withdraw = tmp_path / "withdraw"
    approve.draft(withdraw, [], [md.digest(release.model_dump())], [], False, ids=(h,))
    await approve.approve(withdraw, checksum(withdraw), key_dir)
    withdrawn = reports.baseline(group)
    withdrawn.successor(renewed)
    assert release not in withdrawn.signed.releases
    assert withdrawn.signed.denied() == approved.signed.denied()
    revoke = tmp_path / "revoke"
    approve.draft(
        revoke,
        [],
        [],
        [[spec.program.entry, release.program.version, "test"]],
        False,
        ids=(h,),
    )
    await approve.approve(revoke, checksum(revoke), key_dir)
    final = reports.baseline(group)
    assert (spec.program.entry, release.program.version) in final.signed.denied()
    if group != targets.SHARED:
        path = targets.catalog(group).path
        with pytest.raises(Fault):
            targets.catalog(targets.SHARED).verify(path.read_bytes())
        path.write_bytes(b"invalid")
        with pytest.raises(Fault):
            reports.baseline(group)
        path.unlink()
        with pytest.raises(ValueError):
            reports.baseline(group)


async def test_hp11_shared_draft_conflict(fixtures, tmp_path, monkeypatch):
    folder = keys(fixtures, tmp_path)
    files = []
    for h in targets.members(targets.SHARED):
        file = tmp_path / h
        report = file.with_suffix(".json")
        evidence(event(candidate(fixtures, BUILTINS.require(h)))).save(report)
        approve.draft(file, [(str(report), h)], [], [], False, ids=(h,))
        files.append(file)
    monkeypatch.setattr(registry, "confirm", AsyncMock())
    await approve.approve(files[0], checksum(files[0]), folder)
    base = reports.baseline()
    with pytest.raises(ValueError):
        await approve.approve(files[1], checksum(files[1]), folder)
    assert reports.baseline() == base
    assert fixtures.initial[1] in base.signed.releases


@pytest.mark.parametrize("published", [False, True])
def test_hp11_all_targets_continue_on_error(tmp_path, fixtures, monkeypatch, published):
    runtime = wheel(fixtures, "0.3.0-rc.3")
    if not published:
        before_wheel_publication(monkeypatch)
    elif BUILTINS.get("dsh"):
        catalog = targets.catalog("dsh")
        raw = fixtures.signed([runtime], dsh=True)
        catalog.path.write_bytes(raw)
        catalog.first.write_bytes(raw)

    async def discover(client, spec, platform):
        if spec.release.format == 2:
            raise ValueError("private")
        if spec.release.format == 1:
            release = next(r for r in fixtures.initial if r.harness == spec.id)
            return event(release).versions, None
        return {spec.id: runtime.program.version}, runtime.program

    monkeypatch.setattr(registry, "discover", discover)
    monkeypatch.setattr(registry, "sources", AsyncMock(return_value={}))
    folder = tmp_path / "reports"
    assert (
        cli.main(["audit", "--all", "--platform", md.system(), "--output", str(folder)])
        == 1
    )
    for h in BUILTINS.ids:
        result = reports.Report.read(folder / h / (md.system() + ".json")).results
        assert len(result) == 1 and result[0].harness == h
        if h == "dsh":
            assert result[0].state == ("unchanged" if published else "pending")
    summary = tmp_path / "summary.md"
    assert cli.main(["summary", "--all", str(folder), "--output", str(summary)]) == 1
    text = summary.read_text()
    assert all(
        f"| {platform} | {h} |" in text
        for h in BUILTINS.ids
        for platform in reports.PLATFORMS
    )
    assert (
        "private" not in text
        and "未通过" in text
        and "未测试" in text
        and "无新版" in text
    )
