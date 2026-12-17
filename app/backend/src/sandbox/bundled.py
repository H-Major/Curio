"""Release files are matched to the app manifest, then OS-signature checked."""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from db import require
from private_files import is_link

from .models import Installation

MANIFEST = "manifest.json"


def matches(bundle: Path, directory: Path, programs: tuple[str, ...]) -> bool:
    try:
        manifest = bundle / MANIFEST
        if any(
            is_link(p)
            for p in (manifest, bundle, bundle.parent, directory, directory.parent)
        ):
            return False
        records = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(records, dict) or set(records) != set(programs):
            return False
        for name in programs:
            path = directory / name
            if is_link(path) or not path.is_file():
                return False
            size = path.stat().st_size
            if not 0 < size <= 32 * 1024 * 1024:
                return False
            with path.open("rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
            if records[name] != {"size": size, "sha256": digest}:
                return False
        return True
    except (OSError, ValueError):
        return False


def install(bundle, destination, programs, verify, exercise, progress: Installation):
    """Verify and exercise a private staging directory before atomic publication."""
    require(
        verify(bundle) and not is_link(destination.parent), "INSTALL_INTEGRITY", 503
    )
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        staged = Path(temp) / destination.name
        staged.mkdir(mode=0o700)
        for name in programs:
            shutil.copy2(bundle / name, staged / name)
        require(verify(staged), "INSTALL_INTEGRITY", 503)
        progress.stage = "installing"
        require(exercise(staged), "INSTALL_CHECK_FAILED", 503)
        # A concurrent user installation, even a damaged one, is never replaced.
        if not destination.exists():
            staged.rename(destination)
