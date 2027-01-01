import os
from pathlib import Path

from ..project_files import rows


def projects():
    data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode"
    db = data / (os.getenv("OPENCODE_DB") or "opencode.db")
    # Older versions have no archive column. "/" is the global non-repository project.
    columns = {row[1] for row in rows(db, "pragma table_info(project)")}
    active = " AND time_archived IS NULL" if "time_archived" in columns else ""
    title = "name" if "name" in columns else "NULL"
    yield from rows(
        db, f"SELECT worktree, {title} FROM project WHERE worktree != '/'" + active
    )
    for table in ("session_v2", "session"):
        yield from rows(
            db,
            f"SELECT DISTINCT directory, NULL FROM {table} WHERE project_id='global'",
        )
