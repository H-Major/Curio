"""One live prompt's delivery dependencies. Protocol details stay in plugins."""

import asyncio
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
        self.settled: set[str] = set()
        self.changed = asyncio.Event()
        self.after_prompt = False
        self.failed = False
        self.expected: dict[Path, str] = {}

    def start(self, key: str):
        if key not in self.settled and key not in self.pending:
            self.pending.add(key)
            activity.progress()
            self.changed.set()

    def finish(self, key: str, *, failed=False):
        if key in self.pending:
            self.pending.remove(key)
            self.settled.add(key)
            self.failed |= failed
            activity.progress()
            self.changed.set()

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
