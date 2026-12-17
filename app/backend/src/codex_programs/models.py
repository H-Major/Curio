"""Public connection snapshots and machine-private preferences."""

from typing import Literal

from pydantic import Field, model_validator

from contracts import Contract

Source = Literal["auto", "domestic_first", "official"]
Target = Literal["cli", "adapter"]
Origin = Literal["path", "desktop", "app", "legacy", "manual", "experiment"]
Mode = Literal["auto", "manual"]


class Pin(Contract):
    path: str
    identity: str


class Preferences(Contract):
    cli: Pin | None = None
    adapter: Pin | None = None
    download_source: Source = "auto"
    # Old database paths are suggestions only. Never use for discovery.
    pending_cli: str = ""
    pending_adapter: str = ""
    cli_release: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    adapter_release: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class Component(Contract):
    status: Literal[
        "ready", "missing", "incompatible", "restricted", "changed", "timeout"
    ] = "missing"
    source: Origin | None = None
    path: str | None = None
    version: str | None = None
    error: str | None = None
    manual_path: str = ""
    pending_path: str = ""


class Candidate(Contract):
    candidate_id: str
    path: str
    source: Origin
    version: str


class Installation(Contract):
    task_id: str | None = None
    target: Target = "cli"
    stage: Literal[
        "idle",
        "preparing",
        "downloading",
        "verifying",
        "installing",
        "checking",
        "completed",
        "failed",
        "cancelled",
    ] = "idle"
    source: Literal["cache", "official", "domestic"] | None = None
    downloaded: int = 0
    total: int | None = None
    cancellable: bool = False
    restarted: bool = False
    detail: Literal["reconnecting", "switching", "discarded"] | None = None
    error: str | None = None


class State(Contract):
    platform: str
    mode: Mode
    program: Component
    adapter: Component
    candidates: list[Candidate]
    download_source: Source
    installable: bool
    cli_version: str
    cli_size: int | None
    adapter_size: int
    installation: Installation


class Paths(Contract):
    codex_path: str = Field(default="", max_length=4096)
    acp_adapter_path: str = Field(default="", max_length=4096)

    @model_validator(mode="after")
    def require_fields(self):
        if not self.model_fields_set:
            raise ValueError("missing path")
        return self


class Select(Contract):
    candidate_id: str = Field(min_length=1, max_length=64)


class Line(Contract):
    download_source: Source


class Install(Contract):
    target: Target


class Cancel(Contract):
    task_id: str = Field(min_length=1, max_length=64)
