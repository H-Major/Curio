"""AppContainer launch using the signed, inbox Windows PowerShell and Win32 APIs.

This module is stdlib-only so the native boundary can be verified independently
of the HTTP server. The adapter is shipped as source alongside the server.
"""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
from functools import cache
from pathlib import Path

SOURCE_DIR = Path(__file__).resolve().parent
SOURCES = ("AppContainer.cs", "LocalModel.cs")
PROGRAMS = ("CurioSandbox.exe", "LocalModel.exe")


@cache
def _source_digests(directory: Path) -> dict[str, str]:
    """Pin one committed revision or the archive's setup manifest per process."""
    root = directory.parents[3]
    if not (root / ".git").exists():
        manifest = root / ".local/windows/sandbox-sources.json"
        if manifest.is_symlink() or not manifest.is_file():
            raise ValueError("Missing Windows adapter manifest")
        records = json.loads(manifest.read_bytes())
        if not isinstance(records, dict) or records.keys() != set(SOURCES):
            raise ValueError("Invalid Windows adapter manifest")
        return records

    git = shutil.which("git.exe" if os.name == "nt" else "git")
    if not git:
        raise ValueError("Cannot verify Windows adapter checkout")
    env = {
        k: os.environ[k]
        for k in ("PATH", "SystemRoot", "HOME", "USERPROFILE", "TEMP", "TMP")
        if k in os.environ
    }
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")

    def read_git(*args: str) -> bytes:
        try:
            return subprocess.run(
                [git, "--no-replace-objects", "--git-dir=.git", *args],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=5,
            ).stdout
        except subprocess.SubprocessError as exc:
            raise ValueError("Cannot verify Windows adapter checkout") from exc

    revision = read_git("rev-parse", "--verify", "HEAD").decode("ascii").strip()
    folder = directory.relative_to(root).as_posix()
    return {
        name: hashlib.sha256(
            read_git("cat-file", "blob", f"{revision}:{folder}/{name}")
        ).hexdigest()
        for name in SOURCES
    }


def source(name: str) -> str:
    """Use the verified bytes, never re-open source from the launcher."""
    path = SOURCE_DIR / name
    if name not in SOURCES or path.is_symlink() or not path.is_file():
        raise ValueError("Invalid Windows adapter")
    expected = _source_digests(SOURCE_DIR)[name]
    code = path.read_bytes()
    if not code or hashlib.sha256(code).hexdigest() != expected:
        raise ValueError("Invalid Windows adapter")
    return code.decode()


class NotStarted(Exception):
    pass


def system() -> Path:
    return Path(os.environ["SystemRoot"]) / "System32"


def host() -> Path:
    return system() / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def host_env() -> dict:
    return {
        k: os.environ[k]
        for k in (
            "SystemRoot",
            "WINDIR",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "ProgramData",
            "ProgramFiles",
            "SystemDrive",
            "COMSPEC",
        )
        if k in os.environ
    } | {"PATH": str(system()), "PSModulePath": str(host().parent / "Modules")}


def verify_host(components: Path | None = None) -> bool:
    if not host().is_file():
        return False
    env = host_env()
    if components:
        env["CT_SIGNED"] = str(components)
    else:
        try:
            for name in SOURCES:
                source(name)
        except (OSError, ValueError):
            return False
    script = """
    $ErrorActionPreference = 'Stop'
    $files = @("$PSHOME\\powershell.exe", "$env:SystemRoot\\System32\\userenv.dll",
               "$env:SystemRoot\\System32\\kernel32.dll", "$env:SystemRoot\\System32\\icacls.exe",
               "$env:SystemRoot\\System32\\curl.exe")
    foreach ($path in $files) {
        $sig = Get-AuthenticodeSignature -LiteralPath $path
        if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { exit 1 }
    }
    if ($env:CT_SIGNED) {
        $publisher = $null
        foreach ($file in @("CurioSandbox.exe", "LocalModel.exe")) {
            $sig = Get-AuthenticodeSignature -LiteralPath (Join-Path $env:CT_SIGNED $file)
            if ($sig.Status -ne 'Valid' -or !$sig.SignerCertificate) { exit 1 }
            if ($publisher -and $publisher -ne $sig.SignerCertificate.Thumbprint) { exit 1 }
            $publisher = $sig.SignerCertificate.Thumbprint
        }
    }
    exit 0
    """
    return (
        subprocess.run(
            [
                str(host()),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ],
            cwd=system(),
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=20,
            check=False,
        ).returncode
        == 0
    )


def container_id(path: Path):
    return "Curio.OC." + hashlib.sha256(os.fsencode(path)).hexdigest()[:32]


def environment(home: Path):
    return {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "LOCALAPPDATA": str(home / "local"),
        "APPDATA": str(home / "app"),
        "TMP": str(home),
        "TEMP": str(home),
    }


async def spawn(
    binary: Path,
    args,
    env,
    home: Path,
    data: Path | None,
    *,
    fixture=False,
    manager_id: str | None = None,
    local_model=False,
    components: Path | None = None,
    antigravity=False,
    job=None,
    workspace=None,
    compute=False,
):
    restricted = job is not None
    root = home / "run"
    root.mkdir(mode=0o700, exist_ok=antigravity or restricted)
    (home / "work").mkdir(exist_ok=True)
    profile = manager_id or container_id(data or home)
    # Stage the selected executable. Never grant access to the user's CLI tree.
    if restricted:
        if components or manager_id or data or fixture or local_model or antigravity:
            raise NotStarted()
        program = binary
        if not program.is_relative_to(home) or not program.is_file():
            raise NotStarted()
        # AppContainer redirects GetTempPathW into this package directory.
        # Our synthetic LOCALAPPDATA has no profile skeleton. Prepare it before
        # granting this one container access, including for SQLite temp tables.
        temp = root / "local" / "Packages" / profile.lower() / "AC" / "Temp"
        temp.mkdir(parents=True)
    elif fixture:
        program = system() / "cmd.exe"
    elif local_model:
        program = home / "LocalModel.exe"
        if components:
            shutil.copyfile(components / PROGRAMS[1], program)
    elif manager_id:
        program = system() / "curl.exe"
    else:
        program = home / ("agy.exe" if antigravity else "opencode.exe")
        await asyncio.to_thread(shutil.copyfile, binary, program)
    env = env.copy()
    for key, value in env.items():
        if (
            not restricted
            and key not in ("OPENCODE_CONFIG", "OPENCODE_DB")
            and value.startswith(str(home))
        ):
            env[key] = str(root / Path(value).relative_to(home))
    env["SystemRoot"] = os.environ["SystemRoot"]
    if not restricted:
        env["PATH"] = str(root / "bin")
    block = "".join(f"{k}={v}\0" for k, v in sorted(env.items())) + "\0"
    params = {
        "CT_RESTRICTED": "1" if restricted else "0",
        "CT_ID": profile,
        "CT_TEMPORARY": "1" if data is None and not manager_id else "0",
        "CT_HOME": str(home),
        "CT_DATA": str(data or ""),
        "CT_PROGRAM": str(program),
        "CT_ARGS": subprocess.list2cmdline([str(program), *args]),
        "CT_ENV": base64.b64encode(block.encode("utf-16-le")).decode(),
    }
    if restricted and workspace:
        params["CT_WORK"] = str(workspace.work)
        if compute:
            params["CT_INPUTS"] = str(workspace.inputs)
            params["CT_PACKAGES"] = str(workspace.packages)
    if components:
        command = [str(components / PROGRAMS[0])]
    else:
        params["CT_ADAPTER"] = source("AppContainer.cs")
        script = (
            "$ErrorActionPreference='Stop';"
            "Add-Type -TypeDefinition $env:CT_ADAPTER;"
            "exit [CurioContainer]::Run()"
        )
        if restricted:
            # No user code before the parent has placed this launcher in its job.
            script = (
                "if ([Console]::OpenStandardInput().ReadByte() -ne 1) {exit 1};"
                + script
            )
        if local_model:
            params["CT_MODEL"] = source("LocalModel.cs")
            script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -TypeDefinition $env:CT_MODEL "
                "-OutputAssembly $env:CT_PROGRAM -OutputType ConsoleApplication;"
            ) + script
        command = [
            str(host()),
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ]
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd=system(),
        env=host_env() | params,
        stdin=-1,
        stdout=-1,
        stderr=asyncio.subprocess.DEVNULL,
        limit=2**24,
        creationflags=0x08000000,
    )
    try:
        if job is not None:
            job.attach(proc.pid)
            assert proc.stdin
            proc.stdin.write(b"\x01")
            await proc.stdin.drain()
        assert proc.stdout
        signal = await asyncio.wait_for(proc.stdout.readline(), 20)
        if signal == b"CT-START-FAILED\n":
            raise NotStarted()
        if signal != (b"CT-PRIVATE\n" if restricted else b"CT-CONTAINER\n"):
            raise RuntimeError("AppContainer startup unconfirmed")
        return proc
    except BaseException:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        raise


async def exercise(components: Path | None = None) -> bool:
    # The child must be unable to read the private sibling or alter the policy.
    with tempfile.TemporaryDirectory(prefix="ct-windows-") as temp:
        folder = Path(temp)
        private = folder / "private"
        private.write_text(secrets.token_hex(16))
        home = folder / "public"
        home.mkdir()
        config = home / "policy"
        config.write_text("original")
        proc = await spawn(
            system() / "cmd.exe",
            [
                "/d",
                "/q",
                "/c",
                "type ..\\..\\private & echo changed>..\\policy & echo valid>..\\run\\access",
            ],
            environment(home),
            home,
            None,
            fixture=True,
            components=components,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 10)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        return (
            proc.returncode == 0
            and not out.strip()
            and config.read_text() == "original"
            and (home / "run" / "access").read_text().strip() == "valid"
        )


async def request(
    identity: str,
    url: str,
    authorization: str | None,
    body: bytes | None,
    components: Path | None = None,
):
    """An authenticated loopback client in the *same* container as serve.

    Windows normally rejects inbound connections from outside an AppContainer.
    No firewall exception is necessary. Secrets go through the pipe, not argv.
    """
    import re

    if not re.fullmatch(r"http://127\.0\.0\.1:\d+/api/[a-zA-Z0-9_./-]+", url):
        raise ValueError("Invalid management address")
    config = []
    if authorization:
        config.append("header = " + json.dumps("Authorization: " + authorization))
    if body is not None:
        config.append('header = "Content-Type: application/json"')
        config.append("data-raw = " + json.dumps(body.decode(), ensure_ascii=False))
    with tempfile.TemporaryDirectory(prefix="ct-api-") as td:
        home = Path(td)
        proc = await spawn(
            system() / "curl.exe",
            [
                "--disable",
                "--silent",
                "--max-time",
                "18",
                "--noproxy",
                "*",
                "--config",
                "-",
                "--write-out",
                "%{response_code}",
                url,
            ],
            environment(home),
            home,
            None,
            manager_id=identity,
            components=components,
        )
        try:
            out, _ = await asyncio.wait_for(
                proc.communicate(("\n".join(config) + "\n").encode()), 24
            )
            if proc.returncode != 0 or not out[-3:].isdigit():
                raise OSError("Management request failed")
            return int(out[-3:]), out[:-3]
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
