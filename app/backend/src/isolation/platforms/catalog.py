"""Execution identities for signed evidence. No host probing or driver imports."""

from dataclasses import dataclass
from typing import Literal

Machine = Literal["linux", "wsl2"]
Architecture = Literal["x86_64"]


@dataclass(frozen=True, slots=True)
class Build:
    arch: Architecture
    package: str


LINUX_X64 = Build("x86_64", "linux-x64")
# WSL2 shares the executable format but has separate execution grants.
BUILDS: dict[str, Build] = {"linux": LINUX_X64, "wsl2": LINUX_X64}
