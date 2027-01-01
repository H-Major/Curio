"""Only the Harness administrator response exposes host locations."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, PrivateAttr, model_validator

from contracts import Contract
from harness_plugins import versions as observed_versions
from harness_plugins.registry import BUILTINS
from harness_versions import metadata as md
from harness_versions.models import Action, History, Snapshot, Source

HARNESSES = BUILTINS.ids


@dataclass(frozen=True, slots=True)
class Program:
    harness_id: str
    executable: Path
    acp: Path | None = None
    node: Path | None = None
    fingerprint: str = ""
    version: str = ""
    source: str = "host"
    acp_version: str | None = None
    dependencies: tuple[Path, ...] = ()
    script: Path | None = None
    artifact_digest: str | None = None
    runtime_digest: str | None = None
    adapter_digest: str | None = None
    # Derived from the verified managed receipt, never from a host selection.
    wheel_package: md.Package | None = None
    electron: bool = False
    # Assigned by the owning service only. Never serialized or compared as file identity.
    permits: Callable | None = field(default=None, compare=False, repr=False)

    def accepted(self):
        return bool(self.permits and self.permits(self))


class Pin(Contract):
    path: str = Field(min_length=1, max_length=4096)
    digest: md.Digest
    directory: str = Field(pattern="^[a-f0-9]{32}$")
    version: observed_versions.ObservedVersion | Literal[""] = ""
    npm: bool = False
    electron: bool = Field(default=False, exclude_if=lambda value: not value)
    development_digest: md.Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    # The imported selection and its fingerprint keep the original path.
    # A verified move is process-local and must be rediscovered on restart.
    _relocated: str | None = PrivateAttr(default=None)

    @property
    def location(self) -> str:
        return self._relocated or self.path

    def entry(self, auto_entry: str | None) -> Path:
        return Path(self._relocated or auto_entry or self.path)

    @property
    def identity(self):
        # Preserve the identity of existing imports and their rollback records.
        parts = [self.path, self.digest]
        if self.development_digest:
            parts.append(self.development_digest)
        return md.digest(parts)


class Selection(Contract):
    # The original shim may resolve to a different release after a package update.
    auto_entry: str | None = Field(
        default=None, max_length=4096, exclude_if=lambda v: v is None
    )
    # Missing on older and manual selections. Never infer permission to switch sources.
    automatic_primary: bool = Field(default=False, exclude_if=lambda v: not v)
    range_fingerprint: md.Digest | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    native_fingerprint: md.Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # An older saved confirmation was made under driver and sandbox ABI 1.
    native_abi: list[md.Number] | None = Field(
        default=None, min_length=2, max_length=2, exclude_if=lambda value: value is None
    )
    history: History = Field(default_factory=History)
    source: Source = "auto"
    pins: dict[md.Component, Pin] = Field(default_factory=dict)
    node: Pin | None = None
    fingerprint: md.Digest | None = None


class Candidate(Contract):
    desktop: bool = Field(default=False, exclude_if=lambda value: not value)
    candidate_id: md.Digest
    component: md.Component
    path: str
    version: str | None = None


class HostState(Contract):
    desktop_only: bool = Field(default=False, exclude_if=lambda v: not v)
    desktop: bool = Field(default=False, exclude_if=lambda value: not value)
    harness_id: md.Harness
    platform: str
    path: str
    adapter_path: str
    candidates: list[Candidate]
    download_source: Source
    error: str | None
    runtime_available: bool | None


class ComponentState(Contract):
    id: str
    label: str
    source: Literal["host", "managed", "missing"]
    version: str | None


class AcceptanceComponent(Contract):
    id: str
    label: str
    current_version: str | None
    min_version: str | None
    max_version: str | None


class Qualification(Contract):
    components: list[AcceptanceComponent] = Field(default_factory=list)
    repository_sync: bool = False
    current_version: str | None
    adapter_version: str | None
    paired: bool
    min_version: str | None
    max_version: str | None
    reason: str
    execution_id: md.Digest | None
    sources: list[str]
    actions: list[str]
    job_id: str | None
    active_job_ids: list[str]
    resume_required: bool


class LatestInstall(Contract):
    channel: Literal["latest"]


class Versions(Snapshot):
    latest_install: bool = Field(default=False, exclude_if=lambda v: not v)
    automatic: Literal["checking", "incompatible", "unavailable"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    qualification: Qualification
    repair: Action | None = None
    components: list[ComponentState]
    install_reason: (
        Literal["no_approved_package", "runtime_required", "busy", "unavailable"] | None
    )
    install: Action | None
    uninstall: Action | None
    busy: bool
    runtime_required: bool
    readiness: Literal["busy", "not_selected", "unqualified", "unavailable", "ready"]


class PathSelection(Contract):
    path: str | None = Field(default=None, max_length=4096)
    candidate_id: md.Digest | None = None

    @model_validator(mode="after")
    def exactly_one(self) -> Self:
        if len(self.model_fields_set) != 1 or (
            self.path is None and self.candidate_id is None
        ):
            raise ValueError
        return self
