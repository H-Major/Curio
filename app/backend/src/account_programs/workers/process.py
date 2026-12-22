"""One lazily started subprocess per role, owned by the current Curio process."""

import asyncio
import secrets
from contextlib import suppress
from pathlib import Path

from db import finish_io
from isolation import platforms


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
            return await platforms.required().supervisor.connect(self.address)

    async def _start(self, instance: str):
        self.address = "curio-" + secrets.token_hex(24)
        self.child = child = await platforms.required().supervisor.spawn(
            Path(__file__).with_name("main.py"),
            (self.role, instance, self.address),
            self.root,
            self.root / self.role,
            persistent=True,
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
