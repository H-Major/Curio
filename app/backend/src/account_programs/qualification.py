"""Built-in, reviewed execution tuples. The ledger also applies local and interval policy.

These are public software SHA-256 digests, not login material. The npm digest is
the canonical ordered path/content projection in inventory.digest. A signed
catalogue authorizes installation, but does not by itself qualify execution.
"""

from dataclasses import dataclass

from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from node_runtime import LINUX_X64 as NODE_22_22_2

from .models import Program, Selection

# Explicit architecture: isolation.process.machine() reports only x86_64.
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


@dataclass(frozen=True)
class WheelPin:
    version: str
    entry: str
    archive: str
    helpers: tuple[tuple[str, str], ...]
    archive_version: str

    @classmethod
    def from_package(cls, package: md.Package):
        assert package.wheel
        return cls(
            package.version,
            package.entry,
            package.key,
            tuple(sorted(package.wheel.helpers.items())),
            package.wheel.version,
        )


# Original evidence was collected on WSL2. The repository manifest explicitly
# shares these tuples with Linux x86_64. The wheel tag alone is insufficient.
WSL_WHEELS = {
    "dsh": WheelPin(
        "0.3.0-rc.2",
        "1bbf9f4e00f6abe8a5de820f6c8490bc334fff5ab5f923dd77e9670dd7a08afc",
        "3f51e90feff92d57b19ddc9a4efbd353c03fef077c4541cc7a6f51ae2c9d44a6",
        (
            (
                "deepseek-harness-sdk-runtime-linux-x64-rg",
                "193906679498de4d939345b937fa24e0e69a03c244bd70c859f5e41232713f21",
            ),
        ),
        "0.3.0rc2",
    )
}
QUALIFIED = {
    "wsl2": (LINUX_X64, SIGNED_X64, WSL_WHEELS),
    "linux": (LINUX_X64, SIGNED_X64),
}


# These versions track breaking requirements, independently of Curio releases.
# Keep the signed field name for compatibility with existing receipts.
# 1 describes the retired OS sandbox. 2 requires native process evidence.
SANDBOX_ABI = 2
BUILTIN_ABI = (1, 1)


def requirements(harness: str) -> tuple[int, int]:
    source = BUILTINS.require(harness).release.acceptance
    return (source.driver_abi if source else 1, SANDBOX_ABI)


def confirmation_current(selection: Selection, harness: str) -> bool:
    return tuple(selection.native_abi or (1, 1)) == requirements(harness)


def qualified_wheel(harness: str, package: md.Package, machine: str | None) -> bool:
    return bool(
        machine
        and requirements(harness) == BUILTIN_ABI
        and package.wheel
        and any(
            table.get(harness) == WheelPin.from_package(package)
            for table in QUALIFIED.get(machine, ())
        )
    )


def managed_wheel(program: Program) -> bool:
    package = program.wheel_package
    return bool(
        package
        and package.wheel
        and program.source == "managed"
        and not any(
            (
                program.node,
                program.script,
                program.runtime_digest,
                program.acp,
                program.acp_version,
                program.adapter_digest,
            )
        )
        and program.version == package.version
        and program.artifact_digest == package.entry
        and program.dependencies
        == tuple(program.executable.parent / name for name in package.wheel.helpers)
    )


def known_version(harness: str, digest: str) -> str | None:
    """Identify a test fixture. Never use a CLI digest alone for admission."""
    for table in (LINUX_X64, SIGNED_X64):
        entry = table.get(harness)
        if entry and entry[1] == digest:
            return entry[0]
    return None


def builtin(program: Program | None, machine: str | None) -> bool:
    if not program or not machine or machine not in QUALIFIED:
        return False
    spec = BUILTINS.get(program.harness_id)
    if not spec or requirements(program.harness_id) != BUILTIN_ABI:
        return False
    if program.wheel_package is not None:
        return (
            spec.release.profile == "wheel"
            and managed_wheel(program)
            and qualified_wheel(program.harness_id, program.wheel_package, machine)
        )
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


def approved(program: Program | None, machine: str | None) -> bool:
    """Offline qualification without any instance or network state."""
    from .execution import Resolver

    return bool(Resolver().resolve(program, machine, 0)[1])


def qualified_here(program: Program | None) -> bool:
    from isolation.process import machine

    return approved(program, machine())
