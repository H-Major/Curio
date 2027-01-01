import os
from pathlib import Path

from ..project_files import document


def projects():
    home = Path(os.getenv("DSH_HOME") or Path.home() / ".dsh")
    tables = document(home / "storages/workspace.json").get("tables")
    workspaces = tables.get("workspaces") if isinstance(tables, dict) else None
    if isinstance(workspaces, dict):
        for entry in workspaces.values():
            if isinstance(entry, dict):
                yield entry.get("path"), entry.get("title")
