"""Atomically replace host-only JSON. No secrets or machine settings in the library."""

import json
import os
import tempfile
from pathlib import Path


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def write_private(path: Path, data) -> bytes:
    content = json.dumps(data, ensure_ascii=False).encode()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            name.replace(path)
            return content
        finally:
            name.unlink(missing_ok=True)
