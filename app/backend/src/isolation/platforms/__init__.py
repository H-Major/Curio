"""Static host selection. Unsupported hosts can still open the workspace."""

import sys

from db import Fault

from .contract import FAILURE, Platform


def current() -> Platform | None:
    if sys.platform == "linux":
        from . import linux

        return linux
    return None


def required() -> Platform:
    platform = current()
    if platform is None or not platform.machine():
        raise Fault(FAILURE, 503)
    return platform
