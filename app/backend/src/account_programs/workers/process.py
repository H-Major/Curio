"""One lazily started subprocess per role, owned by the current Curio process."""

import asyncio
import os
import secrets
import shutil
import sys
from contextlib import suppress
from pathlib import Path

from db import finish_io


def environment(home: Path):
    node = shutil.which("node")
    paths = [str(Path(node).parent)] if node else []
    return {
        "PATH": os.pathsep.join([*paths, "/usr/bin", "/bin"]),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
    }


class Worker:
    def __init__(self, root: Path, role: str):
        self.root = root
        self.role = role
        self.lock = asyncio.Lock()
        self.child: asyncio.subprocess.Process | None = None
        self.closed = False

    async def connect(self, instance: str):
        async with self.lock:
            if self.closed:
                raise OSError("worker closed")
            if not self.child or self.child.returncode is not None:
                await finish_io(asyncio.create_task(self._start(instance)))
            return await asyncio.open_unix_connection("\0" + self.address)

    async def _start(self, instance: str):
        # Abstract Unix addresses disappear on exit and have no data-path length limit.
        self.address = "curio-" + secrets.token_hex(24)
        self.child = child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-IB",
            str(Path(__file__).with_name("main.py")),
            self.role,
            instance,
            self.address,
            cwd=self.root,
            env=environment(self.root / self.role),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            assert child.stdout is not None
            if await asyncio.wait_for(child.stdout.readline(), 10) != b"ready\n":
                raise OSError("worker startup failed")
        except BaseException:
            await self._stop()
            raise

    async def _stop(self):
        child, self.child = self.child, None
        if not child or child.returncode is not None:
            return
        assert child.stdin is not None
        child.stdin.close()
        try:
            await asyncio.wait_for(child.wait(), 20)
        except TimeoutError:
            with suppress(ProcessLookupError):
                child.kill()
            await child.wait()

    async def close(self):
        async with self.lock:
            self.closed = True
            await self._stop()
