"""Charge verified local work separately from an inspection's shared online time."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager
from typing import Literal

from db import Fault, require

LocalStep = Literal["verify", "bootstrap"]


class InspectionExpired(Fault):
    """A budget elapsed during a synchronous check before the timer fired."""


class Timing:
    """One request, one cancellation timer. Only trusted code may enter a local step.

    Queueing, remote I/O, decoding and publication all consume the original
    allowance. Multiple records in a catalog refresh share all three ceilings.
    The earlier of monotonic and wall-clock expiration wins.
    """

    def __init__(self, timer: asyncio.Timeout, clock: Callable[[], float], limits):
        self.timer = timer
        self.clock = clock
        self.loop = asyncio.get_running_loop()
        self.left = limits
        self.step = "online"
        self.check_stage: Literal["catalog", "refresh", "program"] | None = None
        self.active = True
        self._start(self.step)

    @property
    def timeout_code(self):
        # Diagnostics only. A stage change never reschedules the budget.
        if self.step in ("verify", "bootstrap") or self.check_stage == "program":
            return "CONNECTION_PROGRAM_TIMEOUT"
        if self.check_stage == "catalog":
            return "CONNECTION_CATALOG_TIMEOUT"
        if self.check_stage == "refresh":
            return "CONNECTION_REFRESH_TIMEOUT"
        return "CONNECTION_CHECK_TIMEOUT"

    def _start(self, step):
        self.step = step
        self.start = self.loop.time()
        self.wall = self.clock()
        self.timer.reschedule(self.start + self.left[step])

    def elapsed(self):
        return max(0.0, self.loop.time() - self.start, self.clock() - self.wall)

    def check(self):
        if not (
            self.active
            and not self.timer.expired()
            and self.elapsed() < self.left[self.step]
        ):
            raise InspectionExpired("HARNESS_UNAVAILABLE", 503)

    def _move(self, step):
        self.check()
        self.left[self.step] -= self.elapsed()
        self._start(step)
        self.check()

    @contextmanager
    def local(self, step: LocalStep):
        require(
            self.step == "online" and step in {"verify", "bootstrap"},
            "PERMISSION_DENIED",
            403,
        )
        self._move(step)
        try:
            yield
        finally:
            if self.active and not self.timer.expired() and self.step == step:
                self._move("online")

    def contact(self):
        # Even if a CLI makes an early request while booting, no upstream
        # socket can borrow time from local verification or initialisation.
        require(self.step != "verify", "PERMISSION_DENIED", 403)
        if self.step == "bootstrap":
            self._move("online")
        self.check()


@asynccontextmanager
async def inspection(
    clock, *, online: float = 12, verify: float = 45, bootstrap: float = 30
):
    async with asyncio.timeout(None) as timer:
        timing = Timing(
            timer, clock, {"online": online, "verify": verify, "bootstrap": bootstrap}
        )
        try:
            yield timing
            timing.check()
        finally:
            timing.active = False
