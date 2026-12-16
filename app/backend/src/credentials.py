"""Only the trusted Codex CLI may rotate the application's OAuth credentials."""

import asyncio
import json
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from login import _codex_cli_command, host_auth_file, stop_process


def auth_revision(auth_file: Path):
    try:
        stat = auth_file.stat()
        return stat.st_mtime_ns, stat.st_size, stat.st_ino
    except OSError:
        return None


def snapshot(source: Path, target: Path):
    # ACP workers must never race to redeem the same rotating refresh token.
    raw = source.read_bytes()
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    tokens = data.get("tokens") if isinstance(data, dict) else None
    if isinstance(tokens, dict) and "refresh_token" in tokens:
        tokens["refresh_token"] = ""
        raw = json.dumps(data).encode()
    target.write_bytes(raw)
    target.chmod(0o400)


def refresh_due(path: Path, *, force=False) -> bool:
    try:
        if path.is_symlink() or path.resolve() == host_auth_file().resolve():
            return False
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get("OPENAI_API_KEY"):
            return False
        tokens = data.get("tokens")
        if not isinstance(tokens, dict) or not tokens.get("refresh_token"):
            return False
        if force or not data.get("last_refresh"):
            return True
        last = datetime.fromisoformat(data["last_refresh"])
        return datetime.now(UTC) - last >= timedelta(days=1)
    except (OSError, ValueError, TypeError):
        return False


def isolated_env():
    allowed = {
        "PATH",
        "HOME",
        "USER",
        "LANG",
        "SYSTEMROOT",
        "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS",
    }
    if os.name == "nt":
        allowed.update(
            (
                "TEMP",
                "TMP",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "COMSPEC",
                "PATHEXT",
            )
        )
    return {
        k: v
        for k, v in os.environ.items()
        if k.lower().endswith("_proxy") or k.upper() in allowed
    }


async def refresh_account(home: Path):
    # Use Codex's own file locking and persistence. No ACP paths, prompts or tools.
    with tempfile.TemporaryDirectory(prefix="curiotree-auth-") as cwd:
        proc = await asyncio.create_subprocess_exec(
            *_codex_cli_command(),
            "app-server",
            "-c",
            'cli_auth_credentials_store="file"',
            cwd=cwd,
            env={**isolated_env(), "CODEX_HOME": str(home.absolute())},
            stdin=-1,
            stdout=-1,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=os.name == "posix",
        )
        try:
            assert proc.stdin and proc.stdout
            async with asyncio.timeout(20):
                for i, (method, params) in enumerate(
                    (
                        (
                            "initialize",
                            {"clientInfo": {"name": "curiotree", "version": "1"}},
                        ),
                        ("account/read", {"refreshToken": True}),
                    )
                ):
                    req = {"id": i, "method": method, "params": params}
                    proc.stdin.write(json.dumps(req).encode() + b"\n")
                    await proc.stdin.drain()
                    while line := await proc.stdout.readline():
                        response = json.loads(line)
                        if not isinstance(response, dict) or response.get("id") != i:
                            continue
                        if "error" in response:
                            return
                        break
                    else:
                        return
        finally:
            if proc.returncode is None:
                await stop_process(proc)
