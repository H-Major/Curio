"""Credential-free, offline compatibility checks. Never run a shell or an npm shim."""

import asyncio
import hashlib
import json
import mmap
import os
import signal
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

from harness_plugins import versions as observed_versions

from .paths import ARCH, safe_file, search_dirs

# Authenticode checks can take longer than the local CLI handshake on Windows.
AUTHENTICODE_TIMEOUT = 30


def native(path: Path, *markers: bytes):
    """Check the binary format and architecture before any possible WSL interop."""
    with safe_file(path).open("rb") as f:
        header = f.read(64)
        if len(header) != 64:
            raise ValueError
        if sys.platform == "linux":
            ok = header.startswith(b"\x7fELF\x02\x01") and header[18:20] == {
                "x64": b"\x3e\x00",
                "arm64": b"\xb7\x00",
            }.get(ARCH)
        elif sys.platform == "win32":
            f.seek(int.from_bytes(header[60:64], "little"))
            ok = header.startswith(b"MZ") and f.read(6) == {
                "x64": b"PE\0\0\x64\x86",
                "arm64": b"PE\0\0\x64\xaa",
            }.get(ARCH)
        else:
            cpu = {"x64": 0x1000007, "arm64": 0x100000C}.get(ARCH)
            if header[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
                stride = 20 if header[3] == 190 else 32
                count = min(16, int.from_bytes(header[4:8], "big"))
                f.seek(8)
                ok = cpu in [
                    int.from_bytes(f.read(stride)[:4], "big") for _ in range(count)
                ]
            else:
                ok = (
                    header[:4] == b"\xcf\xfa\xed\xfe"
                    and int.from_bytes(header[4:8], "little") == cpu
                )
        if not ok:
            raise ValueError
        if markers:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as binary:
                if not all(binary.find(marker) >= 0 for marker in markers):
                    raise ValueError


def node_runtime() -> Path:
    for location in search_dirs():
        with suppress(OSError, ValueError, RuntimeError):
            path = safe_file(location / ("node.exe" if os.name == "nt" else "node"))
            native(path)
            return path
    raise FileNotFoundError


async def stop_process(proc: asyncio.subprocess.Process):
    with suppress(ProcessLookupError):
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                "/PID",
                str(proc.pid),
                "/T",
                "/F",
                stdout=-3,
                stderr=-3,
            )
            await killer.wait()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()


async def run(
    *args: str | Path,
    cwd: Path,
    payload: bytes = b"",
    initialize: bool = False,
    paired_cli: Path | None = None,
    timeout: float = 6,
) -> bytes:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() in {"SYSTEMROOT", "WINDIR", "LANG", "LC_ALL", "SYSTEMDRIVE"}
    }
    env.update(
        # Every probe invokes an absolute program. Do not let startup discover
        # git, package managers or another CLI via the user's PATH.
        PATH=str(cwd / "no-external-programs"),
        GIT_ALLOW_PROTOCOL="",
        GIT_TERMINAL_PROMPT="0",
        HOME=str(cwd),
        USERPROFILE=str(cwd),
        CODEX_HOME=str(cwd),
        XDG_CONFIG_HOME=str(cwd),
        APPDATA=str(cwd),
        LOCALAPPDATA=str(cwd),
        CODEX_DISABLE_UPDATE_CHECK="1",
        CODEX_PATH=str(cwd / "no-fallback"),
    )
    if initialize or paired_cli:
        # This local stdio handshake never needs a remote service.
        env.update(HTTP_PROXY="http://127.0.0.1:0", HTTPS_PROXY="http://127.0.0.1:0")
    if paired_cli:
        env.update(
            CODEX_PATH=str(paired_cli),
            CODEX_CONFIG='{"sandbox_mode":"read-only","check_for_update_on_startup":false}',
        )
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=cwd,
        env=env,
        stdin=-1,
        stdout=-1,
        stderr=-3,
        start_new_session=os.name == "posix",
    )
    try:
        async with asyncio.timeout(timeout):
            assert proc.stdin and proc.stdout
            if payload:
                proc.stdin.write(payload)
                await proc.stdin.drain()
            output = bytearray()
            if initialize or paired_cli:
                # EOF can stop App Server before it has read the first request.
                # Complete the handshake in sequence, including the acknowledgement.
                while line := await proc.stdout.readline():
                    output.extend(line)
                    if len(output) > 262144:
                        raise ValueError
                    reply = json.loads(line)
                    if isinstance(reply, dict) and reply.get("id") == 1:
                        if paired_cli:
                            return bytes(output)
                        proc.stdin.write(b'{"method":"initialized","params":{}}\n')
                        await proc.stdin.drain()
                        break
            proc.stdin.close()
            while block := await proc.stdout.read(16384):
                output.extend(block)
                if len(output) > 262144:
                    raise ValueError
            if await proc.wait() != 0:
                raise ValueError
            return bytes(output)
    finally:
        # App Server can exit before a background sync command does. A process
        # group on POSIX belongs to this probe even after its leader has exited.
        if os.name == "posix" or proc.returncode is None:
            await stop_process(proc)


async def check_cli(path: Path, *, managed_version: str | None = None) -> str:
    await asyncio.to_thread(
        native,
        path,
        b"codex-cli",
        b"account/read",
        b"cli_auth_credentials_store",
        b"sandbox_mode",
    )
    with tempfile.TemporaryDirectory(prefix="curio-probe-") as temp:
        root = Path(temp)
        version = managed_version or observed_versions.observed(
            await run(path, "--version", cwd=root), "codex-cli", "codex"
        )
        if b"--device-auth" not in await run(path, "login", "--help", cwd=root):
            raise ValueError
        payload = b'{"id":1,"method":"initialize","params":{"clientInfo":{"name":"curio","version":"1"}}}\n'
        output = await run(
            path,
            "app-server",
            "-c",
            'cli_auth_credentials_store="file"',
            "-c",
            "features.plugins=false",
            "-c",
            "features.apps=false",
            "-c",
            "check_for_update_on_startup=false",
            cwd=root,
            payload=payload,
            initialize=True,
        )
        for line in output.splitlines():
            reply = json.loads(line)
            if not isinstance(reply, dict) or reply.get("id") != 1:
                continue
            result = reply.get("result")
            if (
                isinstance(result, dict)
                and result.get("userAgent")
                and result.get("platformOs", sys.platform)
                in {
                    sys.platform,
                    {"win32": "windows", "darwin": "macos"}.get(
                        sys.platform, sys.platform
                    ),
                }
            ):
                return version
        raise ValueError


async def check_adapter(
    path: Path, entries: dict[str, str] | None = None
) -> tuple[str, Path | None]:
    if path.suffix.lower() in {".js", ".mjs"}:
        with path.open("rb") as file:
            version = (entries or {}).get(
                hashlib.file_digest(file, "sha256").hexdigest()
            )
            if not version:
                raise ValueError
        node = node_runtime()
        with tempfile.TemporaryDirectory(prefix="curio-node-") as temp:
            await run(node, "--check", path, cwd=Path(temp))
        return version, node
    # A standalone release must support external CLI selection; never run wrappers.
    await asyncio.to_thread(native, path, b"CODEX_PATH", b"codex-acp", b"auth/status")
    with tempfile.TemporaryDirectory(prefix="curio-adapter-") as temp:
        version = await run(path, "--version", cwd=Path(temp))
        return observed_versions.observed(version, "codex-acp"), None


async def check_pair(cli: Path, adapter: list[str]):
    """An isolated ACP handshake, without copying credentials or sending prompts."""
    request = {
        "jsonrpc": "2.0",
        "method": "initialize",
        "id": 1,
        "params": {"protocolVersion": 1, "clientCapabilities": {}},
    }
    with tempfile.TemporaryDirectory(prefix="curio-pair-") as folder:
        raw = await run(
            *adapter,
            cwd=Path(folder),
            payload=json.dumps(request).encode() + b"\n",
            paired_cli=cli,
        )
    for line in raw.splitlines():
        reply = json.loads(line)
        if isinstance(reply, dict) and reply.get("id") == 1:
            result = reply.get("result")
            if (
                isinstance(result, dict)
                and result.get("protocolVersion") == 1
                and isinstance(result.get("agentCapabilities"), dict)
            ):
                return
    raise ValueError("incompatible ACP")
