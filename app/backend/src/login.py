"""One interactive Codex sign-in per server. CLI owns the OAuth callback."""

import asyncio
import json
import os
import re
import shutil
import signal
import tempfile
from contextlib import suppress
from pathlib import Path

from db import ROOT, Fault


def initialize_credentials(home: Path) -> None:
    """Directory creation is the one-time import marker, even after sign-out."""
    cli_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    if home.is_symlink() or home.resolve() == cli_home.resolve():
        raise RuntimeError("CurioTree requires a separate Codex login directory")
    try:
        home.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        if not home.is_dir():
            raise
        return

    try:
        raw = (cli_home / "auth.json").read_bytes()
        auth = json.loads(raw)
    except (OSError, ValueError):
        return
    if not isinstance(auth, dict) or not auth:
        return
    # Preserve the CLI's file format. ACP verifies the account on connection.
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        path = Path(tmp) / "auth.json"
        path.write_bytes(raw)
        path.chmod(0o600)
        path.replace(home / "auth.json")


def login_command() -> list[str]:
    # Never execute a path supplied by an HTTP client for account sign-in.
    script = ROOT / "node_modules/@openai/codex/bin/codex.js"
    node = shutil.which("node")
    if script.is_file() and node:
        command = [node, str(script)]
    else:
        binary = shutil.which("codex") or str(Path.home() / ".local/bin/codex")
        command = [binary]
    return [*command, "login", "-c", 'cli_auth_credentials_store="file"']


class CodexLogin:
    def __init__(self, home: Path):
        self.home = home
        self.task: asyncio.Task | None = None
        self.url: str | None = None
        self.state = "idle"

    def logout(self):
        # A copied OAuth session may still belong to the host CLI. Forget only
        # our local copy without sending a server-side revocation request.
        try:
            (self.home / "auth.json").unlink(missing_ok=True)
        except OSError:
            raise Fault("LOGOUT_FAILED", 503) from None

    def start(self):
        if self.task and not self.task.done():
            return
        self.state = "pending"
        self.task = asyncio.create_task(self.run())

    async def cancel(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.state = "idle"
        self.url = None

    async def run(self):
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *login_command(),
                env={**os.environ, "CODEX_HOME": str(self.home)},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=os.name == "posix",
            )
            async with asyncio.timeout(300):
                assert proc.stdout
                async for line in proc.stdout:
                    if re.fullmatch(
                        rb"https://auth\.openai\.com/oauth/authorize\?[^\s\x00-\x1f]+",
                        line.strip(),
                    ):
                        self.url = line.strip().decode()
                self.state = "complete" if await proc.wait() == 0 else "failed"
        except TimeoutError:
            self.state = "expired"
        except (OSError, ValueError):
            self.state = "failed"
        finally:
            self.url = None
            if proc and proc.returncode is None:
                await stop_process(proc)


async def stop_process(proc: asyncio.subprocess.Process):
    with suppress(ProcessLookupError):
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                "taskkill.exe",
                "/PID",
                str(proc.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()
