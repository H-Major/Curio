"""Optional setup step. Never resolve or install the Codex or OpenCode CLI."""

import asyncio
import sys

from codex_programs.installer import prepare_adapter
from codex_programs.manager import Programs
from db import Settings


async def prepare():
    await prepare_adapter(Programs(Settings().data))


if __name__ == "__main__":
    try:
        asyncio.run(prepare())
    except Exception:  # noqa: BLE001 - Never print download/proxy details from an optional component.
        sys.exit(1)
