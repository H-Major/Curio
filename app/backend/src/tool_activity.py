"""Track observable tool calls within one generation, without retaining arguments."""

from typing import Literal

ActivityKind = Literal["search", "attachment"]


class ToolActivity:
    def __init__(self) -> None:
        self._active: dict[str, tuple[str, ActivityKind]] = {}

    def start(self, call_id: str, name: str, kind: ActivityKind) -> None:
        # Repeated progress notifications must not reorder concurrent calls.
        self._active.setdefault(call_id, (name, kind))

    def finish(self, call_id: str) -> None:
        self._active.pop(call_id, None)

    def name_for(self, call_id: str) -> str | None:
        call = self._active.get(call_id)
        return call[0] if call else None

    @property
    def current(self) -> ActivityKind | None:
        latest = next(reversed(self._active.values()), None)
        return latest[1] if latest else None
