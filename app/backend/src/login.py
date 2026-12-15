"""One interactive Codex sign-in per server. CLI owns the OAuth callback."""

import asyncio
import os
import re
import shutil
import signal
from contextlib import suppress
from pathlib import Path

from db import ROOT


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
    def __init__(self):
        self.task: asyncio.Task | None = None
        self.url: str | None = None
        self.state = "idle"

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
                env={**os.environ, "CODEX_HOME": str(Path.home() / ".codex")},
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
