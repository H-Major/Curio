"""Compatibility for older launchers. New setup runs the entire registry."""

import sys
import time

from prepare_harnesses import (
    BUILTINS,
    NODE_22_22_2,
    preflight,
    qualified,
    read_catalog,
    recommendation,
)


def prepare() -> tuple[str, str]:
    envelope = read_catalog(BUILTINS.require("codex").release)
    if not envelope.current(int(time.time())):
        raise ValueError("catalog expired or not yet valid")
    release = recommendation(envelope, "codex", "linux-x64")
    if not release or not release.adapter or not qualified(release, NODE_22_22_2):
        raise ValueError("no qualified Codex recommendation")
    return release.program.version, release.adapter.version


if __name__ == "__main__":
    sys.exit(preflight())
