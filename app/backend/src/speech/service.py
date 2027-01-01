"""One on-demand worker per instance. All mutable state belongs to the ASGI loop."""

import asyncio
import json
import os
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

from contracts import Contract
from db import Fault, require

from .models import FILES, ModelStore, verified


class SpeechTiming(Contract):
    read_ms: int = 0
    decode_ms: int = 0
    queue_ms: int = 0
    worker_ms: int = 0


def elapsed_ms(start: float) -> int:
    return round((perf_counter() - start) * 1000)


class Speech:
    def __init__(self, root: Path):
        self.models = ModelStore(root)
        self.active: Counter[str] = Counter()
        self.lock = asyncio.Lock()
        self.child: asyncio.subprocess.Process | None = None
        self.idle: asyncio.TimerHandle | None = None
        self.managing = False

    async def manage(self, action: str):
        require(not self.managing, "STATE_CONFLICT")
        self.managing = True
        try:
            if action == "cancel":
                return await self.models.cancel()
            if action == "download" and self.models.status().state == "ready":
                return self.models.status()
            require(not self.active, "STATE_CONFLICT")
            if action == "download":
                return self.models.start()
            require(action == "delete", "VALIDATION_ERROR", 422)
            await self.close()
            return self.models.delete()
        finally:
            self.managing = False

    async def stop(self):
        if self.idle:
            self.idle.cancel()
            self.idle = None
        child, self.child = self.child, None
        if child:
            if child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
            await child.wait()

    async def close(self):
        await self.models.cancel()
        async with self.lock:
            await self.stop()

    async def _expire(self, handle):
        async with self.lock:
            if self.idle is handle:
                await self.stop()

    async def _start(self):
        for file in FILES:
            if not await asyncio.to_thread(
                verified, self.models.root / file.name, file
            ):
                self.models.failed = True
                raise Fault("STATE_CONFLICT", 409)
        self.child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-u",
            str(Path(__file__).with_name("worker.py")),
            str(self.models.root.absolute()),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={
                **{
                    k: os.environ[k]
                    for k in ("PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "LANG")
                    if k in os.environ
                },
                "OMP_NUM_THREADS": "2",
                "OPENBLAS_NUM_THREADS": "1",
            },
        )
        return self.child

    async def recognize(self, audio: bytes, check_live, timing: SpeechTiming) -> str:
        queued = perf_counter()
        async with self.lock:
            timing.queue_ms = elapsed_ms(queued)
            started = perf_counter()
            check_live()
            require(self.models.status().state == "ready", "STATE_CONFLICT")
            if self.idle:
                self.idle.cancel()
            try:
                async with asyncio.timeout(30):
                    if self.child and self.child.returncode is not None:
                        self.child = None
                    child = self.child or await self._start()
                    check_live()
                    assert child.stdin and child.stdout
                    child.stdin.write(len(audio).to_bytes(4, "little") + audio)
                    await child.stdin.drain()
                    text = json.loads(await child.stdout.readline())
                    if not isinstance(text, str):
                        raise TypeError
                    handle = asyncio.get_running_loop().call_later(
                        120, lambda: asyncio.create_task(self._expire(handle))
                    )
                    self.idle = handle
                    timing.worker_ms = elapsed_ms(started)
                    return text
            except (asyncio.CancelledError, Fault):
                await self.stop()
                raise
            except (
                OSError,
                TypeError,
                ValueError,
                RuntimeError,
                asyncio.IncompleteReadError,
            ):
                await self.stop()
                raise Fault("SERVICE_UNAVAILABLE", 503) from None
