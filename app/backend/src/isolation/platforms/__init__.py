"""Static host selection. Unsupported hosts can still open the workspace."""

import sys
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

from db import Fault

from .contract import FAILURE, Platform, Target

# Platforms with per-session absolute paths allocate lazily in the call context.
guest_target: ContextVar[Target | None] = ContextVar("guest_target", default=None)


@contextmanager
def separate_layout():
    token = guest_target.set(None)
    try:
        yield
    finally:
        guest_target.reset(token)


def isolated_call(function):
    @wraps(function)
    async def call(*args, **kwargs):
        with separate_layout():
            return await function(*args, **kwargs)

    return call


def loopback(default: str) -> str:
    """A separate loopback origin for each invocation."""
    platform = current()
    port = platform.target.paths.service_port if platform else None
    return f"http://127.0.0.1:{port}" if port else default


# Release decision, not a runtime setting. Native tests use the implementation
# directly until all four Harnesses pass the applicable WIN-01–18 checks.
WINDOWS_RELEASED = False
MACOS_RELEASED = False


def current() -> Platform | None:
    if sys.platform == "linux" or (sys.platform == "darwin" and MACOS_RELEASED):
        from .linux import PLATFORM

        return PLATFORM if PLATFORM.machine() else None
    if sys.platform == "win32" and WINDOWS_RELEASED:
        from .windows import PLATFORM

        return PLATFORM if PLATFORM.machine() else None
    return None


def required() -> Platform:
    platform = current()
    if platform is None or not platform.machine():
        raise Fault(FAILURE, 503)
    return platform
