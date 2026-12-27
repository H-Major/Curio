"""Run the existing document parser on a temporary copy of a leased object."""

import asyncio
import os
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from db import file_io, finish_io

from . import processes, scratch

_active = {}


def kill(proc):
    processes.kill(proc)


def launcher():
    return sys.executable


def probe(launcher: str | None) -> bool:
    return launcher == sys.executable and Path(sys.executable).is_file()


@asynccontextmanager
async def listen(receive):
    if os.name == "nt":
        from ..windows.channel import listen as endpoint

        async with endpoint(receive) as name:
            yield name
        return
    with tempfile.TemporaryDirectory(prefix="curio-reader-", dir="/tmp") as root:
        path = Path(root) / "broker.sock"
        async with await asyncio.start_unix_server(receive, path=str(path)):
            os.chmod(path, 0o600)
            yield path


async def spawn(launcher, worker, tools_dir, tessdata_dir, blob_path, ext):
    if not probe(launcher):
        raise OSError("Reader unavailable")
    root = scratch.path("read")
    scratch.initialize(root)
    target = root / ("input." + "".join(c for c in ext if c.isalnum()))
    script = root / "worker.py"

    def stage():
        shutil.copyfile(worker, script)
        shutil.copyfile(blob_path, target)
        target.chmod(0o400)
        env = processes.environment(root)
        if tools_dir:
            env["PATH"] = str(tools_dir) + os.pathsep + env["PATH"]
            if os.name != "nt":
                env["LD_LIBRARY_PATH"] = str(
                    Path(tools_dir).parent / "office/usr/lib/x86_64-linux-gnu"
                )
        if tessdata_dir:
            env["TESSDATA_PREFIX"] = str(tessdata_dir)
        return env

    try:
        env = await finish_io(asyncio.create_task(asyncio.to_thread(stage)))
        proc = await processes.spawn(
            [launcher, "-IB", "-X", "utf8", str(script)],
            env=env,
            cwd=root,
            limited=True,
        )
        _active[proc] = root
        return proc, str(target)
    except BaseException:
        await file_io(scratch.remove, root)
        raise


async def close(proc):
    folder = _active.pop(proc, None)
    if folder:
        try:
            await processes.reap(proc)
        finally:
            await file_io(scratch.remove, folder)
