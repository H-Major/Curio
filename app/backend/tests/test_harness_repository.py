"""Only disposable local Git remotes, no project or instance credentials."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from account_programs import inventory, qualification, repository, version_git
from account_programs.compatibility import component_intervals, interval
from account_programs.execution import Combo, Resolver, combo
from account_programs.models import Program
from harness_plugins.registry import BUILTINS


def sample(version, digest="f"):
    return Program(
        "opencode", Path("cli"), version=version, artifact_digest=digest * 64
    )


def test_repository_projects_verified_points_without_crossing_layouts(monkeypatch, legacy_program_evidence):
    from isolation import process

    records = repository.decode(repository.PATH.read_bytes())
    assert {point.harness_id for point in records.values()} >= {
        "opencode",
        "antigravity",
        "dsh",
        "codex",
    }
    high = sample("3.10.0")
    record = Combo.model_validate(combo(high, "wsl2"))
    batch = [r for r in records.values() if r.harness_id != "opencode"] + [
        record,
        record,
    ]
    encoded = repository.encode(batch)
    assert repository.encode(reversed(batch)) == encoded
    with pytest.raises(ValueError):
        repository.decode(
            encoded.replace(b'"max_version": "3.10.0"', b'"max_version": "9.99.0"', 1)
        )

    points = repository.project(repository.decode(encoded).values())
    monkeypatch.setattr(repository, "bundled", lambda: points)
    catalog = SimpleNamespace(denied=set(), known=lambda h: [])
    ledger = SimpleNamespace(
        now=1,
        tested={},
        resolver=Resolver(),
        programs=SimpleNamespace(catalog={key: catalog for key in BUILTINS.ids}),
    )
    for host in ("linux", "wsl2"):
        monkeypatch.setattr(process, "machine", lambda host=host: host)
        assert ledger.resolver.resolve(high, host, 1)[1] == ["repository"]
        assert not qualification.approved(replace(high, artifact_digest="a" * 64), host)
        bounds = interval(ledger, "opencode", host, sample("3.9.0"), confirmed=True)
        assert bounds and bounds.covered and bounds.upper == high.version
        codex = BUILTINS.require("codex")
        limits = component_intervals(ledger, codex, host)
        for _, item in repository.current(host, codex.id):
            adapter = next(part for part in item.components if part.role == "adapter")
            assert inventory.adapter_version(catalog, adapter.sha256) == adapter.version
            assert limits["adapter"][1]
        assert {record.layout for _, record in repository.current(host, "dsh")} == {
            "wheel",
            "npm_tree",
        }
    catalog.denied.add(("opencode", high.version))
    assert not interval(ledger, "opencode", "linux", high)
    assert not qualification.approved(high, None)
    monkeypatch.setattr(qualification, "SANDBOX_ABI", 2)
    assert not qualification.approved(high, "linux")
    assert not interval(ledger, "opencode", "linux", high)


def test_local_manifest_without_git_is_idempotent_and_preserves_invalid_data(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(version_git, "CHECKOUT", tmp_path)
    path = tmp_path / version_git.MANIFEST
    path.parent.mkdir(parents=True)
    record = Combo.model_validate(combo(sample("3.10.0"), "linux"))
    path.write_bytes(repository.encode([]))
    version_git.record_local(record)
    version_git.record_local(record)
    assert path.read_bytes() == repository.encode([record])
    path.write_bytes(b"broken")
    with pytest.raises(ValueError):
        version_git.record_local(record)
    assert path.read_bytes() == b"broken"


def test_local_commit_never_includes_pending_manifest_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(version_git, "CHECKOUT", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    git = version_git.git
    git("init")
    git("config", "user.name", "Curio test")
    git("config", "user.email", "test@example.invalid")
    path = tmp_path / version_git.MANIFEST
    path.parent.mkdir(parents=True)
    path.write_bytes(repository.encode([]))
    git("add", version_git.MANIFEST)
    git("commit", "-m", "base")
    pending, accepted = [
        Combo.model_validate(combo(sample(v), "linux")) for v in ("3.1.0", "3.2.0")
    ]
    path.write_bytes(repository.encode([pending]))
    with pytest.raises(ValueError, match="already edited"):
        version_git.record_local(accepted)
    assert path.read_bytes() == repository.encode([pending, accepted])
    assert git("show", f":{version_git.MANIFEST}") == repository.encode([])
    assert git("rev-list", "--count", "HEAD").strip() == b"1"


def test_git_publishes_only_one_record_and_preserves_other_commits(
    tmp_path, monkeypatch
):
    checkout = tmp_path / "developer"
    checkout.mkdir()
    monkeypatch.setattr(version_git, "CHECKOUT", checkout)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    git = version_git.git
    git("init", "--bare", str(tmp_path / "origin.git"))
    git("init")
    git("symbolic-ref", "HEAD", "refs/heads/main")
    git("config", "user.name", "Curio test")
    git("config", "user.email", "test@example.invalid")
    git("remote", "add", "origin", str(tmp_path / "origin.git"))
    path = checkout / version_git.MANIFEST
    path.parent.mkdir(parents=True)
    path.write_bytes(repository.encode([]))
    git("add", version_git.MANIFEST)
    git("commit", "-m", "base")
    git("push", "origin", "main")
    (checkout / "private").write_text("private")
    git("add", "private")
    git("commit", "-m", "unpublished")
    path.write_text("local edit")
    git("add", version_git.MANIFEST)
    index = git("write-tree")
    original = git("rev-parse", "HEAD")
    target = version_git.destination()
    first, second = [
        Combo.model_validate(combo(sample(v), "wsl2")) for v in ("3.7.0", "3.12.0")
    ]
    push = version_git.publish
    push(first, target)
    first_head, records = version_git.fetch(target)
    assert list(records.values()) == [first]
    assert git("ls-tree", "-r", "--name-only", first_head).decode().splitlines() == [
        version_git.MANIFEST
    ]
    push(first, target)
    assert version_git.fetch(target)[0] == first_head
    push(second, target)
    head, records = version_git.fetch(target)
    assert git("rev-parse", head + "^").decode().strip() == first_head
    assert len(records) == 2 and second in records.values()
    assert git("write-tree") == index and git("rev-parse", "HEAD") == original
    assert path.read_text() == "local edit"
    git("remote", "set-url", "origin", str(tmp_path / "other.git"))
    with pytest.raises(ValueError, match="origin changed"):
        push(second, target)
