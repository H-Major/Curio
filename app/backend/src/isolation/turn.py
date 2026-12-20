"""Inputs for a single non-reusable, authorized invocation."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from personal_credentials import Model


@dataclass(slots=True, repr=False)
class Turn:
    model: Model
    effort: str | None
    search: bool
    prompt: Any
    delta: Any
    usage: Any
    approve: Any
    images: Any = None
    activity: Any = None
    replace: Any = None
    reader: Path | None = None
    token: str | None = None
    broker: Any = None
    quota: Any = None

    def servers(self, plan):
        if not self.reader or not self.token:
            return []
        from .process import MCP

        plan.reader = self.reader
        return [
            {
                "name": "curiotree-attachments",
                "command": MCP[0],
                "args": [MCP[1]],
                "env": [
                    {"name": "CURIOTREE_READER_SOCK", "value": MCP[2]},
                    {"name": "CURIOTREE_READER_TOKEN", "value": self.token},
                ],
            }
        ]
