"""Fixed signed macOS CLI layout shared by import and the local runner."""

from pathlib import Path

from codex_programs.discovery import MACOS_CLI
from db import require
from harness_versions import metadata

from . import host_files

# Only the nested CLI is needed. Never project the parent GUI or follow links.
_FILES = {
    "cli": MACOS_CLI.relative_to("CodexCLI.app"),
    "info": Path("Contents/Info.plist"),
    "signature": Path("Contents/_CodeSignature/CodeResources"),
    "profile": Path("Contents/embedded.provisionprofile"),
    "ticket": Path("Contents/CodeResources"),
}
_DIRECTORIES = {parent for path in _FILES.values() for parent in path.parents}
METADATA_ROLES = _FILES.keys() - {"cli"}


def members(entry: Path) -> dict[str, Path]:
    bundle = entry.parents[2]
    return {role: bundle / name for role, name in _FILES.items()}


def helper_files(entry: Path, name: str) -> tuple[Path, Path]:
    # The CLI discovers bin/ via the package marker outside the signed .app.
    package = entry.parents[3]
    return package / "bin" / name, package / "codex-package.json"


def check_manifest(data: dict):
    # Only the known package layout is portable. Do not import launch scripts,
    # other package resources or path overrides from a desktop installation.
    require(
        isinstance(data, dict)
        and isinstance(data.get("version"), str)
        and data
        == {
            "layoutVersion": 1,
            "version": data["version"],
            "target": "aarch64-apple-darwin",
            "variant": "codex",
            "entrypoint": "bin/codex",
            "resourcesDir": "codex-resources",
            "pathDir": "codex-path",
        },
        "PROGRAM_INCOMPATIBLE",
        422,
    )


def digest(entry: Path, *, snapshot: bool) -> str:
    from .inventory import checksum

    bundle = entry.parents[2]
    # Check parents before descendants, including the signature directory.
    for directory in sorted(_DIRECTORIES, key=lambda p: len(p.parts)):
        folder = bundle / directory
        host_files.checked_parent(folder, managed=snapshot)
        expected = {
            p.name
            for p in (*_DIRECTORIES, *_FILES.values())
            if p.parts and p.parent == directory
        }
        require({p.name for p in folder.iterdir()} == expected, "PROGRAM_CHANGED")
    hashes = {}
    for role, path in members(entry).items():
        hashes[role] = (
            host_files.snapshot_digest(path) if snapshot else checksum(path)[1]
        )
    return metadata.digest(["CodexCLI.app", hashes])


def capture(source: Path, target: Path):
    destinations = members(target)
    for role, path in members(source).items():
        host_files.copied(path, destinations[role], executable=role == "cli")
