"""Public identity DTOs. Field whitelists also apply to administrator responses."""

from typing import Annotated, Literal

from pydantic import Field

from contracts import Contract
from harness_plugins.registry import BUILTINS

Entry = Literal["local", "public"]
Secret = Annotated[str, Field(repr=False, max_length=2048)]
Email = Annotated[str, Field(max_length=512, repr=False)]


class Empty(Contract):
    pass


class Stopping(Contract):
    status: Literal["stopping"]


class PasswordPair(Contract):
    password: Secret
    password_confirm: Secret


class Setup(PasswordPair):
    email: Email


class ChangePassword(PasswordPair):
    current_password: str | None = Field(
        default=None,
        max_length=2048,
        repr=False,
        description="Optional for existing clients.",
    )


class Verify(Contract):
    password: Secret


class Login(Verify):
    email: Email
    remember: bool


class Accepted(Contract):
    state: Literal["active", "provisioning"]


class LoginUser(Contract):
    id: str
    role: Literal["admin", "demo"]
    email: str


class SessionId(Contract):
    id: str


class SessionDetail(SessionId):
    remember: bool
    access_expires_at: str
    idle_expires_at: str
    absolute_expires_at: str
    reauth_until: str


class SessionBase(Contract):
    entry: Entry
    csrf_token: Secret
    user_access_enabled: Literal[False]
    setup_required: bool | None = None
    local_auto: Literal[True] | None = None


class Anonymous(SessionBase):
    state: Literal["anonymous"]


class RefreshRequired(SessionBase):
    state: Literal["refresh_required"]
    session: SessionId


class Authenticated(SessionBase):
    state: Literal["authenticated"]
    user: LoginUser
    session: SessionDetail
    permissions: list[str]


SessionView = Annotated[
    Anonymous | RefreshRequired | Authenticated, Field(discriminator="state")
]


class Device(Contract):
    id: str
    device: str
    current: bool
    entry: Entry
    created_at: str
    last_active_at: str
    absolute_expires_at: str


class Devices(Contract):
    items: list[Device]


class Event(Contract):
    id: str
    created_at: str
    event: str
    result: str
    actor_id: str | None
    target_id: str | None
    request_id: str


class Page[T](Contract):
    items: list[T]
    next_cursor: str | None


class Activation(Contract):
    enabled: bool


class Harness(Activation):
    harness_id: str


class Policy(Contract):
    revision: int
    demo_enabled: bool
    harnesses: list[Harness]


class NetworkSwitch(Contract):
    public_access_enabled: bool


class Network(NetworkSwitch):
    revision: int


class EndpointInput(Contract):
    harness_id: str = Field(
        pattern="^("
        + "|".join(BUILTINS.matching(lambda spec: spec.features.custom_endpoint))
        + ")$",
        min_length=1,
    )
    base_url: str = Field(min_length=1, max_length=512)


class Endpoint(EndpointInput):
    id: str


class Endpoints(Contract):
    items: list[Endpoint]


class ManagedEndpoints(Endpoints):
    revision: int
