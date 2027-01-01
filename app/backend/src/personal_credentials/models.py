"""Disk-only connection metadata. Never return these objects as public DTOs."""

from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness_plugins.catalog import NativeValue
from harness_plugins.registry import BUILTINS
from opencode.efforts import imported_options

HARNESSES = BUILTINS.ids
Harness = Annotated[str, Field(pattern="^(" + "|".join((*HARNESSES, "fake")) + ")$")]
UUID_PATTERN = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
Identifier = Annotated[str, Field(pattern=f"^({UUID_PATTERN}|[0-9a-f]{{32}})$")]
Name = Annotated[
    str, Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Tag = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._-]+$")]
Positive = Annotated[int, Field(ge=1)]
ModelId = CatalogId = NativeValue


class Record(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, hide_input_in_errors=True
    )


class Model(Record):
    id: CatalogId
    # Per-discovery facts. Never write ephemeral authority or observations into a manifest.
    catalog_status: Literal["listed", "unconfirmed", "observed"] = Field(
        default="listed", exclude=True
    )
    unavailable_tools: tuple[Literal["read", "search", "read_search"], ...] = Field(
        default=(), exclude=True
    )
    agent: NativeValue | None = Field(default=None, exclude=True)
    function_tools: bool | None = Field(default=None, exclude=True)
    label: Name | None = None
    context_window: Positive | None = None
    efforts: list[NativeValue] = Field(default_factory=list)
    effort_labels: dict[NativeValue, NativeValue] = Field(
        default_factory=dict, exclude_if=lambda values: not values
    )
    billing: Tag | None = None
    source: Tag | None = None
    default_effort: NativeValue | None = None
    effort_source: Literal["native", "fallback", "imported"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    vision: bool = False
    read_available: bool = False
    search_available: bool = False
    read_search_available: bool = False
    verified: bool = False
    program_fingerprint: Annotated[str, Field(max_length=256)] | None = None


class ManagedKey(Record):
    provider: Tag
    group: Identifier
    suffix: str = Field(max_length=4)


class Profile(Record):
    managed_key: ManagedKey | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    alias: Name
    kind: Tag
    provider: Tag
    purpose: Literal["api_key", "oauth", "anonymous", "host"]
    identity: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")] | None = None
    enabled: bool = True
    endpoint_id: Identifier | None = None
    direct_endpoint: bool = Field(default=False, exclude_if=lambda v: not v)
    intranet_pin: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{64}$", exclude_if=lambda pin: pin is None
    )
    base_url: Annotated[str, Field(max_length=2048)] | None = None
    protocol: Literal["openai_chat", "anthropic_messages", "responses"] | None = None
    models: list[Model] = Field(default_factory=list)
    imported_efforts: dict[CatalogId, dict] = Field(default_factory=dict)
    effort_overrides: dict[CatalogId, list[NativeValue]] = Field(default_factory=dict)

    @property
    def pending_approval(self):
        return self.base_url is not None and self.endpoint_id is None

    @model_validator(mode="after")
    def _destination(self) -> Self:
        if self.managed_key and self.purpose != "api_key":
            raise ValueError("invalid key binding")
        if self.direct_endpoint and (
            self.kind != "custom" or not self.endpoint_id or self.intranet_pin
        ):
            raise ValueError("invalid direct endpoint")
        if self.intranet_pin and (
            not self.endpoint_id
            or self.kind != "custom"
            or self.purpose != "api_key"
            or self.protocol != "openai_chat"
        ):
            raise ValueError("invalid intranet connection")
        if any(
            imported_options(config, compatible=bool(self.base_url)) != config
            for config in self.imported_efforts.values()
        ):
            raise ValueError("invalid effort profile")
        if self.purpose == "host" and self.enabled:
            raise ValueError("inactive reference required")
        if self.base_url is not None:
            parsed = urlsplit(self.base_url)
            if (
                not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or any(c in self.base_url for c in ("#", "?", "\\", "\r", "\n", "\t"))
                or parsed.scheme not in ("https", "http")
                or (
                    self.endpoint_id
                    and parsed.scheme != "https"
                    and not isinstance(self, NativeConnection)
                )
                or not self.protocol
            ):
                raise ValueError("invalid service")
        elif self.endpoint_id or self.protocol:
            raise ValueError("incomplete service")
        return self


class Connection(Profile):
    @model_validator(mode="before")
    @classmethod
    def _read_legacy_scope(cls, data):
        # Old manifests stored a device flag outside the credential binding.
        # Drop it on read without changing IDs, revisions or ciphertext.
        if isinstance(data, dict) and "remote_allowed" in data:
            data = data.copy()
            if type(data.pop("remote_allowed")) is not bool:
                raise ValueError("invalid legacy connection scope")
        return data

    connection_id: Identifier
    revision: Positive = 1
    identity_version: Positive = 1
    # Only a same-identity token rotation can preserve a frozen task's grant.
    rotation_base_revision: Positive | None = None

    @property
    def execution_revision(self):
        return self.rotation_base_revision or self.revision

    credential_ref: Identifier | None = None

    @property
    def needs_reauth(self):
        return (self.purpose != "anonymous" and self.credential_ref is None) or (
            self.purpose == "oauth" and not self.identity
        )

    @model_validator(mode="after")
    def _active(self) -> Self:
        if self.rotation_base_revision and (
            self.purpose != "oauth" or self.rotation_base_revision >= self.revision
        ):
            raise ValueError("invalid rotation base")
        if (self.enabled and (self.needs_reauth or self.pending_approval)) or (
            self.credential_ref and self.purpose in ("anonymous", "host")
        ):
            raise ValueError("invalid credential state")
        return self


class Manifest(Record):
    owner_id: Identifier
    # Offline maintenance must still validate retained, retired credentials.
    # Runtime paths require a registered Harness before opening the file.
    harness_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
    format_version: Literal[1] = 1
    revision: Positive = 1
    activation_revision: Positive = 1
    enabled: bool = False
    connections: list[Connection] = Field(default_factory=list, max_length=512)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = {p.connection_id for p in self.connections}
        if len(ids) != len(self.connections) or (
            (spec := BUILTINS.get(self.harness_id)) is not None
            and spec.features.connections == "single"
            and len(ids) > 1
        ):
            raise ValueError("duplicate credential")
        return self


class NativeConnection(Connection):
    """Ephemeral only. A normal manifest rejects these extra fields."""

    origin: str
    source_revision: str
    default_model: str | None = None
    # A program-owned login is available to the administrator only. It has
    # no exportable credential and must be identified by the CLI on every use.
    host_login: bool = False

    @property
    def needs_reauth(self):
        return self.purpose == "oauth" and not self.identity
