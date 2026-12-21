"""One durable, rollback-resistant catalog per backend. No checks on startup."""

import asyncio
import platform as host_platform
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import httpx

from contracts import Contract
from db import Fault, execution_context, require
from harness_plugins.contracts import Release as Source
from harness_plugins.registry import BUILTINS
from private_files import is_link, write_private

from . import layout
from . import metadata as md


class Record(Contract):
    automatic: int | None = None
    success: int | None = None
    error: str | None = None
    envelope: md.Envelope


async def fetch(url: str | None = None) -> bytes:
    async with (
        asyncio.timeout(12),
        httpx.AsyncClient(trust_env=False, timeout=8, follow_redirects=False) as client,
        client.stream(
            "GET", url or md.CATALOG_URL, headers={"Accept-Encoding": "identity"}
        ) as res,
    ):
        res.raise_for_status()
        require(
            res.status_code == 200
            and res.headers.get("content-encoding", "identity") == "identity",
            "VERSION_INVALID",
            503,
        )
        buf = bytearray()
        async for part in res.aiter_bytes():
            require(len(buf) + len(part) <= md.MAX_SIZE, "VERSION_INVALID", 503)
            buf.extend(part)
        return bytes(buf)


def wheel_supported(platform: str):
    if platform not in md.WHEEL_TAGS:
        return False
    if platform.startswith("linux"):
        libc, version = host_platform.libc_ver()
        return (
            libc == "glibc"
            and bool(version)
            and md.program_version(version) >= md.program_version("2.28")
        )
    if platform.startswith("darwin"):
        version = host_platform.mac_ver()[0]
        return bool(version) and md.program_version(version) >= md.program_version("14")
    return True


class Catalog:
    def __init__(
        self, data: Path, *, release: Source | None = None, antigravity=False, dsh=False
    ):
        # Legacy callers still select a wire format. The account service only
        # passes reviewed declarations, never a filename or URL from a client.
        if release is not None:
            antigravity, dsh = release.format == 2, release.format == 3
            self.id = release.catalog_id
        else:
            self.id = "dsh" if dsh else "antigravity" if antigravity else "catalog"
        self.nonce = secrets.token_hex(32)
        self.format = 3 if dsh else 2 if antigravity else 1
        filename = self.id + "-state.json"
        self.path = data.absolute() / "harness-versions" / filename
        self.task: asyncio.Task | None = None
        self.notify: Callable[[], None] = lambda: None
        self.platform = md.system()
        self.record: Record | None = None
        self.app = ""
        self.root = b""
        self.error: str | None = None
        self.denied: dict[tuple[md.Component, str], str] = {}
        self.embedded: md.Manifest | None = None
        self.original: md.Manifest | None = None
        try:
            self.app = md.application()
            self.root = bytes.fromhex(md.PUBLIC.read_text(encoding="ascii").strip())
            embedded = layout.catalog_path(self.id)
            if self.id != "catalog" and not embedded.exists():
                self.error = "VERSION_UNSUPPORTED"
                return
            base = layout.verify(embedded.read_bytes(), self.root, self.id, self.format)
            self.embedded = base.signed
            self.denied = base.signed.denied()
            # Keep identifying the pre-receipt installations even after the last
            # original release disappears from the recommendation list.
            original = md.EMBEDDED.with_name("legacy.json")
            if self.id == "catalog" and original.is_file():
                self.original = md.verify(original.read_bytes(), self.root).signed
            self.record = Record(envelope=base)
            self._safe()
            if self.path.exists():
                if self.path.stat().st_size > 2 * md.MAX_SIZE:
                    raise ValueError
                record = Record.model_validate_json(self.path.read_bytes())
                saved = layout.verify(
                    md.canonical(record.envelope.model_dump()),
                    self.root,
                    self.id,
                    self.format,
                )
                self.denied.update(saved.signed.denied())
                # A newer app may carry a new baseline. Never erase a known revocation.
                if base.signed.revision > saved.signed.revision:
                    base.successor(saved)
                    record.envelope = base
                    self._commit(record)
                else:
                    saved.successor(base)
                    self.record = record
            self.denied = self.record.envelope.signed.denied()
        except (OSError, ValueError, Fault, RecursionError):
            # A broken local high-water record must not silently reset trust.
            self.error = "VERSION_STORAGE"

    def _safe(self):
        require(
            not is_link(self.path.parent) and not is_link(self.path),
            "VERSION_STORAGE",
            503,
        )

    def _commit(self, record: Record):
        self._safe()
        write_private(self.path, record.model_dump())
        self.record = record
        self.denied = record.envelope.signed.denied()

    @property
    def revision(self):
        return self.record.envelope.signed.revision if self.record else 0

    @property
    def unavailable(self):
        if self.error or not self.record:
            return self.error or "VERSION_INVALID"
        if not self.record.envelope.current(int(time.time())):
            return "VERSION_EXPIRED"
        return None

    def ensure(self, revision: int):
        error = self.unavailable
        if error:
            raise Fault(error, 503)
        require(self.revision == revision, "VERSION_CHANGED")

    def match(self, harness: md.Harness) -> list[md.Release]:
        spec = BUILTINS.get(harness)
        if not spec or spec.release.catalog_id != self.id:
            return []
        if spec.release.profile == "wheel" and not wheel_supported(self.platform):
            return []
        if self.unavailable or not self.record:
            return []
        return [
            r
            for r in self.record.envelope.signed.releases
            if r.harness == harness
            and r.platform == self.platform
            and r.supports(self.app)
            and not any(
                (c, p.version) in self.denied for c, p in r.components().items()
            )
        ]

    def known(self, harness: md.Harness) -> list[md.Release]:
        """Identification only. An expired or superseded list cannot authorize installs."""
        manifests = [self.original, self.embedded]
        if self.record:
            manifests.append(self.record.envelope.signed)
        return [
            r
            for m in manifests
            if m
            for r in m.releases
            if r.harness == harness and r.platform == self.platform
        ]

    async def check(self, trigger: Literal["open", "manual", "install"]):
        if self.error or not self.record:
            return
        if not self.task or self.task.done():
            now = int(time.time())
            if trigger == "open":
                if self.record.automatic and now < self.record.automatic + 86400:
                    return
                try:
                    self._commit(self.record.model_copy(update={"automatic": now}))
                except (OSError, Fault):
                    self.record.error = "VERSION_STORAGE"
                    return
            self.task = asyncio.create_task(
                self._refresh(), context=execution_context()
            )
        await asyncio.shield(self.task)

    async def _refresh(self):
        assert self.record
        updated = self.record.model_copy()
        try:
            raw = (
                await fetch()
                if self.id == "catalog"
                else await fetch(
                    md.CATALOG_URL.removesuffix("catalog.json") + self.id + ".json"
                )
            )
            incoming = layout.verify(raw, self.root, self.id, self.format)
            now = int(time.time())
            require(incoming.current(now), "VERSION_EXPIRED", 503)
            incoming.successor(updated.envelope)
            updated.envelope = incoming
            updated.success = now
            updated.error = None
        except (httpx.HTTPError, TimeoutError, OSError):
            updated.error = "VERSION_NETWORK"
        except Fault as exc:
            updated.error = exc.code
        changed = self.denied != updated.envelope.signed.denied()
        try:
            self._commit(updated)
        except (OSError, Fault):
            self.record.error = "VERSION_STORAGE"
            # Even a full disk must not allow a known unsafe version this session.
            if changed:
                self.denied.update(updated.envelope.signed.denied())
                self.error = "VERSION_STORAGE"
        if changed:
            self.notify()

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
