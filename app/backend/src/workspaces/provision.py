"""Restartable installation. Blocking steps only operate on a private staging copy."""

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import owned_library
import personal_credentials as credentials
from db import require
from private_files import write_private

from . import paths

SOURCE = "learning.sqlite3"
REPORT = ".provision.json"


def inventory(root: Path):
    root = paths.tree_io(root)
    files = {}
    for item in paths.walk(root):
        if item == root or item == root / REPORT:
            continue
        name = item.relative_to(root).as_posix()
        if item.is_dir():
            files[name + "/"] = "directory"
        elif item.name != SOURCE + "-shm" and (
            item.name != SOURCE + "-wal" or item.stat().st_size
        ):
            files[name] = paths.checksum(item)
    return files


def reserve(root: Path, size: int, reserve_bytes: int):
    require(shutil.disk_usage(root).free >= size + reserve_bytes, "STORAGE_LIMIT", 507)


def checked_json(path: Path, reference: str):
    paths.validate(paths.checksum(path) == reference)
    return json.loads(path.read_bytes())


@dataclass(frozen=True, slots=True)
class Install:
    root: Path
    owner: str
    reserve_bytes: int

    def __post_init__(self):
        paths.identity(self.owner)

    @property
    def pending(self):
        return self.root / ".curio-preparation" / self.owner

    @property
    def installed(self):
        return self.root / "users" / self.owner

    def scratch(self, *, create=False):
        paths.directory(self.pending.parent, create=create)
        paths.directory(self.pending, create=create)
        marker = self.pending / ".owner"
        if create and not any(self.pending.iterdir()):
            write_private(marker, self.owner)
        paths.file(marker)
        paths.validate(json.loads(marker.read_bytes()) == self.owner)
        return self.pending

    def snapshot(self, reference: str | None) -> str:
        reserve(self.root, 1024 * 1024, self.reserve_bytes)
        paths.users(self.root, create=True)
        paths.validate(not os.path.lexists(self.installed))
        scratch = self.scratch(create=True)
        report = {
            "owner": self.owner,
            "kind": "provision",
            "enabled": json.loads(reference or "[]"),
        }
        write_private(scratch / "snapshot.json", report)
        paths.sync_tree(scratch)
        return paths.checksum(scratch / "snapshot.json")

    def stage(self, reference: str) -> str:
        scratch = self.scratch()
        report = checked_json(scratch / "snapshot.json", reference)
        paths.validate(report["owner"] == self.owner and report["kind"] == "provision")
        container = paths.directory(scratch / "install", create=True)
        dest = container / self.owner
        paths.remove_tree(dest)
        paths.directory(dest, create=True)
        reserve(self.root, 1024 * 1024, self.reserve_bytes)
        report["database"] = owned_library.prepare_library(dest / SOURCE, self.owner)
        report["connections"] = credentials.initialize_connections(
            paths.tree_io(dest), self.owner, self.root, enabled=set(report["enabled"])
        )
        for name in ("backups", "attachments", "exports"):
            (dest / name).mkdir(mode=0o700, exist_ok=True)
        report["installed"] = inventory(dest)
        write_private(dest / REPORT, report)
        paths.sync_tree(dest)
        digest = paths.checksum(dest / REPORT)
        self.verify(dest, digest)
        return digest

    def verify(self, directory: Path, reference: str):
        paths.directory(directory)
        report = checked_json(directory / REPORT, reference)
        paths.validate(report["owner"] == self.owner and report["kind"] == "provision")
        paths.validate(report["installed"] == inventory(directory))
        # A job may have completed staging on the previous account release.
        stamp = owned_library.verify_owner(
            directory / SOURCE,
            self.owner,
            allow_legacy=report["database"]["schema_version"] in owned_library.LEGACY,
        )
        paths.validate(stamp == report["database"]["library_id"])
        credentials.verify_connections(paths.tree_io(directory), self.owner, self.root)
        return stamp

    def publish(self, reference: str):
        paths.users(self.root)
        staged = paths.directory(self.scratch() / "install") / self.owner
        paths.validate(os.path.lexists(staged) != os.path.lexists(self.installed))
        if os.path.lexists(staged):
            self.verify(staged, reference)
            staged.rename(self.installed)
            paths.sync(self.installed.parent)
            paths.sync(staged.parent)
        self.verify(self.installed, reference)

    def finish(self, reference: str):
        paths.users(self.root)
        self.verify(self.installed, reference)
        if os.path.lexists(self.pending):
            paths.directory(self.pending.parent)
            # The verified, published directory and receipt are authoritative.
            # An interrupted cleanup may already have removed the scratch marker.
            paths.remove_tree(self.pending)
        return self.installed
