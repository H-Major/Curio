"""Identity inputs, bounded password work and process-local sliding windows."""

import asyncio
import hashlib
import hmac
import math
import os
import re
import secrets
import threading
import unicodedata
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

from db import Fault, require

_LOCAL = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]{1,64}")
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
# 32 bytes produce 43 unpadded characters. The two low bits must be zero.
_SECRET = re.compile(r"[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]")


def normalize_email(raw: str) -> tuple[str, str]:
    email = raw.strip()
    local, _, domain = email.partition("@")
    labels = domain.split(".")
    require(
        email.isascii()
        and len(email) <= 254
        and _LOCAL.fullmatch(local)
        and not local.startswith(".")
        and not local.endswith(".")
        and ".." not in local
        and len(labels) >= 2
        and all(_LABEL.fullmatch(label) for label in labels)
        and not labels[-1].isdigit(),
        "VALIDATION_ERROR",
        422,
    )
    return email, email.lower()


@lru_cache(maxsize=1)
def _load_list(path: Path, modified: int, size: int) -> frozenset[bytes]:
    # The host can supply one SHA-256 hex digest per NFC password. No network.
    if not 0 < size <= 16 * 1024 * 1024:
        raise ValueError
    rows = path.read_bytes().splitlines()
    if not all(re.fullmatch(rb"[a-fA-F0-9]{64}", line) for line in rows):
        raise ValueError
    return frozenset(bytes.fromhex(line.decode("ascii")) for line in rows)


def _blocked(value: str) -> bool:
    simple = value.strip().casefold()
    if len(set(simple)) <= 1 or simple in {
        "correct horse battery staple",
        "correcthorsebatterystaple",
        "thisismypassword",
        "qwertyuiopasdfghjkl",
        "qwertyuiopasdfghjklzxcvbnm",
    }:
        return True
    if simple.isdigit():
        if simple in "1234567890" * 14 or simple in "0987654321" * 14:
            return True
    elif re.fullmatch(
        r"(?:password|qwerty|admin|letmein|welcome|iloveyou|curio|[0-9!@#$%])+",
        simple,
    ):
        return True
    if configured := os.getenv("CURIO_PASSWORD_BLOCKLIST"):
        path = Path(configured)
        try:
            info = path.stat()
            hashes = _load_list(path, info.st_mtime_ns, info.st_size)
        except (OSError, ValueError):
            raise Fault("SERVICE_UNAVAILABLE", 503) from None
        return hashlib.sha256(value.encode()).digest() in hashes
    return False


def new_password(
    email_key: str, password: str, confirm: str, *, registration: bool = False
) -> str:
    value = unicodedata.normalize("NFC", password)
    require(
        (8 if registration else 15) <= len(value) <= 128
        and value == unicodedata.normalize("NFC", confirm)
        and not re.search(r"[\ud800-\udfff]", value)
        and value.casefold() != email_key
        and not _blocked(value),
        "VALIDATION_ERROR",
        422,
    )
    return value


def token() -> str:
    return secrets.token_urlsafe(32)


def digest(purpose: str, raw: str) -> bytes:
    if not _SECRET.fullmatch(raw):
        return b""
    return hashlib.sha256(
        # Frozen digest domain prefix for persisted session/code hashes.
        b"CurioTree\0" + purpose.encode() + b"\0" + raw.encode()
    ).digest()


class RateLimit(Fault):
    def __init__(self, retry_after: float = 1):
        super().__init__("RATE_LIMITED", 429)
        self.retry_after = max(1, math.ceil(retry_after))


class Passwords:
    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ct-password")
        self._slots = threading.BoundedSemaphore(10)
        self._hasher = PasswordHasher(
            time_cost=3, memory_cost=65536, parallelism=1, type=Type.ID
        )
        self._placeholder = self._pool.submit(self._hasher.hash, token()).result()

    async def _run[T](self, work: Callable[[], T]) -> T:
        if not self._slots.acquire(blocking=False):
            raise RateLimit()
        try:
            job = self._pool.submit(work)
        except RuntimeError:
            self._slots.release()
            raise Fault("SERVICE_UNAVAILABLE", 503) from None
        # Keep the slot until the actual work ends, even on HTTP cancellation.
        job.add_done_callback(lambda _: self._slots.release())
        return await asyncio.shield(asyncio.wrap_future(job))

    async def hash(self, password: str) -> str:
        return await self._run(lambda: self._hasher.hash(password))

    async def verify(self, phc: str | None, raw: str) -> tuple[bool, str | None]:
        def check() -> tuple[bool, str | None]:
            value = unicodedata.normalize("NFC", raw)
            try:
                self._hasher.verify(phc or self._placeholder, value)
            except (VerificationError, InvalidHashError, UnicodeError):
                return False, None
            if not phc:
                return False, None
            if self._hasher.check_needs_rehash(phc):
                return True, self._hasher.hash(value)
            return True, None

        return await self._run(check)

    def close(self):
        self._pool.shutdown(wait=True)


@dataclass(slots=True)
class _Window:
    times: deque[float] = field(default_factory=deque)
    expires: float = 0
    pending: int = 0


class Limiter:
    """Single event loop. No client-supplied key ever enters storage in clear."""

    def __init__(self, secret: bytes, clock: Callable[[], float]):
        self._secret = hmac.digest(secret, b"Curio:rate-limits:v1", "sha256")
        self._clock = clock
        self._windows: dict[bytes, _Window] = {}
        self._next_sweep = 0.0

    def _window(self, scope: str, value: str, seconds: int, now: float) -> _Window:
        if now >= self._next_sweep:
            self._next_sweep = now + 30
            self._windows = {
                k: w for k, w in self._windows.items() if w.pending or w.expires > now
            }
        key = hmac.digest(
            self._secret, scope.encode() + b"\0" + value.encode(), "sha256"
        )
        if key not in self._windows:
            if len(self._windows) >= (16384 if scope == "control" else 15360):
                raise RateLimit(self._next_sweep - now)
            self._windows[key] = _Window()
        window = self._windows[key]
        while window.times and window.times[0] <= now - seconds:
            window.times.popleft()
        return window

    def _take(self, scope: str, value: str, limit: int, seconds: int = 60):
        now = self._clock()
        window = self._window(scope, value, seconds, now)
        if len(window.times) >= limit:
            raise RateLimit(window.times[0] + seconds - now)
        window.times.append(now)
        window.expires = now + seconds

    def probe(self, site: str):
        self._take("probe", site, 2400)

    def auth(self, site: str, source: str | None = None):
        now = self._clock()
        # Check as a group. Rejecting a single noisy source must not exhaust
        # the global allowance of other sites or users.
        budgets = [("auth", "", 120), ("site", site, 120)]
        if source:
            budgets.append(("source", source, 30))
        checked = []
        for scope, key, limit in budgets:
            window = self._window(scope, key, 60, now)
            if len(window.times) >= limit:
                raise RateLimit(window.times[0] + 60 - now)
            checked.append(window)
        for window in checked:
            window.times.append(now)
            window.expires = now + 60

    def issue(self, admin_id: str, kind: Literal["invite", "recovery"]):
        self._take(kind, admin_id, 30, 3600)

    def request(
        self, user_id: str, kind: Literal["read", "write", "control", "ws", "stream"]
    ):
        limit, seconds = {
            "read": (600, 60),
            "write": (120, 60),
            "control": (120, 60),
            "ws": (10, 1),
            "stream": (120, 1),
        }[kind]
        self._take(kind, user_id, limit, seconds)

    @contextmanager
    def attempt(self, email_key: str | None):
        now = self._clock()
        seconds = 600 if email_key is None else 900
        window = self._window("failure", email_key or "", seconds, now)
        failed = len(window.times)
        # Reserve attempts before awaiting Argon2, so parallel requests cannot
        # exceed the threshold. During backoff allow only one new trial.
        if failed >= 5:
            if email_key is None:
                raise RateLimit(window.times[0] + seconds - now)
            delay = min(900, 30 * 2 ** min(5, failed - 5))
            if now < window.times[-1] + delay:
                raise RateLimit(window.times[-1] + delay - now)
        if window.pending >= max(1, 5 - failed):
            raise RateLimit()
        window.pending += 1
        try:
            yield
        except Fault as exc:
            if 400 <= exc.status < 500 and exc.status != 429:
                window.times.append(self._clock())
                window.expires = window.times[-1] + seconds
            raise
        finally:
            window.pending -= 1
