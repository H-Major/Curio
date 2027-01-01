"""Read only local project metadata. A missing or incompatible index is optional."""

import json
import sqlite3
import tomllib
from contextlib import closing
from pathlib import Path

from codex_programs.paths import local_path


def document(path: Path) -> dict:
    try:
        path = local_path(path)
        if path.is_file() and path.stat().st_size <= 16 * 1024**2:
            text = path.read_text(encoding="utf-8")
            data = tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, RecursionError, RuntimeError):
        pass
    return {}


def rows(path: Path, query: str):
    try:
        path = local_path(path)
        if not path.is_file():
            return
        with closing(
            sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)
        ) as db:
            db.execute("pragma query_only=on")
            db.execute("pragma trusted_schema=off")
            yield from db.execute(query)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        return
