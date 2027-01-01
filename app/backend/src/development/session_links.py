"""A tree retains its source fingerprint across moves and library restores."""

import json
import re

from db import require

PREFIX = "session-import:"


def existing(d) -> set[str]:
    return {
        key
        for (key,) in d.execute(
            """SELECT json_extract(value_json,'$.source') FROM settings
               WHERE key GLOB 'session-import:*'"""
        )
    }


def save(d, tree, source, count):
    d.insert(
        "settings",
        key=PREFIX + tree,
        value_json=json.dumps({"source": source, "turns": count}),
    )


def restore_entries(d):
    entries = {}
    for key, raw in d.execute(
        "SELECT key,value_json FROM settings JOIN trees ON key=? || trees.id", PREFIX
    ):
        doc = json.loads(raw)
        require(
            isinstance(doc, dict)
            and doc.keys() == {"source", "turns"}
            and isinstance(doc["source"], str)
            and re.fullmatch("[a-f0-9]{64}", doc["source"])
            and type(doc["turns"]) is int
            and doc["turns"] > 0,
            "INVALID_BACKUP",
            422,
        )
        entries[key] = raw
    return entries
