"""Account setup stays offline during program preflight, even on an upgraded host."""

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from version_samples import Samples

import prepare_codex
from account_programs.qualification import SIGNED_X64
from db import ROOT, Fault
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md

SCRIPT = ROOT / "src/prepare_harnesses.py"


def test_three_platforms_and_mirrors_keep_the_real_preflight():
    imports = {
        node.module
        for node in ast.walk(ast.parse(SCRIPT.read_bytes()))
        if isinstance(node, ast.ImportFrom)
    }
    assert "harness_versions" in imports
    assert not any((name or "").startswith("codex_programs") for name in imports)
    for platform, suffix in (("linux", "sh"), ("macos", "sh"), ("windows", "ps1")):
        folder = ROOT.parents[1] / "scripts" / platform
        setup = (folder / f"setup.{suffix}").read_text()
        mirror = (folder / f"setup-cn.{suffix}").read_text()
        launch = (folder / f"dev.{suffix}").read_text()
        assert "CURIO_PROVIDER" in launch and "registered" in launch
        assert f"setup.{suffix}" in mirror
        assert setup.count("prepare_harnesses.py") == 1
        assert "localhost" in setup and "app/backend/README.md" in setup
        assert "CURIO_DATA" not in setup + mirror
        if platform == "windows":
            assert "'run', '--no-sync', 'python', 'src\\prepare_harnesses.py'" in setup
        else:
            assert "uv run --no-sync python src/prepare_harnesses.py" in setup


def test_preflight_checks_release_trust_and_qualification(monkeypatch, tmp_path):
    samples = Samples(monkeypatch, tmp_path)
    cli, cli_sha, _, acp, acp_sha = SIGNED_X64["codex"]
    assert acp
    pair = samples.codex(cli, acp)
    assert pair.adapter
    pair = pair.model_copy(
        update={
            "platform": "linux-x64",
            "program": pair.program.model_copy(update={"entry": cli_sha}),
            "adapter": pair.adapter.model_copy(update={"entry": acp_sha}),
        }
    )
    valid = samples.signed([pair])
    md.EMBEDDED.write_bytes(valid)
    # An old signed recommendation alone is not native execution evidence.
    monkeypatch.setattr("account_programs.repository.bundled", dict)
    with pytest.raises(ValueError, match="no qualified"):
        prepare_codex.prepare()
    monkeypatch.setattr("account_programs.qualification.SANDBOX_ABI", 1)
    assert prepare_codex.prepare() == (cli, acp)
    key = md.PUBLIC.read_bytes()
    md.PUBLIC.write_bytes(key + b" " * 128 + b"invalid")
    with pytest.raises(ValueError):
        prepare_codex.prepare()
    md.PUBLIC.write_bytes(key)
    md.EMBEDDED.write_bytes(valid.replace(cli_sha.encode(), b"a" * 64))
    with pytest.raises(Fault, match="VERSION_INVALID"):
        prepare_codex.prepare()
    for component in ("cli", "adapter"):
        revoked = [
            {
                "component": component,
                "version": pair.components()[component].version,
                "reason": "test",
            }
        ]
        md.EMBEDDED.write_bytes(samples.signed([pair], revoked=revoked))
        with pytest.raises(ValueError):
            prepare_codex.prepare()
    md.EMBEDDED.write_bytes(samples.signed([pair], expires=samples.now - 1))
    with pytest.raises(ValueError):
        prepare_codex.prepare()
    for wrong in (
        pair.model_copy(update={"app_from": "0.99.0"}),
        pair.model_copy(update={"platform": "linux-arm64"}),
        samples.codex("0.180.0", "2.15.0").model_copy(update={"platform": "linux-x64"}),
    ):
        md.EMBEDDED.write_bytes(
            samples.signed([wrong, pair] if wrong.program.version != cli else [wrong])
        )
        with pytest.raises(ValueError):
            prepare_codex.prepare()
    md.EMBEDDED.write_bytes(valid)
    from dataclasses import replace

    from isolation.platforms.catalog import NODE

    monkeypatch.setitem(
        NODE, pair.platform, replace(NODE[pair.platform], digest="f" * 64)
    )
    with pytest.raises(ValueError):
        prepare_codex.prepare()


# Installed only in the child process. Keep a record even if the application
# catches an attempted operation and returns a successful exit code.
GUARD = """
import os
import sys
marker = open(os.environ["TEST_AUDIT"], "w", encoding="utf-8", buffering=1)
print("started", file=marker)
traps = tuple(os.path.normcase(os.environ[name]) for name in ("HOME", "TEST_DATA", "TEST_BIN"))

def reject(event):
    print(event, file=marker)
    raise PermissionError(event)

def check(path):
    if isinstance(path, (str, bytes, os.PathLike)):
        absolute = os.path.normcase(os.path.abspath(os.fsdecode(path)))
        if any(absolute == base or absolute.startswith(base + os.sep) for base in traps):
            reject("unexpected file access")

def audit(event, args):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.bind", "subprocess.Popen",
                 "os.system", "os.exec", "os.posix_spawn", "os.spawn"):
        reject(event)
    if event in ("open", "os.mkdir", "os.scandir", "os.listdir", "os.remove", "os.rename"):
        check(args[0])

def guarded(original):
    def call(path, *args, **kwargs):
        check(path)
        return original(path, *args, **kwargs)
    return call

sys.addaudithook(audit)
os.stat = guarded(os.stat)
os.lstat = guarded(os.lstat)
"""


@pytest.mark.parametrize("explicit", [False, True])
def test_real_setup_command_does_not_consume_host_or_instance(tmp_path, explicit):
    home, data, binaries = (tmp_path / name for name in ("home", "instance", "bin"))
    for folder in (home, data, binaries):
        folder.mkdir()
    for path in (
        data / "learning.sqlite3",
        data / "codex-programs" / "preferences.json",
        home / ".codex" / "auth.json",
        home / ".local/share/Curio/learning.sqlite3",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"sentinel")
    for name in ("codex", "codex-acp", "node", "opencode"):
        executable = binaries / (name + (".exe" if os.name == "nt" else ""))
        executable.write_bytes(b"sentinel")
        executable.chmod(0o700)
    marker = tmp_path / "audit"
    (tmp_path / "sitecustomize.py").write_text(GUARD)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "WINDIR", "LANG"}
    }
    env.update(
        PATH=str(binaries),
        TEST_BIN=str(binaries),
        TEST_DATA=str(data),
        HOME=str(home),
        USERPROFILE=str(home),
        LOCALAPPDATA=str(home),
        APPDATA=str(home),
        XDG_DATA_HOME=str(home / ".local/share"),
        CODEX_HOME=str(home / ".codex"),
        CURIO_PORT="invalid-if-settings-loaded",
        PYTHONPATH=str(tmp_path),
        TEST_AUDIT=str(marker),
    )
    if explicit:
        env["CURIO_DATA"] = str(data)
    result = subprocess.run(
        [sys.executable, "-B", str(SCRIPT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert marker.read_text().splitlines() == ["started"]
    assert result.returncode == 0, result.stderr
    assert b"Metadata only" in result.stdout
    # Offline preflight reflects the current set of reviewed combinations.
    # Adding a later native report can change qualification without installation.
    assert any(label in result.stdout for label in (b"(qualified)", b"(not qualified)"))
    assert all(h.encode() + b":" in result.stdout for h in BUILTINS.ids)
    assert b"sentinel" not in result.stdout + result.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="Linux executable digest")
def test_reviewed_node_repair_without_global_install(tmp_path, monkeypatch):
    import node_runtime as runtime

    tools = tmp_path / "tools"
    source = tmp_path / "system"
    source.mkdir()
    node = source / "node"
    node.write_bytes(b"approved")
    monkeypatch.setattr(runtime.app_paths, "writable_tools_dir", lambda: tools)
    monkeypatch.setattr(runtime.app_paths, "packaged", lambda: False)
    monkeypatch.setattr(runtime, "verified_bundled_node", lambda _: None)
    monkeypatch.setattr(runtime, "NODE", Path("bin/node"))
    monkeypatch.setattr(runtime, "LINUX_X64", runtime.digest(node))
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    monkeypatch.setattr(runtime.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(runtime.os, "get_exec_path", lambda: [str(source)])
    monkeypatch.setattr(runtime.shutil, "which", lambda _: "npm")
    monkeypatch.setattr(
        runtime, "download", lambda *_: pytest.fail("unexpected download")
    )
    installed = runtime.ensure()
    assert installed != node
    installed.write_bytes(b"broken")
    assert runtime.ensure().read_bytes() == node.read_bytes() == b"approved"
    node.unlink()
    assert runtime.ensure() == installed


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ZIP and path limits")
def test_node_repair_removes_deep_archive_members(tmp_path, monkeypatch):
    import zipfile

    import node_runtime as runtime

    tools = tmp_path / "中文 安装目录"
    tools.mkdir()
    monkeypatch.setattr(runtime.app_paths, "writable_tools_dir", lambda: tools)
    monkeypatch.setattr(runtime.app_paths, "packaged", lambda: False)
    monkeypatch.setattr(runtime, "verified_bundled_node", lambda _: None)
    monkeypatch.setattr(runtime.platform, "machine", lambda: "AMD64")
    payload = tmp_path / "node.exe"
    payload.write_bytes(b"test node")
    monkeypatch.setitem(runtime.EXECUTABLES, "win-x64", runtime.digest(payload))
    archive = tmp_path / "node.zip"
    prefix = f"node-v{runtime.VERSION}-win-x64/"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.write(payload, prefix + "node.exe")
        stream.writestr(prefix + "npm.cmd", b"test npm")
        stream.writestr(prefix + "node_modules/" * 21 + "deep.js", b"nested")
    checksum = runtime.digest(archive)
    monkeypatch.setitem(runtime.ARCHIVES, "win-x64", checksum)
    archive.rename(tools / (checksum + ".archive"))
    binary = runtime.ensure()
    binary.write_bytes(b"damaged")
    assert runtime.ensure().read_bytes() == payload.read_bytes()
    assert [f for f in tools.iterdir() if f.is_dir()] == [binary.parent]


def test_setup_and_native_execution_target_the_same_architectures():
    import node_runtime
    from isolation.platforms.catalog import BUILDS

    packages = {build.package for build in BUILDS.values()}
    assert packages == {"linux-x64", "linux-arm64", "windows-x64", "windows-arm64", "darwin-arm64"}
    assert {
        key.replace("win-", "windows-") if key.startswith("win-") else key
        for key in node_runtime.ARCHIVES
    } == packages


def test_windows_acceptance_nodes_are_collectable():
    # Catch deleted or renamed tests before handing the script off to Windows.
    script = ROOT.parents[1] / "scripts/windows/check-native.ps1"
    targets = re.findall(
        r"'(app/backend/tests/[^']+?\.py)(?:::(\w+))?'", script.read_text()
    )
    assert targets
    for name, function in targets:
        source = ROOT.parents[1] / name
        assert source.is_file(), name
        if function:
            module = ast.parse(source.read_bytes())
            assert function in {
                item.name
                for item in module.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            }, (name, function)
