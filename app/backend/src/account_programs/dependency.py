"""Content-addressed runtime shared by managed adapters and npm packages."""

from contextlib import suppress
from pathlib import Path
from threading import Lock
from uuid import uuid4

from codex_programs import probe
from db import Fault, require
from harness_versions.files import private_dir
from private_files import is_link

from . import inventory
from .models import Pin
from .qualification import NODE_22_22_2

_lock = Lock()
REQUIRED = "PROGRAM_RUNTIME_REQUIRED"
# Internal value only. No browser request accepts a dependency or path tag.
APPROVED = Pin(
    path="reviewed:node",
    digest=NODE_22_22_2,
    directory=NODE_22_22_2[:32],
    version="22.22.2",
)


def location(root: Path) -> Path:
    return root.parent / "runtimes" / "node" / "linux-x64" / NODE_22_22_2 / "node"


def verify(root: Path) -> Path:
    target = location(root)
    with suppress(*inventory.IGNORED):
        inventory.checked_tree(root.parent, target)
        if (
            not is_link(root.parent)
            and not is_link(root)
            and not is_link(target.parent)
            and target.is_file()
            and inventory.digest(target, snapshot=True) == NODE_22_22_2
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
        legacy = root.parent / "codex" / "dependencies" / NODE_22_22_2
        source = None
        with suppress(*inventory.IGNORED):
            inventory.checked_tree(root.parent, legacy)
            if inventory.digest(legacy, snapshot=True) == NODE_22_22_2:
                source = legacy
        if source is None:
            source = inventory.check_path(inventory.node(), instance, "node")
        require(inventory.digest(source) == NODE_22_22_2, REQUIRED, 503)
        destination = location(root)
        folder = root.parent
        for part in destination.parent.relative_to(folder).parts:
            folder /= part
            private_dir(folder)
        staging = destination.parent / uuid4().hex
        try:
            inventory.copied(source, staging)
            require(
                inventory.digest(staging, snapshot=True) == NODE_22_22_2, REQUIRED, 503
            )
            probe.native(staging)
            staging.replace(destination)
        finally:
            staging.unlink(missing_ok=True)
        return available(root)
    return False
