"""Machine-only dsh connections. Host secrets are referenced, never persisted."""

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import Field, StringConstraints, field_validator, model_validator

from contracts import Contract
from db import require
from harness_versions.models import History, Source
from private_files import is_link, write_private

HARNESS = "dsh"
AUTH = "DSH_AUTH"
CHANGED = "DSH_RECONFIRM"
POLICY = "DSH_POLICY_UNAVAILABLE"
BUSY = "DSH_BUSY"
MISSING = "DSH_MISSING"
VERSION = "DSH_VERSION"
STORE = "DSH_STORAGE"
FAILURE = "DSH_UNAVAILABLE"
ID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Alias = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=60,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Protocol = Literal["openai_chat", "anthropic_messages"]
Kind = Literal["account", "api_key", "custom"]
OFFICIAL = "deepseek-account-platform/default"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def address(raw: str, protocol: Protocol, *, native=False) -> str:
    value = raw.strip().rstrip("/")
    url = urlsplit(value)
    host = url.hostname or ""
    if (
        not host
        or url.scheme not in ("http", "https")
        or url.username is not None
        or url.password is not None
        or url.port == 0
        or not re.fullmatch(r"[a-zA-Z0-9_.:\[\]-]+", url.netloc)
        or not re.fullmatch(r"[/a-zA-Z0-9_~.-]*", url.path)
        or any(x in value for x in ("#", "?", "\\", "\t", "\n", "\r"))
        or ".." in url.path.split("/")
        or "." in url.path.split("/")
        or "//" in url.path
        or url.path.endswith(("/chat/completions", "/messages"))
        or (protocol == "anthropic_messages" and url.path.endswith("/v1"))
    ):
        raise ValueError("invalid base URL")
    if not native and url.scheme == "http" and host != "localhost":
        ip = ipaddress.ip_address(host)
        if (
            not (ip.is_loopback or ip.is_private)
            or ip.is_link_local
            or ip.is_unspecified
        ):
            raise ValueError("public endpoints require TLS")
    return value


class Model(Contract):
    id: Annotated[
        str, Field(min_length=1, max_length=256, pattern=r"^[^\s\x00-\x1f\x7f]+$")
    ]
    label: Alias | None = None
    context_window: int | None = Field(default=None, gt=0, le=100000000)
    efforts: list[str] = Field(default_factory=list, max_length=16)

    @field_validator("efforts")
    @classmethod
    def known_efforts(cls, v):
        if not all(re.fullmatch(r"[a-z0-9_-]{1,32}", x) for x in v):
            raise ValueError("invalid effort")
        return v


class Route(Contract):
    kind: Kind
    protocol: Protocol | None = None
    base_url: str | None = Field(default=None, max_length=2048)
    models: list[Model] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def route(self, info):
        if self.kind == "custom":
            if (
                not self.protocol
                or not self.base_url
                or not self.models
                or len({m.id for m in self.models}) != len(self.models)
            ):
                raise ValueError("incomplete model service")
            self.base_url = address(
                self.base_url,
                self.protocol,
                native=bool(info.context and info.context.get("native")),
            )
        elif self.protocol or self.base_url or self.models:
            raise ValueError("official route cannot be overridden")
        return self

    @property
    def provider(self):
        return {
            "account": "deepseek-account",
            "api_key": "deepseek-official",
            "custom": "curio",
        }[self.kind]


class ToolCheck(Contract):
    program: str
    read: bool = False
    search: bool = False
    read_search: bool = False


class Profile(Route):
    id: ID = Field(default_factory=lambda: uuid4().hex)
    alias: Alias
    enabled: bool = True
    origin: Literal["host", "app"] = "app"
    source_id: str | None = None
    stamp: str
    masked_identity: str | None = None
    identity: str | None = None
    secret: ID | None = None
    verified_tools: dict[str, ToolCheck] = Field(default_factory=dict)

    @field_validator("alias")
    @classmethod
    def trim(cls, v):
        if not v.strip():
            raise ValueError("empty alias")
        return v.strip()

    @model_validator(mode="after")
    def ownership(self):
        if (
            (self.origin == "host") != bool(self.source_id)
            or (self.origin == "host" and self.secret)
            or (self.kind == "account" and not self.identity)
        ):
            raise ValueError("invalid credential owner")
        return self

    def selection_id(self, native):
        return "dsh-" + digest([self.id, native])[:40]


class Selection(Contract):
    path: str
    fingerprint: str
    source: Literal["app", "cli", "desktop"]


class Settings(Contract):
    format: Literal[1] = 1
    salt: str = Field(default_factory=lambda: secrets.token_hex(32))
    selection: Selection | None = None
    connections: list[Profile] = Field(default_factory=list)
    history: History = Field(default_factory=History)
    download_source: Source = "auto"

    @classmethod
    def read(cls, root: Path):
        check_root(root)
        path = root / "connections.json"
        if not path.exists():
            return cls()
        require(not is_link(path) and path.stat().st_size < 16 * 1024**2, STORE, 503)
        return cls.model_validate_json(path.read_bytes())

    def stamp(self, value):
        return hmac.digest(
            bytes.fromhex(self.salt), digest(value).encode(), "sha256"
        ).hex()

    def save(self, root):
        check_root(root)
        write_private(root / "connections.json", self.model_dump())


def check_root(root: Path):
    require(
        not any(
            is_link(p)
            for p in (root, root.parent, root / "secrets", root / "connections.json")
        ),
        STORE,
        503,
    )


def secret_path(root: Path, key: str):
    check_root(root)
    require(re.fullmatch("[a-f0-9]{32}", key), STORE, 503)
    path = root / "secrets" / (key + ".json")
    require(not is_link(path), STORE, 503)
    return path
