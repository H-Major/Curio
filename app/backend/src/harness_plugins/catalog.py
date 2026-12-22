"""Lossless native values, kept separate from paths, commands and public selectors."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Any, TypeGuard

from pydantic import AfterValidator

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")


def valid(value: Any) -> TypeGuard[str]:
    # Byte budgets are enforced on the whole request, provider response and
    # private manifest. Never coerce, trim or normalize a routing identifier.
    return isinstance(value, str) and bool(value.strip()) and not _CONTROL.search(value)


def checked(value: str) -> str:
    if not valid(value):
        raise ValueError("invalid native value")
    return value


NativeValue = Annotated[str, AfterValidator(checked)]


def choices(options) -> dict[str, str]:
    """Accept flat or grouped protocol options, preserving order and labels."""
    values: dict[str, str] = {}
    for group in options if isinstance(options, list) else ():
        if not isinstance(group, dict):
            continue
        items = group.get("options", [group])
        for row in items if isinstance(items, list) else ():
            if isinstance(row, dict) and valid(value := row.get("value")):
                label = row.get("label") or row.get("name")
                values.setdefault(value, label if valid(label) else value)
    return values


def effort_fields(options, default=None):
    labels = choices(options)
    return {
        "efforts": list(labels),
        "effort_labels": {v: label for v, label in labels.items() if label != v},
        "default_effort": default if valid(default) and default in labels else None,
    }


def selection_id(legacy, owner, harness, cid, native):
    if (
        len(legacy) <= 1024
        and not re.search(r"\s", legacy)
        and not legacy.startswith("m2:")
    ):
        return legacy
    scope = [owner, harness, cid, native.source, native.billing, native.id]
    return (
        "m2:"
        + hashlib.sha256(json.dumps(scope, separators=(",", ":")).encode()).hexdigest()
    )
