"""Bind a native ACP default without exposing its name or relying on list order."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping

from db import require

from .catalog import choices, valid

CHANGED = "AGENT_CHANGED"


def options(response):
    """Normalize the SDK, raw JSON and pre-indexed options. Reject duplicate selectors."""
    if hasattr(response, "model_dump"):
        response = response.model_dump(mode="json", by_alias=True)
    if isinstance(response, Mapping):
        response = response.get("configOptions", list(response.values()))
    result = {}
    for entry in response or ():
        if hasattr(entry, "model_dump"):
            entry = entry.model_dump(mode="json", by_alias=True)
        if not isinstance(entry, dict) or not valid(entry.get("id")):
            continue
        key = entry["id"]
        require(key not in result, CHANGED, 409)
        result[key] = entry
    return result


def identity(program, config, *, fixed=False):
    selectors = []
    for key, entry in options(config).items():
        if key not in {"mode", "agent"} and entry.get("category") != "mode":
            continue
        current = entry.get("currentValue")
        require(valid(current), CHANGED, 409)
        if entry.get("options"):
            require(current in choices(entry["options"]), CHANGED, 409)
        selectors.append((key, current))
    require(fixed or selectors, CHANGED, 409)
    values = [program.fingerprint, sorted(selectors)]
    return hashlib.sha256(
        json.dumps(values, separators=(",", ":")).encode()
    ).hexdigest()


def confirm(expected, actual):
    # Old manifests may have no native default until the first successful refresh.
    require(not expected or actual == expected, CHANGED, 409)
    return actual


def checklist(args, field, title):
    """A native in-turn checklist may describe steps, never a target or command."""
    return (
        isinstance(args, dict)
        and args.keys() == {field}
        and isinstance(args[field], list)
        and all(
            isinstance(row, dict)
            and row.keys() == {title, "status"}
            and isinstance(row[title], str)
            and isinstance(row["status"], str)
            for row in args[field]
        )
    )
