"""Recover only the owner's known selection IDs from frozen local metadata."""

import os
from pathlib import Path

from db import require
from personal_credentials import Manifest
from personal_credentials.safe import read

from .spec import selection


def directories(home: Path, owner: str) -> dict[str, list[str]]:
    source = home / "connections" / "opencode" / "connections.json"
    if not os.path.lexists(source):
        return {}
    manifest = Manifest.model_validate_json(read(source))
    require(
        manifest.owner_id == owner and manifest.harness_id == "opencode",
        "INVALID_BACKUP",
        422,
    )
    result = {}
    for item in manifest.connections:
        cid = item.connection_id
        known = [
            selection(owner, cid, model)
            for model in item.models
            if model.source and model.billing
        ]
        if known:
            result[cid] = known
    return result
