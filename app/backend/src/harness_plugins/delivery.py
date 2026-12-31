"""One live prompt's delivery dependencies. Protocol details stay in plugins."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from db import require
from harness_plugins import activity


@dataclass(frozen=True)
class Context:
    session: str
    directory: dict
    check: Callable[[], None]


class Delivery:
    """Observe only live events. A plugin can also reconcile via a native API."""

    def __init__(self):
        self.pending: set[str] = set()
        self.expected: dict[Path, str] = {}
        self.settled: set[str] = set()
        self.changed = asyncio.Event()
        self.after_prompt = False
        self.failed = False
        self.deadlines = {}

    def progressed(self, key):
        if key in self.pending:
            self.deadlines[key] = time.monotonic() + activity.IDLE

    def remaining(self):
        seconds = (
            min(
                (self.deadlines[key] for key in self.pending),
                default=time.monotonic() + activity.IDLE,
            )
            - time.monotonic()
        )
        require(seconds > 0, "UNCONFIRMED_COMPLETION", 503)
        return seconds

    def start(self, key: str):
        if key not in self.settled and key not in self.pending:
            self.pending.add(key)
            self.deadlines[key] = time.monotonic() + activity.IDLE
            activity.progress()
            self.changed.set()

    def finish(self, key: str, *, failed=False):
        if key in self.pending:
            self.pending.remove(key)
            self.deadlines.pop(key, None)
            self.settled.add(key)
            self.failed |= failed
            activity.progress()
            self.changed.set()

    def normalize(self, update: dict) -> dict:
        return update

    def observe(self, update: dict):
        """Map this plugin's update into dependencies and results."""
        raise NotImplementedError

    async def wait(self, context: Context):
        while self.pending:
            context.check()
            self.changed.clear()
            await self.changed.wait()

    def verify(self, workspace):
        # Defer partial success until the normal collector has validated files.
        if workspace and workspace.base:
            workspace.delivery_failed |= self.failed
            workspace.expected_outputs.update(
                (p.name, mime)
                for p, mime in self.expected.items()
                if p.parent == workspace.out
            )
        else:
            require(not self.failed, "DELIVERY_FAILED", 503)
