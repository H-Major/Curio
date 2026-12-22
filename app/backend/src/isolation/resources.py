"""Share one opaque platform resource group for a whole answer tree."""

from contextlib import asynccontextmanager

from harness_plugins import activity as clock

from . import platforms


def available():
    platform = platforms.current()
    return bool(platform and platform.groups_available())


@asynccontextmanager
async def group(enabled):
    activity = clock.current()
    if not enabled or activity is None or not available():
        yield False
        return
    resources = activity.resources
    if resources.execution_group is not None:
        yield True
        return
    async with platforms.required().group() as handle:
        resources.execution_group = handle
        try:
            yield handle is not None
        finally:
            resources.execution_group = None
