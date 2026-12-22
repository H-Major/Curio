"""Host program observations. Signed package versions keep their own schema."""

import json
import re
from typing import Annotated

from packaging.version import InvalidVersion, Version
from pydantic import Field

TOKEN = r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}"
ObservedVersion = Annotated[str, Field(pattern=f"^{TOKEN}$")]


def valid(value):
    return isinstance(value, str) and re.fullmatch(TOKEN, value) is not None


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError
    return record


def observed(output: bytes, *names: str) -> str:
    """Accept a single version, optionally branded, or structured CLI output."""
    raw = output.decode().strip()
    if raw.startswith("{"):
        data = json.loads(raw, object_pairs_hook=_unique)
        if "name" in data and data["name"] not in names:
            raise ValueError
        value = data.get("version")
    else:
        prefix, space, value = raw.partition(" ")
        if space:
            if prefix not in names:
                raise ValueError
            value = value.lstrip(" ")
        else:
            value = prefix
    if not valid(value):
        raise ValueError
    # Keep all qualifiers for identity/revocation. The conventional v is
    # decoration on numeric releases only, never on a named channel.
    return value[1:] if re.match(r"^v[0-9]", value) else value


def comparable(value: str) -> Version | None:
    try:
        return Version(value)
    except InvalidVersion:
        return None
