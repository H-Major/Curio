"""Compatibility for older launchers. New setup runs the entire registry."""

import sys
import time

from isolation.platforms.catalog import LINUX_X64
from prepare_harnesses import (
    BUILTINS,
    preflight,
    qualified,
    read_catalog,
    recommendation,
)


def prepare() -> tuple[str, str]:
    envelope = read_catalog(BUILTINS.require("codex").release)
    if not envelope.current(int(time.time())):
        raise ValueError("catalog expired or not yet valid")
    release = recommendation(envelope, "codex", LINUX_X64.package)
    if not release or not release.adapter or not qualified(release):
        raise ValueError("no qualified Codex recommendation")
    return release.program.version, release.adapter.version


if __name__ == "__main__":
    sys.exit(preflight())
