"""Personal DTOs. Never serialize disk profiles or native CLI material."""

from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, SecretStr, StringConstraints, model_validator

from contracts import Contract, PersonalConnection
from opencode.efforts import LEVEL_PATTERN, MAX_LEVELS
from personal_credentials.models import Identifier, ModelId

Alias = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Selector = Annotated[
    str, Field(min_length=1, max_length=1024, pattern=r"^[^\s\x00-\x1f\x7f]+$")
]
Level = Annotated[str, Field(pattern=LEVEL_PATTERN)]
Key = Annotated[SecretStr, Field(min_length=1, max_length=8192)]
LoginId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]


class Empty(Contract):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Replace(Empty):
    replace_id: Identifier | None = None


class Named(Replace):
    alias: Alias


class Console(Replace):
    kind: Literal["console"]
    alias: Alias = "OpenCode Console"


class LoginIdBody(Empty):
    login_id: LoginId


class GoogleFinish(LoginIdBody):
    code: Key


class Codex(Replace):
    login_id: LoginId | None = None
    prefer_browser: bool = False


class OpenCode(Replace):
    kind: Literal["free", "console", "provider", "custom"]
    alias: Alias | None = None
    provider: str | None = Field(default=None, max_length=64)
    key: Key | None = None
    endpoint_id: Identifier | None = None
    model_id: ModelId | None = None


class OfficialKey(Named):
    key: Key


class Native(Empty):
    id: ModelId
    label: Alias | None = None
    context_window: int | None = Field(default=None, gt=0, le=100000000)


class Dsh(Named):
    kind: Literal["api_key", "custom"]
    key: Key | None = None
    endpoint_id: Identifier | None = None
    protocol: Literal["openai_chat", "anthropic_messages"] | None = None
    models: list[Native] = Field(default_factory=list, max_length=256)


class Rename(Empty):
    enabled: bool | None = None
    alias: Alias | None = None

    @model_validator(mode="after")
    def changed(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, k) is None for k in self.model_fields_set
        ):
            raise ValueError("missing change")
        return self


class Edit(Rename):
    models: list[Native] | None = Field(default=None, min_length=1, max_length=256)


class Efforts(Empty):
    model: Selector
    efforts: list[Level] | None = Field(min_length=1, max_length=MAX_LEVELS)


class Verify(Empty):
    model: Selector
    read: bool
    search: bool
    confirmed: bool


class Tools(Contract):
    text: bool
    read: bool
    search: bool
    read_search: bool


LoginState = Literal["pending", "ready", "failed", "expired", "complete"]
LoginFailure = Literal["UNSUPPORTED_REGION", "PROXY_UNAVAILABLE"]


class Login(Contract):
    state: LoginState
    failure_reason: LoginFailure | None = None
    login_id: LoginId
    url: str | None = Field(repr=False)
    device_code: str | None = Field(repr=False)
    expires_at: str
    masked_identity: str | None


class Balance(Contract):
    amount: str = Field(pattern=r"^-?\d{1,18}(\.\d{1,12})?$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    checked_at: str


class NativeView(Contract):
    id: str
    label: str | None
    context_window: int | None
    efforts: list[str]


class Summary(PersonalConnection):
    intranet_url: str | None = None
    masked_identity: str | None
    protocol: str | None
    models: list[NativeView]
    balance: Balance | None
    method: Literal["oauth", "api_key", "anonymous", "host"]
    verified: bool
    error: str | None


class Page(Contract):
    harness_id: str
    enabled: bool
    revision: int
    connections: list[Summary]
    global_enabled: bool
    reason: (
        Literal["GLOBAL_DISABLED", "PERSONAL_DISABLED", "HARNESS_UNAVAILABLE"] | None
    )
    providers: dict[str, str]
    login_supported: bool
    key_supported: bool
    local_supported: bool
    reader_ready: bool
    login: Login | None


class LocalChoice(Empty):
    candidate_id: str = Field(pattern=r"^[0-9]{1,12}\.[a-f0-9]{64}$")


IntranetToken = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class LocalTarget(Empty):
    intranet_token: IntranetToken | None = Field(repr=False)


class LocalConfirm(LocalChoice):
    intranet_token: IntranetToken | None = Field(default=None, repr=False)


class LocalItem(LocalChoice):
    name: str
    method: Literal["api_key", "oauth"]
    base_url: str | None
    models: int
    replace_id: Identifier | None


class LocalList(Empty):
    revision: int
    items: list[LocalItem]
