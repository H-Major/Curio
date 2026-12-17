"""Only preferences are persisted. All other fields describe this host now."""

from typing import Literal

from contracts import Contract

Mode = Literal["auto", "off"]
Source = Literal["domestic_first", "official"]
Execution = Literal["sandbox", "direct", "blocked"]
Platform = Literal["linux", "wsl2", "windows", "macos", "other"]


class Preferences(Contract):
    mode: Mode = "auto"
    download_source: Source = "domestic_first"


class Component(Contract):
    name: Literal["Bubblewrap", "AppContainer", "App Sandbox", "unknown"]
    status: Literal[
        "checking", "ready", "missing", "incompatible", "restricted", "error"
    ]
    installable: bool = False
    reason: str | None = None


class Installation(Contract):
    stage: Literal[
        "idle",
        "downloading",
        "verifying",
        "authorizing",
        "installing",
        "checking",
        "completed",
        "failed",
        "cancelled",
    ] = "idle"
    cancellable: bool = False
    source: Literal["cache", "domestic", "official", "system", "bundled"] | None = None
    downloaded: int = 0
    total: int | None = None
    error: str | None = None


class Harness(Contract):
    harness_id: str
    protection: Literal["native", "system"]
    next_run: Literal["sandbox", "direct", "blocked", "native"]
    sandbox_tasks: int = 0
    direct_tasks: int = 0
    sandbox_processes: int = 0
    direct_processes: int = 0
    lan_paused: bool = False
    reason: str | None = None


class State(Preferences):
    platform: Platform
    component: Component
    harnesses: list[Harness]
    reader_ready: bool
    installation: Installation
