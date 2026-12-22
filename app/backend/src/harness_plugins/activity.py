"""Monotonic, operation-local deadlines and shared resources for one answer."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Literal

from db import Fault, require

# Server defaults. Paid generations have no absolute wall-clock deadline.
INITIALIZE = 90.0
CONNECT = 30.0
PAIR = 15.0
IDLE = 15 * 60.0
IO_IDLE = 90.0
REPLAY_MEMORY = 16 * 1024**2

_current: ContextVar[Activity | None] = ContextVar("harness_activity", default=None)

type LimitReason = Literal[
    "generation_concurrency",
    "connection_concurrency",
    "connection_rate",
    "replay_memory",
    "process_exit",
    "compute_exit",
    "compute_input",
]


@dataclass
class Resources:
    """Owned by the root task. Children may not allocate new quotas."""

    arrivals: deque[float] = field(default_factory=deque)
    transfers: int = 0
    reserved: int = 0
    slice_name: str | None = None
    cpu_slot: int = 0
    approvals: asyncio.Lock = field(default_factory=asyncio.Lock)
    generating: bool = False
    # Fixed reason codes only. Siblings share one bounded diagnostic set, even
    # when an untrusted client keeps opening connections after a refusal.
    limits_hit: set[LimitReason] = field(default_factory=set)

    def enter(self):
        now = time.monotonic()
        while self.arrivals and now - self.arrivals[0] >= 60:
            self.arrivals.popleft()
        if self.transfers >= 6:
            self.limits_hit.add("connection_concurrency")
            return False
        if len(self.arrivals) >= 192:
            self.limits_hit.add("connection_rate")
            return False
        self.arrivals.append(now)
        self.transfers += 1
        return True

    def leave(self):
        self.transfers -= 1


class Activity:
    def __init__(
        self, timer: asyncio.Timeout, parent: Activity | None, seconds: float, code: str
    ):
        self.parent = parent
        self.timer = timer
        self.seconds = seconds
        self.code = code
        self.closed = False
        self.waiters = 0
        self.transport_error: str | None = None
        # Unlike a failed quota or tool request, failure of the selected
        # inference request also invalidates a nominally successful ACP reply.
        self.generation_error: str | None = None
        self.resources = parent.resources if parent else Resources()
        self.started = self.last_progress = asyncio.get_running_loop().time()
        self.last_kind = "start"
        self.timer.reschedule(self.started + seconds)

    def progress(self, kind="activity", *, local=False):
        now = asyncio.get_running_loop().time()
        deadline = self.timer.when()
        if (
            self.closed
            or self.timer.expired()
            or (deadline is not None and now >= deadline)
        ):
            return
        self.last_progress = now
        self.last_kind = kind
        if not self.waiters:
            self.timer.reschedule(now + self.seconds)
        if self.parent and not local:
            self.parent.progress(kind)

    def check(self):
        # Completion and timeout may land in the same event-loop iteration.
        require(not self.closed, "INTERRUPTED")
        deadline = self.timer.when()
        require(
            not self.timer.expired()
            and (deadline is None or asyncio.get_running_loop().time() < deadline),
            self.code,
            503,
        )

    @contextmanager
    def waiting(self):
        """The awaited dependency must have its own deadline, e.g. approval."""
        self.check()
        self.waiters += 1
        self.timer.reschedule(None)
        try:
            yield
        finally:
            self.waiters -= 1
            self.progress()


def current():
    return _current.get()


def progress(kind="activity"):
    if task := current():
        task.progress(kind)


def generating():
    if (task := current()) and task.code == "HARNESS_INIT_TIMEOUT":
        task.check()
        task.code = "RUN_IDLE_TIMEOUT"
        task.seconds = IDLE
        task.progress()


def resource_limit(reason: LimitReason) -> Fault:
    if task := current():
        task.resources.limits_hit.add(reason)
    return Fault("EXECUTION_RESOURCE_LIMIT", 503)


@asynccontextmanager
async def generation_slot(generation):
    task = current()
    if not generation or not task or not task.resources.slice_name:
        yield
        return
    # Serial children borrow one fair slot. Never queue behind an in-flight
    # request that could itself be waiting for this tool.
    if task.resources.generating:
        raise resource_limit("generation_concurrency")
    task.resources.generating = True
    try:
        yield
    finally:
        task.resources.generating = False


def waiting():
    task = current()
    return task.waiting() if task else nullcontext()


def reserve(size: int):
    """Charge resident replay keys by storage, never by number of model calls."""
    if task := current():
        resources = task.resources
        if resources.reserved + size > REPLAY_MEMORY:
            raise resource_limit("replay_memory")
        resources.reserved += size


def transport_error(code: str | None):
    if task := current():
        task.transport_error = code


def initialization(fallback: float):
    # Standalone inspection has a separate bounded workflow. A live invocation
    # already has a reschedulable init deadline, covering all nested clients.
    return asyncio.timeout(None if current() else fallback)


@asynccontextmanager
async def watch(seconds: float, code: str, *, dependent=False):
    parent = current()
    with parent.waiting() if parent and dependent else nullcontext():
        timer = asyncio.timeout(None)
        task = None
        try:
            async with timer:
                task = Activity(timer, parent, seconds, code)
                token = _current.set(task)
                try:
                    yield task
                    task.check()
                finally:
                    task.closed = True
                    _current.reset(token)
        except TimeoutError:
            code = task.code if task and timer.expired() else "NETWORK_TIMEOUT"
            raise Fault(code, 503) from None
