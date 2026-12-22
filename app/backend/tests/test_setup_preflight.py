"""Account setup stays offline during program preflight, even on an upgraded host."""

import ast
import os
import subprocess
import sys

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
    monkeypatch.setattr(prepare_codex, "NODE_22_22_2", "f" * 64)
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
    assert b"Metadata only" in result.stdout and b"(qualified)" in result.stdout
    assert all(h.encode() + b":" in result.stdout for h in BUILTINS.ids)
    assert b"sentinel" not in result.stdout + result.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="systemd service installer")
def test_service_setup_binds_once_and_rejects_another_instance(tmp_path, monkeypatch):
    from scripts.harness import setup_hq

    data = tmp_path / "instance"
    monkeypatch.setattr(setup_hq.helpers, "installed", lambda: None)
    first, busy = setup_hq.binding(data)
    assert first and not busy
    with setup_hq.closing(setup_hq.SystemStore(data).open()):
        assert setup_hq.binding(data) == (first, False)
    trust = setup_hq.helpers.Trust(
        instance=first,
        service_uid=1,
        runner_uid=2,
        signer_uid=3,
        signer="1" * 64,
        runner="2" * 64,
    )
    monkeypatch.setattr(setup_hq.helpers, "installed", lambda: trust)
    with pytest.raises(SystemExit):
        setup_hq.binding(tmp_path / "other")
    assert setup_hq.binding(data) == (first, False)


@pytest.mark.skipif(sys.platform != "linux", reason="systemd service installer")
def test_service_package_never_installs_links_or_escaping_paths(tmp_path):
    from io import BytesIO
    from zipfile import ZipFile, ZipInfo

    from scripts.harness.install_hq import unpack

    link = ZipInfo("bin/node")
    link.external_attr = 0o120777 << 16
    for invalid in (link, "app/../../outside", "/bin/other"):
        bundle = BytesIO()
        with ZipFile(bundle, "w") as archive:
            archive.writestr(invalid, b"outside")
        with pytest.raises(SystemExit):
            unpack(bundle, tmp_path)
    assert not list(tmp_path.iterdir())
