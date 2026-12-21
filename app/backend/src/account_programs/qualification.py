"""Offline release qualification. Only exact, reviewed execution tuples may run.

These are public software SHA-256 digests, not login material. The npm digest is
the canonical ordered path/content projection in inventory.digest. A signed
catalogue authorizes installation, but does not by itself qualify execution.
"""

from harness_plugins.registry import BUILTINS

from .models import Program

# Explicit architecture: isolation.process.machine() reports only x86_64.
NODE_22_22_2 = "81925c0995b5c1427b5d538e6a90ca2fdc4daffb786b09af749beaf7369d4e90"
DSH_TREE = "55f136537757656f21f985d6bef4d962f48b4455c5ca91a9be0430aedea315d6"
# (CLI version, CLI binary or tree, runtime, adapter version, adapter binary)
LINUX_X64 = {
    "codex": (
        "0.179.0",
        "edfc602904a8b44824d8741ee1c38574ba880734157e17181de72aa56deac316",
        NODE_22_22_2,
        "2.14.1",
        "fad029f0229c40d5e471bdc011045fa28db80afcd41ff919dbf052a2768ce3cc",
    ),
    "opencode": (
        "2.6.3",
        "ad17f7241abb4b8d564e5fd8e494568262d9dc4690054047b572019dae4f302d",
        None,
        None,
        None,
    ),
    "antigravity": (
        "1.5.30",
        "54665b3dac7445b08a0c2807e6db12de03ff5872e3d3adb59f8a0a8b1ead9c78",
        None,
        None,
        None,
    ),
    "dsh": ("0.3.0-rc.3", DSH_TREE, NODE_22_22_2, None, None),
}
SIGNED_X64 = {
    "codex": (
        "0.178.0",
        "fd1a66f8a2b9da897fab5da8918ed8fa34c821e16ab15c1ecf3dc82dce89d3f4",
        NODE_22_22_2,
        "2.14.1",
        "fad029f0229c40d5e471bdc011045fa28db80afcd41ff919dbf052a2768ce3cc",
    ),
    "opencode": (
        "2.5.1",
        "68a16c6e3c1ee6d1872bfdc8d5f42aeedfed863cfff3fc4a69e895678d9e025b",
        None,
        None,
        None,
    ),
    "antigravity": (
        "1.6.0",
        "46f8a7a8ecf450c1beab8af0efc0de1093f910f87eb057f650952a74ded674df",
        None,
        None,
        None,
    ),
}
QUALIFIED = {
    "wsl2": (LINUX_X64, SIGNED_X64),
    "linux": (LINUX_X64, SIGNED_X64),
}


def known_version(harness: str, digest: str) -> str | None:
    """Identify a test fixture. Never use a CLI digest alone for admission."""
    for table in (LINUX_X64, SIGNED_X64):
        entry = table.get(harness)
        if entry and entry[1] == digest:
            return entry[0]
    return None


def approved(program: Program | None, machine: str | None) -> bool:
    if not program or not machine or machine not in QUALIFIED:
        return False
    spec = BUILTINS.get(program.harness_id)
    if not spec:
        return False
    return (
        bool(program.node) == bool(program.runtime_digest)
        and bool(program.acp) == bool(program.adapter_digest)
        and bool(program.script) == (spec.program.script and bool(program.node))
        and bool(program.acp) == spec.program.paired
        and (
            program.version,
            program.artifact_digest,
            program.runtime_digest,
            program.acp_version,
            program.adapter_digest,
        )
        in (table.get(program.harness_id) for table in QUALIFIED[machine])
    )


def qualified_here(program: Program | None) -> bool:
    from isolation.process import machine

    return approved(program, machine())
