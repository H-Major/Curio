"""Host-only version state and public, path-free action descriptions."""

from typing import Literal

from pydantic import Field

from contracts import Contract

from .metadata import Component, Package, Version

Source = Literal["auto", "domestic_first", "official"]
Operation = Literal["install", "update", "rollback"]


class File(Contract):
    upstream: bool = Field(default=False, exclude_if=lambda v: not v)
    directory: str = Field(pattern=r"^([a-f0-9]{32}|legacy)$")
    package: Package
    data_format: int
    app_from: Version
    app_until: Version


class Combination(Contract):
    files: dict[Component, File] = Field(default_factory=dict)
    external: dict[Component, str] = Field(default_factory=dict)


class History(Contract):
    current: Combination = Field(default_factory=Combination)
    previous: Combination | None = None
    previous_error: Literal["VERSION_DATA", "VERSION_REVOKED"] | None = None


class Attempt(Contract):
    versions: dict[Component, str]
    total: int
    error: str | None = None


class Installation(Contract):
    task_id: str | None = None
    target: Component = "cli"
    operation: Operation = "install"
    attempts: list[Attempt] = Field(default_factory=list)
    attempt: int = 0
    reason: str | None = None
    stage: Literal[
        "idle",
        "preparing",
        "downloading",
        "verifying",
        "installing",
        "checking",
        "waiting_idle",
        "switching",
        "completed",
        "failed",
        "cancelled",
    ] = "idle"
    source: Literal["cache", "official", "domestic"] | None = None
    downloaded: int = 0
    total: int | None = None
    cancellable: bool = False
    restarted: bool = False
    detail: Literal["reconnecting", "switching", "discarded", "repacking"] | None = None
    error: str | None = None


class Current(Contract):
    version: str
    source: str
    managed: bool
    revoked: str | None = None


class Action(Contract):
    action_id: str
    versions: dict[Component, str]
    download_size: int
    reversible: bool


class Snapshot(Contract):
    current: dict[Component, Current]
    recommended: dict[Component, str]
    previous: dict[Component, str]
    fallback_count: int
    download_size: int
    download_source: Source
    mirror: bool
    last_success: int | None
    check_error: str | None
    unavailable: str | None
    update: Action | None
    update_error: str | None
    rollback: Action | None
    rollback_error: str | None
    installation: Installation


class Check(Contract):
    trigger: Literal["open", "manual"]


class Switch(Contract):
    action_id: str = Field(pattern=r"^[a-f0-9]{64}$")
