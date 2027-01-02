"""Execution identities for signed evidence. No host probing or driver imports."""

from dataclasses import dataclass
from typing import Literal

import node_runtime

Machine = Literal["linux", "linux-arm64", "wsl2", "windows", "windows-arm64", "macos-arm64"]
Architecture = Literal["x86_64", "arm64"]


@dataclass(frozen=True, slots=True)
class Build:
    arch: Architecture
    package: str


LINUX_X64 = Build("x86_64", "linux-x64")
WINDOWS_X64 = Build("x86_64", "windows-x64")
BUILDS: dict[str, Build] = {
    "linux": LINUX_X64,
    "linux-arm64": Build("arm64", "linux-arm64"),
    "wsl2": LINUX_X64,  # Same format, separate instance grants.
    "windows": WINDOWS_X64,
    "windows-arm64": Build("arm64", "windows-arm64"),
    "macos-arm64": Build("arm64", "darwin-arm64"),
}


@dataclass(frozen=True, slots=True)
class Runtime:
    version: str
    digest: str
    filename: str


# A bootstrap archive alone does not qualify its executable for managed use.
NODE: dict[str, Runtime] = {
    "darwin-arm64": Runtime(node_runtime.VERSION, node_runtime.DARWIN_ARM64, "node"),
    "linux-arm64": Runtime(node_runtime.VERSION, node_runtime.LINUX_ARM64, "node"),
    LINUX_X64.package: Runtime(node_runtime.VERSION, node_runtime.LINUX_X64, "node"),
    "windows-arm64": Runtime(node_runtime.VERSION, node_runtime.WINDOWS_ARM64, "node.exe"),
    WINDOWS_X64.package: Runtime(
        node_runtime.VERSION, node_runtime.WINDOWS_X64, "node.exe"
    ),
}


def runtime(machine: str | None) -> Runtime | None:
    build = BUILDS.get(machine) if machine else None
    return NODE.get(build.package) if build else None


# Only public repository records can be projected onto explicitly listed peers.
_REPOSITORY_GROUPS: tuple[tuple[Machine, ...], ...] = (("linux", "wsl2"),)


def repository_hosts(machine: Machine, arch: Architecture) -> tuple[Machine, ...]:
    for group in _REPOSITORY_GROUPS:
        if machine in group and all(
            BUILDS[name] == BUILDS[machine] and BUILDS[name].arch == arch
            for name in group
        ):
            return group
    return (machine,)
