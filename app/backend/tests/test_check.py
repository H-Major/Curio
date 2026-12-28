"""Selection and execution boundaries for the repository's offline test command."""

import ast
import subprocess

from scripts import check


def test_worktree_and_base_include_both_sides_of_renames(tmp_path, monkeypatch):
    for key in (
        "GIT_DIR",
        "GIT_INDEX_FILE",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
    ):
        monkeypatch.delenv(key, raising=False)

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "commit.gpgsign", "false")
    git("config", "core.hooksPath", "no-hooks")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.test")
    for name in ("old.py", "committed.py", "local.py"):
        (tmp_path / name).write_text("old")
    git("add", ".")
    git("commit", "-qm", "base")
    (tmp_path / "committed.py").write_text("changed")
    git("commit", "-qam", "next")
    git("mv", "old.py", "renamed.py")
    (tmp_path / "local.py").unlink()
    (tmp_path / "新增 file.vue").touch()
    paths = {"old.py", "renamed.py", "local.py", "新增 file.vue"}
    assert check.changes(None, tmp_path) == paths
    assert check.changes("HEAD~1", tmp_path) == paths | {"committed.py"}


def test_scopes_resolve_and_protect_sensitive_changes():
    plan = check.Plan()
    for suite in [*check.BACK_RULES.values(), *check.GROUPS.values()]:
        plan.add(suite)
    for names in check.FRONT_RULES.values():
        plan.add(check.Suite(frontend=names))
    assert len(list(plan.commands())) == 3
    for item in plan.backend:
        file, _, function = item.partition("::")
        if function:
            tree = ast.parse((check.ROOT / check.BACK / file).read_bytes())
            assert function in {
                n.name
                for n in tree.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
    selected = check.Plan()
    for name in (
        "identity/security.py",
        "isolation/egress.py",
        "personal_credentials/vault.py",
        "site_recovery/service.py",
    ):
        selected.select("app/backend/src/" + name)
    assert {
        "tests/test_identity_security.py",
        "tests/test_isolation_egress.py",
        "tests/test_personal_credentials.py",
        "tests/test_site_recovery.py",
    } <= selected.backend
    packages = check.Plan()
    packages.select(".github/workflows/release.yml")
    packages.select("packaging/runtime_assets.py")
    ((folder, command),) = list(packages.commands())
    assert folder == "." and "packaging/tests" in command
    packages.select("app/backend/src/frontend_build.py")
    assert packages.packaging and "tests/test_frontend.py" in packages.backend

    selected.select("app/backend/src/new_subsystem/file.py")
    assert "*" in selected.backend


def test_small_checks_are_local_and_propagate_failures(monkeypatch):
    calls = []

    def run(cmd, *, cwd, check):
        calls.append((cwd, cmd))
        return subprocess.CompletedProcess(cmd, 7)

    monkeypatch.setattr(check.subprocess, "run", run)
    assert check.main(["docs/说明.md"]) == 0
    assert check.main(["--plan", "--full"]) == 0
    assert not calls
    assert (
        check.main(
            [
                "app/frontend/src/lib/accentTheme.ts",
                "app/frontend/tests/components/appearance.test.ts",
            ]
        )
        == 7
    )
    ((cwd, cmd),) = calls
    assert cwd == check.ROOT / check.FRONT
    assert cmd[1:] == ["test", "tests/components/appearance.test.ts"]
