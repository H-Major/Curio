"""Optional setup step. Never resolve or install the Codex or OpenCode CLI."""

import asyncio
import sys

from codex_programs.artifacts import ADAPTER
from codex_programs.discovery import discover
from codex_programs.installer import staged
from codex_programs.manager import Programs
from codex_programs.models import Installation
from db import Settings


async def prepare():
    programs = Programs(Settings().data)
    if programs.load_error:
        raise ValueError
    if (await discover(programs.root, programs.prefs, "adapter")).selected:
        print("  -> Codex ACP ready (reused).")
        return
    if programs.prefs.adapter:
        # An invalid manual selection requires an explicit change in Settings.
        raise ValueError
    async with staged(
        programs.root, [ADAPTER], programs.prefs.download_source, Installation()
    ) as packages:
        updated = programs.prefs.model_copy(
            update={"adapter_release": packages["adapter"]}
        )
        programs.save(updated)
    print("  -> Codex ACP ready.")


if __name__ == "__main__":
    try:
        asyncio.run(prepare())
    except Exception:  # noqa: BLE001 - Never print download/proxy details from an optional component.
        sys.exit(1)
