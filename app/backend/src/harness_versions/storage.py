"""Read-only release directories, independently verifiable after a catalog changes."""

import os
import shutil
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

from codex_programs.paths import CLI, TRIPLE
from db import Fault, file_io, require
from opencode.installer import EXE
from private_files import is_link

from . import layout
from . import metadata as md
from .catalog import Catalog
from .files import Artifact, entry_digest, remove_complete
from .models import File, History


def entry(root: Path, component: md.Component, directory: str):
    if directory == "legacy" and layout.profile(component) == "github_cli":
        return root / "bin" / EXE
    return executable(root / "releases" / directory, component)


def executable(folder: Path, component: md.Component):
    profile = layout.profile(component)
    if profile == "wheel":
        from .wheel import runtime

        return folder / runtime(md.system())
    if profile == "google_cli":
        return folder / ("agy.exe" if os.name == "nt" else "agy")
    if profile == "github_cli":
        return folder / EXE
    package = folder / "package"
    if component == "adapter":
        return package / "dist/index.js"
    return package / "vendor" / TRIPLE / "bin" / CLI


def stored(directory: str, release: md.Release, package: md.Package):
    return File(
        directory=directory,
        package=package,
        data_format=release.data_format,
        app_from=release.app_from,
        app_until=release.app_until,
    )


def stamp(path: Path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@lru_cache(maxsize=48)
def _hash(path: Path, identity):
    return entry_digest(path)


def checked_digest(root: Path, path: Path):
    require(path.is_relative_to(root) and not is_link(root), "INSTALL_INTEGRITY", 503)
    for part in path.relative_to(root).parts:
        root /= part
        require(not is_link(root), "INSTALL_INTEGRITY", 503)
    return _hash(path, stamp(path))


def identify(
    root: Path, catalog: Catalog, component: md.Component, directory: str
) -> File | None:
    """An old location or a version string alone never proves ownership."""
    try:
        owners = [
            s for s in layout.owners(component) if s.release.catalog_id == catalog.id
        ]
        if len(owners) != 1:
            return None
        harness = owners[0].id
        path = entry(root, component, directory)
        checksum = checked_digest(root, path)
        proof = root / "releases" / directory / "receipt.json"
        if directory != "legacy" and proof.exists():
            if is_link(proof) or proof.stat().st_size > md.MAX_SIZE:
                return None
            # This proves an existing file was approved, never authorization to
            # download it. Current revocations and app support are checked separately.
            raw = proof.read_bytes()
            verifier = getattr(catalog, "accepted_file", None)
            if verifier and "acceptance" in (record := md.strict_json(raw)):
                return verifier(root, harness, component, directory, checksum, record)
            releases = layout.verify(
                raw, catalog.root, catalog.id, catalog.format
            ).signed.releases
        else:
            releases = catalog.known(harness)
        for release in releases:
            if release.platform != catalog.platform or release.harness != harness:
                continue
            package = release.components().get(component)
            if package and package.entry == checksum:
                if package.wheel and any(
                    checked_digest(root, path.parent / k) != v
                    for k, v in package.wheel.helpers.items()
                ):
                    return None
                return stored(directory, release, package)
    except (OSError, Fault, ValueError):
        pass
    return None


def matches(root: Path, catalog: Catalog, component: str, file: File):
    if not file.upstream:
        return identify(root, catalog, component, file.directory) == file
    # This receipt only verifies an exact selection already in the system DB.
    # It cannot establish ownership of another directory or approve a download.
    if file.directory == "legacy":
        return False
    path = entry(root, component, file.directory)
    proof = root / "releases" / file.directory / "receipt.json"
    try:
        return (
            checked_digest(root, path) == file.package.entry
            and not is_link(proof)
            and proof.stat().st_size <= md.MAX_SIZE
            and md.strict_json(proof.read_bytes())
            == upstream_receipt(catalog, component, file)
            and (
                not file.package.wheel
                or all(
                    checked_digest(root, path.parent / name) == digest
                    for name, digest in file.package.wheel.helpers.items()
                )
            )
        )
    except (OSError, Fault, ValueError):
        return False


def upstream_receipt(catalog, component, file):
    return {
        "platform": catalog.platform,
        "component": component,
        "upstream": file.model_dump(),
    }


async def verify_files(root: Path, catalog: Catalog, files: dict[md.Component, File]):
    for component, file in files.items():
        require(
            (component, file.package.version) not in catalog.denied,
            "VERSION_REVOKED",
            503,
        )
        known = await file_io(matches, root, catalog, component, file)
        require(known, "INSTALL_INTEGRITY", 503)


def contained(history: History):
    return {
        v.directory
        for combo in (history.current, history.previous)
        if combo
        for v in combo.files.values()
    }


def cleanup(root: Path, old: History, new: History, catalog: Catalog):
    """Only remove stale releases whose ownership can still be proved."""
    keep = contained(new) | {"legacy"}
    retained = {
        file.package.entry
        for combo in (new.current, new.previous)
        if combo
        for file in combo.files.values()
    }
    for combo in (old.current, old.previous):
        if not combo:
            continue
        for component, file in combo.files.items():
            if file.directory in keep or component in new.current.external:
                continue
            path = root / "releases" / file.directory
            proof = path / "receipt.json"
            if not (
                proof.is_file()
                and not is_link(proof)
                and matches(root, catalog, component, file)
            ):
                continue
            if file.package.entry not in retained:
                with suppress(OSError, Fault, ValueError):
                    remove_complete(
                        root, Artifact(component, file.package, catalog.platform)
                    )
                if not file.upstream and layout.profile(component) == "github_cli":
                    with suppress(OSError, Fault, ValueError):
                        for release in layout.verify(
                            proof.read_bytes(), catalog.root, catalog.id, catalog.format
                        ).signed.releases:
                            if (
                                release.platform == catalog.platform
                                and release.program == file.package
                                and release.alternate
                            ):
                                remove_complete(
                                    root,
                                    Artifact(
                                        component, release.alternate, catalog.platform
                                    ),
                                )
            shutil.rmtree(path, ignore_errors=True)
