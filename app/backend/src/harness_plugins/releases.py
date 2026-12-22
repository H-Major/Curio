"""Strict version selectors, separate from free-form observations of installed CLIs."""

import re
from collections.abc import Callable
from dataclasses import dataclass

PART = r"(?:0|[1-9][0-9]{0,5})"
TRIPLE = rf"{PART}\.{PART}\.{PART}"


def stable(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(rf"v?{TRIPLE}", value):
        raise ValueError("unrecognized stable release")
    return value.removeprefix("v")


@dataclass(frozen=True)
class AcceptanceSource:
    # Only the independent runner supplies the download context.
    resolve: Callable
    normalize: Callable[[str], str] = stable

    def canonical(self, version: str | None):
        return self.normalize(version) if version is not None else None

    def select(self, version, adapter, paired):
        if adapter is not None and (not version or not paired):
            raise ValueError("invalid adapter selector")
        return self.canonical(version), stable(adapter) if adapter is not None else None

    def order(self, version: str):
        from .versions import comparable

        try:
            return comparable(self.normalize(version))
        except (TypeError, ValueError):
            return None
