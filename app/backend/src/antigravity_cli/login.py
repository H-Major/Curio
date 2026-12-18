"""Explicit, expiring Google consent. Never implement OAuth or handle tokens ourselves."""

import asyncio
import re
import secrets
import shutil
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from db import Fault, execution_context, require
from private_files import is_link

from .profiles import AUTH, BUSY, CHANGED, ISOLATION, Profile, account_id, masked
from .provider import AntigravityProvider
from .runtime import Runtime, check_google, credential_home


def remove_login(root: Path, p: Profile):
    if p.method == "private":
        folder = credential_home(root, p)
        if not is_link(root) and not is_link(root.parent):
            shutil.rmtree(folder, ignore_errors=True)


class Login:
    def __init__(self, s: AntigravityProvider):
        self.s = s
        self.preview: tuple | None = None
        self.runtime: Runtime | None = None
        self.timer: asyncio.Task | None = None
        self.url: str | None = None
        self.identifier: str | None = None
        self.expired = False
        self.replace_id = None
        self.alias = ""

    @property
    def pending(self):
        return self.runtime is not None

    def state(self):
        return {
            "state": "pending"
            if self.pending
            else "expired"
            if self.expired
            else "idle",
            "url": self.url,
            "login_id": self.identifier,
        }

    async def inspect(self):
        self.preview = None
        program = self.s.selected()
        try:
            email, _ = await check_google(self.s.target, Path.home())
        except Fault as exc:
            if exc.code == AUTH:
                return {"candidate": None}
            raise
        require(program == self.s.selected(), "PROGRAM_CHANGED")
        token = secrets.token_hex(32)
        self.preview = (token, account_id(email), program.key, time.monotonic() + 180)
        return {"candidate": {"token": token, "account": masked(email)}}

    async def reuse(self, token, alias):
        preview, self.preview = self.preview, None
        if not preview:
            raise Fault(CHANGED)
        ref, expected, program, expires = preview
        require(
            secrets.compare_digest(token, ref)
            and time.monotonic() < expires
            and self.s.selected().key == program,
            CHANGED,
        )
        await check_google(self.s.target, Path.home(), expected)
        return Profile(method="host", identity=expected, alias=alias)

    async def start(self, alias, replace_id):
        s = self.s
        s.selected()
        # This flow needs an independent official credential store. A shared
        # native keychain must not be overwritten while adding another account.
        require(
            s.target.owner.platform in ("linux", "wsl2"),
            "ANTIGRAVITY_LOGIN_ISOLATION",
            409,
        )
        require(not self.pending, BUSY)
        self.preview = None
        self.expired = False
        self.identifier = uuid4().hex
        self.alias, self.replace_id = alias, replace_id
        folder = s.root / "logins" / self.identifier
        require(
            not any(is_link(p) for p in (s.root.parent, s.root, folder.parent, folder)),
            ISOLATION,
            503,
        )
        runtime = Runtime(s.target, login=folder)
        self.runtime = runtime
        try:
            proc = await runtime.start("login", "--no-browser")
            assert proc.stdout
            async with asyncio.timeout(25):
                for _ in range(10):
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    url = line.decode("utf-8", "ignore").strip()
                    if not url.startswith("https://"):
                        continue
                    parts = urlsplit(url)
                    require(
                        parts.netloc == "accounts.google.com"
                        and parts.path.startswith("/o/oauth2/")
                        and re.fullmatch(r"[!-~]{1,8192}", url),
                        AUTH,
                        503,
                    )
                    self.url = url
                    self.timer = asyncio.create_task(
                        self.expire(runtime), context=execution_context()
                    )
                    return
            raise Fault(AUTH, 503)
        except BaseException:
            await self.cancel()
            raise

    async def expire(self, runtime):
        await asyncio.sleep(300)
        async with self.s.operation:
            if self.runtime is runtime:
                self.timer = None
                await self.cancel()
                self.expired = True

    async def complete(self, identifier, code):
        runtime = self.runtime
        if (
            not runtime
            or not runtime.proc
            or not runtime.login
            or self.identifier != identifier
        ):
            raise Fault(CHANGED)
        require(re.fullmatch(r"[!-~]{1,4096}", code), "VALIDATION_ERROR", 422)
        runtime.confirm()
        proc = runtime.proc
        await asyncio.wait_for(proc.communicate((code + "\n").encode()), 45)
        require(proc.returncode == 0, AUTH, 409)
        runtime.confirm()
        email, _ = await check_google(self.s.target, runtime.login)
        return Profile(
            method="private",
            identity=account_id(email),
            alias=self.alias,
            login_id=identifier,
        )

    async def cancel(self, *, keep=False):
        timer, self.timer = self.timer, None
        if timer:
            timer.cancel()
            with suppress(asyncio.CancelledError):
                await timer
        runtime, self.runtime = self.runtime, None
        self.preview = self.url = self.identifier = self.replace_id = None
        self.expired = False
        self.alias = ""
        if runtime:
            await runtime.close()
            if not keep and runtime.login and not is_link(runtime.login.parent):
                shutil.rmtree(runtime.login, ignore_errors=True)
