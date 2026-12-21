"""Recover only the owner's known selection IDs from frozen local metadata."""

import os
from pathlib import Path

from db import canonical_id, require
from personal_credentials import Manifest, Model
from personal_credentials.safe import decode, read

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


def single_user(source: Path, owner: str) -> dict[str, list[str]]:
    """Only a legacy custom connection had an explicit persistent model list.

    No pricing/catalog snapshot exists for official sources in that format.
    Never query a new directory or infer a price from the current login.
    """
    path = source / "opencode-home" / "connections.json"
    if not os.path.lexists(path):
        return {}
    result = {}
    for item in decode(read(path, private=False)).get("connections", []):
        if item.get("kind") != "custom" or not item.get("model_id"):
            continue
        cid = item["id"]
        require(canonical_id(cid) and cid not in result, "INVALID_BACKUP", 422)
        result[cid] = [
            selection(
                owner,
                cid,
                Model(
                    id=f"{item['provider']}/{name}", source="custom", billing="provider"
                ),
            )
            for name in item.get("model_ids", [item["model_id"]])
        ]
    return result
