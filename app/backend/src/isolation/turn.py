"""Inputs for a single non-reusable, authorized invocation."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from personal_credentials import Model
from personal_credentials.safe import VaultError, decode


@dataclass(slots=True)
class Feedback:
    """Only machine-readable, model-specific refusals change discovery evidence."""

    denied: bool = False
    error: str | None = None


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
    target: Any = None
    results: dict[str, str] = field(default_factory=dict)
    private: bool = False
    approval_mode: str | None = None
    operations: Any = None
    native: Any = None
    steering: Any = None
    feedback: Feedback = field(default_factory=Feedback)
    # Only set for a ticket-bound owner invocation, never connection inspection.
    owner_native: bool = False
    personal: bool = False
    # Only the provider can bind an administrator answer to a messaging callback.
    messaging: Any = None

    @property
    def local_state(self):
        return bool(
            self.target
            and self.target.purpose == "answer"
            and not self.private
        )

    def rejection(self, status, raw, *, read_name, search_name):
        if status not in (400, 404, 422):
            return
        try:
            data = decode(raw)
        except (VaultError, ValueError, RecursionError):
            return
        if not isinstance(data, dict) or not isinstance(
            error := data.get("error"), dict
        ):
            return
        code = error.get("code") or error.get("type")
        if error.get("model", self.model.id) != self.model.id:
            return
        if code in ("model_not_found", "model_unsupported", "unsupported_model"):
            self.feedback.denied = True
            self.feedback.error = "MODEL_UNAVAILABLE"
        elif code in (
            "unsupported_tool",
            "tool_not_supported",
            "unsupported_tool_combination",
        ):
            tool = error.get("tool")
            if (
                self.token
                and self.search
                and code == "unsupported_tool_combination"
                and tool == "read_search"
            ):
                self.results["read_search"] = "unsupported"
                self.feedback.error = "SEARCH_UNAVAILABLE"
            elif self.token and read_name and tool == read_name:
                self.results["read"] = "unsupported"
                self.feedback.error = "FILE_READER_UNAVAILABLE"
            elif self.search and search_name and tool == search_name:
                self.results["search"] = "unsupported"
                self.feedback.error = "SEARCH_UNAVAILABLE"

    def read_receipt(self):
        if self.token and self.broker and self.broker.delivered(self.token):
            self.delivered("read")

    def operation_names(self, prefix):
        if not self.operations:
            return set()
        return {prefix + key for key in self.operations.tools}

    def delivered(self, name):
        if name in ("read", "search"):
            self.results[name] = "supported"
            if self.results.get("read") == self.results.get("search") == "supported":
                self.results["read_search"] = "supported"

    def servers(self, plan):
        servers = [self.operations.server(plan)] if self.operations else []
        if not self.reader or not self.token:
            return servers
        from .process import target

        command, script, endpoint = target().paths.reader
        plan.reader = self.reader
        return servers + [
            {
                "name": "curio-attachments",
                "command": command,
                "args": [script],
                "env": [
                    {"name": "CURIO_READER_SOCK", "value": endpoint},
                    {"name": "CURIO_READER_TOKEN", "value": self.token},
                ],
            }
        ]


def refusals(turn, *, read=None, search=None):
    """Only the protocol adapter can identify a tool unambiguously."""
    if not isinstance(turn, Turn):
        return None
    return lambda status, raw: turn.rejection(
        status, raw, read_name=read, search_name=search
    )
