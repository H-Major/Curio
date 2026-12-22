"""Track observable tool calls within one generation, without retaining arguments."""

from typing import Literal

from harness_plugins import activity as clock

ActivityKind = Literal["search", "attachment"]


class ToolActivity:
    def __init__(self) -> None:
        self._active: dict[str, tuple[str, ActivityKind | None]] = {}
        self._finished: set[str] = set()

    def start(self, call_id: str, name: str, kind: ActivityKind | None) -> None:
        # Repeated progress notifications must not reorder concurrent calls.
        if call_id not in self._active and call_id not in self._finished:
            clock.reserve(192 + len(call_id.encode()))
            self._active[call_id] = (name, kind)
            clock.progress("tool_started")

    def finish(self, call_id: str) -> None:
        if self._active.pop(call_id, None):
            self._finished.add(call_id)
            clock.progress("tool_finished")

    def name_for(self, call_id: str) -> str | None:
        call = self._active.get(call_id)
        return call[0] if call else None

    @property
    def current(self) -> ActivityKind | None:
        return next((kind for _, kind in reversed(self._active.values()) if kind), None)
