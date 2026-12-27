"""Identify a native CLI before use. Detection never authorizes an account."""

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from codex_programs.paths import fingerprint, safe_file, search_dirs, unchanged
from codex_programs.probe import native
from db import Fault, require
from harness_plugins import versions as observed_versions
from harness_versions import storage
from harness_versions.catalog import Catalog
from harness_versions.models import File
from local_programs import Programs, Target

from .client import Client
from .profiles import HARNESS, MISSING, VERSION, Selection, Settings
from .runtime import Runtime

EXE = "agy.exe" if os.name == "nt" else "agy"


@dataclass(frozen=True)
class Candidate:
    binary: Path
    version: str
    key: str
    source: Literal["app", "manual", "path"]
    managed: File | None = None

    @property
    def current(self):
        return unchanged(self.binary, self.key)

    def selection(self):
        return Selection(
            fingerprint=self.key,
            source=self.source,
            path=str(self.binary) if self.source == "manual" else "",
        )

    def public(self):
        return {
            "candidate_id": self.key,
            "source": self.source,
            "path": str(self.binary),
            "version": self.version,
        }


def installed():
    if os.name == "nt" and os.getenv("LOCALAPPDATA"):
        yield Path(os.environ["LOCALAPPDATA"]) / "agy" / "bin" / EXE


def entries():
    yield from installed()
    if os.name != "nt":
        yield Path.home() / ".local/bin" / EXE
    for directory in search_dirs():
        yield directory / EXE


def inspect_binary(entry: Path):
    binary = safe_file(entry)
    key = fingerprint(binary)
    native(binary, b"Antigravity ACP Server", b"oauth-personal", b"gemini-api-key")
    return binary, key


async def probe(
    entry: Path,
    owner: Programs,
    catalog: Catalog,
    source: Literal["app", "manual", "path"],
    managed: File | None = None,
):
    try:
        binary, key = await asyncio.to_thread(inspect_binary, entry)
        target = Target(owner, HARNESS)
        await target.select(binary)
        async with asyncio.timeout(25):
            version = observed_versions.observed(
                await Runtime(target).output("--version", timeout=10),
                "agy",
                "antigravity",
            )
            known = observed_versions.comparable(version)
            require(known is None or known.release >= (1, 5, 30), VERSION, 422)
            require((HARNESS, version) not in catalog.denied, "VERSION_REVOKED", 503)
            require(
                managed is None or managed.package.version == version,
                "INSTALL_VERSION_MISMATCH",
                503,
            )
            client = Client(Runtime(target), version)
            try:
                await client.start()
            finally:
                await client.close()
        require(unchanged(binary, key) and not target.changed, "PROGRAM_CHANGED")
        return Candidate(binary, version, key, source, managed)
    except (FileNotFoundError, PermissionError):
        raise Fault(MISSING, 422) from None
    except Fault:
        raise
    except TimeoutError:
        raise Fault("PROGRAM_TIMEOUT", 503) from None
    except Exception:  # noqa: BLE001 - No native messages or paths in an error.
        raise Fault(VERSION, 422) from None


async def discover(
    root: Path,
    settings: Settings,
    owner: Programs,
    catalog: Catalog,
    *,
    manual: str | None = None,
):
    """Return all eligible approved/path candidates without choosing one implicitly."""
    paths: list[tuple[Path, Literal["app", "manual", "path"], File | None]] = []
    result: dict[str, Candidate] = {}
    error = None
    managed = settings.history.current.files.get(HARNESS)
    if manual is not None:
        path = Path(manual)
        require(
            path.is_absolute() and not any(ord(c) < 32 for c in manual),
            "VALIDATION_ERROR",
            422,
        )
        paths.append((path, "manual", None))
    else:
        selected = settings.selection
        if selected and selected.source == "manual":
            paths.append((Path(selected.path), "manual", None))
        if managed:
            try:
                await storage.verify_files(root, catalog, {HARNESS: managed})
                paths.append(
                    (storage.entry(root, HARNESS, managed.directory), "app", managed)
                )
            except Fault as exc:
                error = exc.code
        paths.extend((p, "path", None) for p in entries())
    for path, source, managed in paths:
        try:
            actual = safe_file(path)
            if not managed:
                require(not actual.is_relative_to(root), "INSTALL_INTEGRITY", 503)
            if fingerprint(actual) in result:
                continue
            item = await probe(actual, owner, catalog, source, managed)
            result[item.key] = item
        except (OSError, ValueError, RuntimeError):
            if manual is not None:
                raise Fault(MISSING, 422) from None
        except Fault as exc:
            error = error or exc.code
            if manual is not None:
                raise
    return result, error or MISSING
