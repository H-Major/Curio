"""Offline one-file parser. No inherited application environment or network."""

import asyncio
import shutil
from contextlib import suppress
from pathlib import Path

from db import finish_io
from sandbox import windows, windows_host

from . import host, runtime
from .channel import listen
from .session import copy

__all__ = ["close", "kill", "launcher", "listen", "probe", "spawn"]

# No external PDF, OCR or legacy Office executables are shipped in this image.
external_tools = False
_active = {}


def launcher():
    return str(windows_host.host()) if host.installed() else None


def probe(path):
    return bool(path and path == launcher() and windows_host.verify_host())


async def spawn(launcher, worker, tools_dir, tessdata_dir, blob_path, ext):
    if not await asyncio.to_thread(probe, launcher):
        raise OSError("Reader unavailable")
    root = Path(host.new_target().paths.home).parent
    host.create(root)
    job = host.Job()
    target = root / ("input." + "".join(c for c in ext if c.isalnum()))

    def stage():
        copy(worker, root / "reader.py")
        copy(blob_path, target)
        return runtime.python(root, office=ext in ("xlsx", "docx", "pptx"))

    proc = None

    async def start():
        nonlocal proc
        binary = await asyncio.to_thread(stage)
        proc = await windows_host.spawn(
            binary,
            ["-IB", "-X", "utf8", str(root / "reader.py")],
            windows_host.environment(root / "run"),
            root,
            None,
            job=job,
        )
        _active[proc] = job, root
        return proc, str(target)

    try:
        return await finish_io(asyncio.create_task(start()))
    except BaseException:
        if proc:
            kill(proc)
            await close(proc)
        else:
            job.close()
            windows.remove_profile(root)
            shutil.rmtree(root)
        raise


def kill(proc):
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()


async def close(proc):
    if entry := _active.pop(proc, None):
        job, root = entry
        job.close()
        await proc.wait()
        await asyncio.to_thread(windows.remove_profile, root)
        await asyncio.to_thread(shutil.rmtree, root)
