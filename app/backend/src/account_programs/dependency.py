"""Content-addressed runtime shared by managed adapters and npm packages."""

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
        staging = destination.parent / uuid4().hex
        try:
            inventory.copied(source, staging)
            require(inventory.digest(staging, snapshot=True) == checksum, REQUIRED, 503)
            probe.native(staging)
            staging.replace(destination)
        finally:
            staging.unlink(missing_ok=True)
        return available(root)
    return False
