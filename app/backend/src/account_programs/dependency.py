"""Content-addressed runtime shared by managed adapters and npm packages."""

import os
from contextlib import suppress
from pathlib import Path
from threading import Lock
from uuid import uuid4

from codex_programs import probe
from db import Fault, require
from harness_versions.files import private_dir
from isolation import process
from isolation.platforms.catalog import NODE, Runtime
from private_files import is_link

from . import inventory
from .models import Pin

_lock = Lock()
REQUIRED = "PROGRAM_RUNTIME_REQUIRED"


def required_runtime() -> Runtime:
    node = process.reviewed_node()
    if not node:
        raise Fault(REQUIRED, 503)
    return node


def approved() -> Pin | None:
    node = process.reviewed_node()
    if not node:
        return None
    return Pin(
        path="reviewed:node",
        digest=node.digest,
        directory=node.digest[:32],
        version=node.version,
    )


def pin() -> Pin:
    value = approved()
    if not value:
        raise Fault(REQUIRED, 503)
    return value


def matches(value: Pin | None) -> bool:
    return value is not None and value == approved()


def location(root: Path) -> Path:
    build = process.build()
    if not build or not (node := NODE.get(build.package)):
        raise Fault(REQUIRED, 503)
    return (
        root.parent / "runtimes" / "node" / build.package / node.digest / node.filename
    )


def verify(root: Path) -> Path:
    checksum = required_runtime().digest
    target = location(root)
    with suppress(*inventory.IGNORED):
        inventory.checked_tree(root.parent, target)
        if (
            not is_link(root.parent)
            and not is_link(root)
            and not is_link(target.parent)
            and target.is_file()
            and inventory.digest(target, snapshot=True) == checksum
        ):
            probe.native(target)
            return target
    raise Fault(REQUIRED, 503)


def available(root: Path) -> bool:
    with suppress(*inventory.IGNORED):
        verify(root)
        return True
    return False


def prepare(root: Path, instance: Path) -> bool:
    with _lock:
        return _prepare(root, instance)


def ensure(root: Path, instance: Path) -> bool:
    """Also repair a direct backend launch with no pre-build launcher."""
    from node_runtime import ensure as bootstrap

    with _lock:
        if not process.reviewed_node():
            return False
        if _prepare(root, instance):
            return True
        with suppress(OSError):
            bootstrap()
            return _prepare(root, instance)
        return False


def _prepare(root, instance):
    if available(root):
        return True
    with suppress(*inventory.IGNORED):
        require(not is_link(root.parent) and not is_link(root), REQUIRED, 503)
        checksum = required_runtime().digest
        legacy = root.parent / "codex" / "dependencies" / checksum
        source = None
        with suppress(*inventory.IGNORED):
            inventory.checked_tree(root.parent, legacy)
            if inventory.digest(legacy, snapshot=True) == checksum:
                source = legacy
        if source is None:
            source = inventory.check_path(inventory.node(), instance, "node")
        require(inventory.digest(source) == checksum, REQUIRED, 503)
        destination = location(root)
        folder = root.parent
        for part in destination.parent.relative_to(folder).parts:
            folder /= part
            private_dir(folder)
        if os.name == "nt":
            return _publish_windows(root, source, destination, checksum)
        staging = destination.parent / uuid4().hex
        try:
            _stage(source, staging, checksum)
            staging.replace(destination)
        finally:
            staging.unlink(missing_ok=True)
        return available(root)
    return False


def _stage(source: Path, staging: Path, checksum: str):
    inventory.copied(source, staging)
    require(inventory.digest(staging, snapshot=True) == checksum, REQUIRED, 503)
    probe.native(staging)


def _publish_windows(root: Path, source: Path, destination: Path, checksum: str):
    """Retire only an invalid private runtime. Never unseal a live installation."""
    from windows_files import pinned
    from workspaces import paths

    with pinned(destination.parent, directory=True):
        inventory.checked_tree(root.parent, destination)
        # Keep private staging on the same volume without nesting another
        # temporary directory underneath the 64-character digest.
        folder = paths.directory(root.parent / "runtimes" / uuid4().hex, create=True)
        staged, old = folder / "node.exe", folder / "retired"
        preserve = False
        try:
            _stage(source, staged, checksum)
            try:
                paths.file(destination)
            except FileNotFoundError:
                pass
            else:
                with pinned(destination):
                    if available(root):
                        return True
                # rename works on a read-only file and refuses an existing
                # target on Windows. A busy destination stays untouched.
                destination.rename(old)
                preserve = True
            try:
                staged.rename(destination)
                require(available(root), REQUIRED, 503)
                preserve = False
                return True
            finally:
                if preserve and not os.path.lexists(destination):
                    old.rename(destination)
                    preserve = False
        finally:
            if not preserve:
                paths.remove_tree(folder)
