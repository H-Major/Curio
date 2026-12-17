"""One interactive Codex sign-in per server. CLI owns the OAuth callback."""

import asyncio
import json
import os
import re
from pathlib import Path

from codex_programs.manager import Selection
from codex_programs.paths import allowed, isolated_env
from codex_programs.probe import stop_process
from db import Fault

ANSI_RE = re.compile(rb"\x1b\[[0-9;]*[A-Za-z]")
OAUTH_URL_RE = re.compile(
    rb"https://auth\.openai\.com/oauth/authorize\?[^\s\x00-\x1f]+"
)
DEVICE_URL_RE = re.compile(rb"https://auth\.openai\.com/codex/device")
DEVICE_CODE_RE = re.compile(rb"[A-Z0-9]{4,6}-[A-Z0-9]{4,6}")
PORT_ERROR_MARKERS = (
    b"already in use",
    b"address in use",
    b"os error 98",
    b"os error 10013",
    b"os error 10048",
    b"failed to bind",
)


def host_codex_home() -> Path:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    return home if allowed(home) else Path.home() / ".codex"


def host_auth_file() -> Path:
    return host_codex_home() / "auth.json"


def has_valid_host_credentials(app_home: Path | None = None) -> bool:
    path = host_auth_file()
    if not allowed(path):
        return False
    try:
        if app_home is not None and (
            not allowed(app_home / "auth.json")
            or path.resolve() == (app_home / "auth.json").resolve()
        ):
            return False
        if not path.is_file():
            return False
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not data:
        return False
    api_key = data.get("OPENAI_API_KEY")
    if isinstance(api_key, str) and api_key.strip():
        return True
    tokens = data.get("tokens")
    if isinstance(tokens, dict):
        return any(
            isinstance(tokens.get(key), str) and bool(tokens[key].strip())
            for key in ("refresh_token", "access_token", "id_token")
        )
    return False


def initialize_credentials(home: Path) -> None:
    """Ensure CurioTree uses an isolated Codex directory without importing CLI credentials."""
    cli_home = host_codex_home()
    if (
        not allowed(home / "auth.json")
        or home.is_symlink()
        or (allowed(cli_home) and home.resolve() == cli_home.resolve())
    ):
        raise RuntimeError("CurioTree requires a separate Codex login directory")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)


def login_command(selection: Selection) -> list[str]:
    return [*selection.command(), "login", "-c", 'cli_auth_credentials_store="file"']


def device_login_command(selection: Selection) -> list[str]:
    return [
        *selection.command(),
        "login",
        "--device-auth",
        "-c",
        'cli_auth_credentials_store="file"',
    ]


class CodexLogin:
    def __init__(self, home: Path):
        self.home = home
        self.task: asyncio.Task | None = None
        self.url: str | None = None
        self.code: str | None = None
        self.state = "idle"

    def logout(self):
        # A copied OAuth session may still belong to the host CLI. Forget only
        # our local copy without sending a server-side revocation request.
        try:
            (self.home / "auth.json").unlink(missing_ok=True)
        except OSError:
            raise Fault("LOGOUT_FAILED", 503) from None

    def start(self, selection: Selection):
        if self.task and not self.task.done():
            return
        self.url = None
        self.code = None
        self.state = "pending"
        self.task = asyncio.create_task(self.run(selection))

    async def cancel(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.state = "idle"
        self.url = None
        self.code = None

    async def _run_command(self, cmd: list[str]) -> tuple[int, bool]:
        proc = None
        saw_port_error = False
        try:
            if not allowed(self.home / "auth.json"):
                raise PermissionError
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                env={**isolated_env(), "CODEX_HOME": str(self.home)},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=os.name == "posix",
            )
            assert proc.stdout
            async for raw_line in proc.stdout:
                clean = ANSI_RE.sub(b"", raw_line).strip()
                if not clean:
                    continue
                lower = clean.lower()
                if any(marker in lower for marker in PORT_ERROR_MARKERS):
                    saw_port_error = True
                if OAUTH_URL_RE.fullmatch(clean):
                    self.url = clean.decode()
                    self.code = None
                elif DEVICE_URL_RE.fullmatch(clean):
                    self.url = clean.decode()
                elif (
                    self.url == "https://auth.openai.com/codex/device"
                    and DEVICE_CODE_RE.fullmatch(clean)
                ):
                    self.code = clean.decode()
            rc = await proc.wait()
            return rc, saw_port_error
        finally:
            if proc and proc.returncode is None:
                await stop_process(proc)

    async def run(self, selection: Selection):
        try:
            async with asyncio.timeout(300):
                rc, saw_port_error = await self._run_command(login_command(selection))
                if rc != 0 and not self.url and saw_port_error:
                    self.url = None
                    self.code = None
                    rc, _ = await self._run_command(device_login_command(selection))
                self.state = "complete" if rc == 0 else "failed"
        except TimeoutError:
            self.state = "expired"
        except (OSError, ValueError, Fault):
            self.state = "failed"
        finally:
            self.url = None
            self.code = None
