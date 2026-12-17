"""Publish only checked releases. A failed attempt never replaces the active selection."""

import asyncio
import errno
import shutil
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from db import Fault, require

from . import artifacts
from .discovery import PROBE_ERRORS, inspect, release_entry
from .download import download
from .models import Installation, Source


def failure_code(exc: Exception):
    if isinstance(exc, Fault):
        return exc.code
    if isinstance(exc, PermissionError):
        return "INSTALL_PERMISSION"
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "INSTALL_SPACE"
    if isinstance(exc, (httpx.HTTPError, TimeoutError)):
        return "INSTALL_NETWORK"
    return "INSTALL_FAILED"


@asynccontextmanager
async def staged(
    root: Path,
    packages: list[artifacts.Artifact],
    source: Source,
    progress: Installation,
):
    """Hold descriptors from download to extraction and stage off the active path."""
    artifacts.private_dir(root)
    artifacts.private_dir(root / "releases")
    progress.total = sum(item.size for item in packages)
    # Keep the two packages independent, including when one was already cached.
    folders: list[Path] = []
    try:
        with ExitStack() as stack:
            streams = [
                (item, stack.enter_context(artifacts.open_cache(root, item)))
                for item in packages
            ]
            cached = [min(stream.seek(0, 2), item.size) for item, stream in streams]
            base = sum(cached)
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(10, connect=6)
            ) as client:
                for (item, stream), count in zip(streams, cached, strict=True):
                    # Include reusable prefixes of the remaining packages in every reading.
                    base -= count
                    await download(client, item, stream, source, progress, base)
                    base += item.size
            progress.cancellable = False
            progress.stage = "installing"
            progress.detail = None
            releases = {}
            for item, stream in streams:
                folder = root / "releases" / uuid4().hex
                folders.append(folder)
                await asyncio.to_thread(artifacts.extract, stream, folder)
                releases[item.target] = folder.name
        progress.stage = "checking"
        for target, name in releases.items():
            try:
                program = await inspect(
                    release_entry(root, target, name), target, "app"
                )
                version = (
                    artifacts.CLI_VERSION
                    if target == "cli"
                    else artifacts.ADAPTER_VERSION
                )
                require(program.version == version, "INSTALL_CHECK_FAILED", 503)
            except PROBE_ERRORS:
                raise Fault("INSTALL_CHECK_FAILED", 503) from None
        yield releases
    except BaseException:
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
        raise
