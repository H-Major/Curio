"""Pure plugin descriptions. Importing the registry must not load a driver."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .releases import AcceptanceSource, ComponentSource


@dataclass(frozen=True)
class Features:
    connections: Literal["single", "multiple"]
    group_by: Literal["flat", "provider", "connection"]
    methods: tuple[str, ...]
    custom_endpoint: bool = False
    edit_efforts: bool = False
    verify_tools: bool = False
    subscription: bool = False
    balance: bool = False
    meter: Literal["none", "windows", "go"] = "none"
    compact_id: bool = False
    catalog_requires_fingerprint: bool = False
    local_login: bool = False
    replace_text: bool = False
    supports_title: bool = True
    supports_summary: bool = True

    def public(self):
        return {
            "connections": self.connections,
            "group_by": self.group_by,
            "methods": list(self.methods),
            "custom_endpoint": self.custom_endpoint,
            "edit_efforts": self.edit_efforts,
            "verify_tools": self.verify_tools,
        }


@dataclass(frozen=True)
class Release:
    catalog_id: str
    format: int
    profile: str
    published: bool = True
    acceptance: AcceptanceSource | None = None


@dataclass(frozen=True)
class Component:
    id: str
    dependencies: tuple[str, ...] = ()
    bundled: bool = True
    acceptance: ComponentSource | None = None


@dataclass(frozen=True)
class DevelopmentHelper:
    """Optional companion from the selected CLI package for native sessions."""

    name: str
    # For older selections only, exact pairs of CLI and companion digests.
    legacy: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Desktop:
    """Optional local CLI source. Callbacks run in a filesystem worker."""

    locations: Callable[[], Iterable[Path]]
    matches: Callable[[Path], bool]
    verify: Callable[[Path], None]
    # Only an identical desktop installation that moved, never an upgrade.
    relocated: Callable[[Path], Path | None] | None = None
    # Materialize a desktop SDK as a closed Node package, independent of the GUI.
    project: Callable | None = None


@dataclass(frozen=True)
class Program:
    entry: str
    components: tuple[Component, ...]
    script: bool = False
    binary_name: str | None = None
    # Optional extra handshake with a temporary, credential-free profile.
    probe: Callable[[object, str], Awaitable[None]] | None = None

    # Execution policy applies this per-program allowlist before adding TLS trust.
    environment: frozenset[str] = frozenset()
    ca_variable: str | None = None
    development_helper: DevelopmentHelper | None = None
    desktop: Desktop | None = None
    # Known local installers, after the current terminal's search path.
    installations: Callable[[], Iterable[Path]] | None = None

    @property
    def sdk(self):
        return self.desktop.project if self.desktop else None

    @property
    def script_entry(self):
        return "bridge.mjs" if self.sdk else "lib/bin.js"

    @property
    def internal(self) -> tuple[str, ...]:
        """Only bundled non-entry components may be fetched without a primary install."""
        return tuple(c.id for c in self.components if c.bundled and c.id != self.entry)

    @property
    def targets(self) -> dict[str, ComponentSource]:
        return {c.id: c.acceptance for c in self.components if c.acceptance}

    @property
    def paired(self):
        return any(c.id == "adapter" for c in self.components)


@dataclass(frozen=True)
class KeyProfile:
    kind: str
    provider: str
    encode: Callable[[str], object] = str


@dataclass(frozen=True)
class BrowserLogin:
    """Reviewed OAuth request. Only state and the S256 challenge vary per login."""

    path: str
    parameters: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class HarnessSpec:
    id: str
    display_name: str
    features: Features
    program: Program
    release: Release
    driver: Callable
    selection: Callable
    routes: Literal["device", "provider", "key", "oauth_key", "native"]
    login_host: str
    login_path: str
    login_kind: str
    login_provider: str
    key_profile: KeyProfile | None = None
    login_redirect: str | None = None
    contract_version: int = 1
    browser_login: BrowserLogin | None = None
    local_sources: Callable | None = None
    native_sources: Callable | None = None
    development: Callable | None = None
    # The plugin inserts Curio’s demo instructions in a system channel.
    demo_system: bool = False
    local_intranet: bool = False
    # A single window report may cover several pools. Unknown models opt out.
    quota_group: Callable[[str], str | None] | None = None
    # Shared online budget for multi-step subscription discovery, in seconds.
    oauth_check_seconds: int | None = None
    resources: frozenset[
        Literal[
            "attachments",
            "search",
            "combined",
            "custom_search",
            "execution",
            "delegation",
        ]
    ] = frozenset()
    # Some native profiles need the managed ACP route for ordinary answers.
    requires_managed_chat: Callable[[object], bool] | None = None

    @property
    def icon_key(self):
        return self.id

    @property
    def components(self):
        return self.program.components

    def make_adapter(self, runtime, broker, tools):
        from workspaces.provider import Provider

        return Provider(runtime, self.id, broker, tools)
