"""Machine-only connection settings. Opaque choices survive renames, never replacements."""

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import Field, model_validator

from contracts import Contract
from db import require
from harness_versions.models import History, Source
from private_files import is_link, write_private

Id = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Alias = Annotated[
    str, Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Key = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^[!-~]+$")]
AUTH = "ANTIGRAVITY_AUTH"
CHANGED = "ANTIGRAVITY_CHANGED"
ISOLATION = "ANTIGRAVITY_ISOLATION"
UNAVAILABLE = "ANTIGRAVITY_UNAVAILABLE"
VERSION = "ANTIGRAVITY_VERSION"
STORE = "ANTIGRAVITY_STORAGE"
MISSING = "ANTIGRAVITY_MISSING"
BUSY = "ANTIGRAVITY_BUSY"
HARNESS = "antigravity"


def account_id(email: str) -> str:
    return hashlib.sha256(email.casefold().encode()).hexdigest()


def masked(email: str) -> str:
    name, domain = email.split("@")
    return name[:1] + "***" + (name[-1:] if len(name) > 2 else "") + "@" + domain


class ToolCheck(Contract):
    program: Digest
    read: bool
    search: bool


class Profile(Contract):
    id: Id = Field(default_factory=lambda: uuid4().hex)
    alias: Alias
    enabled: bool = True
    method: Literal["host", "private", "gemini_key"]
    identity: Digest | None = None
    login_id: Id | None = None
    key: Key | None = Field(default=None, repr=False)
    verified_tools: dict[str, ToolCheck] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        api = self.method == "gemini_key"
        if (
            not self.alias.strip()
            or api != bool(self.key)
            or api == bool(self.identity)
        ):
            raise ValueError("invalid connection")
        if (self.method == "private") != bool(self.login_id):
            raise ValueError("invalid private login")
        if self.key and self.key in self.alias:
            raise ValueError("choose another label")
        return self

    @property
    def source(self):
        return "gemini_key" if self.method == "gemini_key" else "google"


class Selection(Contract):
    fingerprint: Digest
    source: Literal["path", "manual", "app"]
    path: str = ""


class Settings(Contract):
    selection: Selection | None = None
    history: History = Field(default_factory=History)
    download_source: Source = "auto"
    connections: list[Profile] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_connections(self) -> Self:
        if len({p.id for p in self.connections}) != len(self.connections):
            raise ValueError("duplicate ID")
        keys = [p.key for p in self.connections if p.key]
        if any(key in p.alias for p in self.connections for key in keys):
            raise ValueError("choose another label")
        return self

    @staticmethod
    def check_path(root: Path):
        path = root / "connections.json"
        require(not any(is_link(p) for p in (root.parent, root, path)), STORE, 503)
        if path.exists():
            stat = path.stat()
            require(
                path.is_file() and stat.st_nlink == 1 and stat.st_size < 2**22,
                STORE,
                503,
            )
        return path

    @classmethod
    def read(cls, root: Path) -> Self:
        path = cls.check_path(root)
        return cls.model_validate_json(path.read_bytes()) if path.exists() else cls()

    def save(self, root: Path):
        path = self.check_path(root)
        write_private(path, self.model_dump())


def fields(google: bool):
    return {"context": True, "five_hour": google, "week": google, "monthly": False}


def pool(connection: str, group: str):
    return f"{HARNESS}:{connection}:{group}"


def quota_group(native: str):
    name = native.lower()
    if name.startswith("gemini"):
        return "gemini"
    if name.startswith(("claude", "gpt")):
        return "other"
    return "unknown"


@dataclass
class Quota:
    """Only report unambiguous, fresh remaining percentages for the selected pool."""

    values: dict = field(default_factory=dict)
    seq: int = field(default_factory=lambda: time.time_ns() // 1_000_000)
    updated: float = 0

    def update(self, raw: bytes):
        groups = json.loads(raw)["command"]["data"]["groups"]
        values = {}
        for group in groups:
            name = {"Gemini Models": "gemini", "Claude and GPT models": "other"}.get(
                group.get("name")
            )
            if not name:
                continue
            for b in group["buckets"]:
                field_name = {
                    "Weekly Limit Remaining": "week",
                    "Five Hour Limit Remaining": "five_hour",
                }.get(b.get("name"))
                fraction = b.get("remaining_fraction")
                if (
                    not field_name
                    or type(fraction) not in (int, float)
                    or not 0 <= fraction <= 1
                ):
                    continue
                stamp = b.get("reset_time")
                reset = (
                    int(datetime.fromisoformat(stamp).timestamp() * 1000)
                    if stamp
                    else None
                )
                values[name, field_name] = (round(fraction * 100), reset)
        self.values = values
        self.updated = time.monotonic()
        self.seq += 1

    def snapshot(self, pool_id: str):
        group = pool_id.rpartition(":")[2]
        result: dict = {
            "pool_id": pool_id,
            "seq": self.seq,
            "supported_usage_fields": fields(group in ("gemini", "other")),
            "resets_at": {},
            "expires_at": {},
            "monthly_percent": None,
        }
        now = int(time.time() * 1000)
        ttl = int((self.updated + 180 - time.monotonic()) * 1000)
        for name in ("five_hour", "week"):
            value, reset = self.values.get((group, name), (None, None))
            if ttl <= 0 or (reset and reset <= now):
                value = None
            result[name + "_percent"] = value
            if value is not None:
                result["expires_at"][name] = now + ttl
                if reset:
                    result["resets_at"][name] = reset
        return result


@dataclass
class Connection:
    profile: Profile
    models: dict[str, dict] = field(default_factory=dict)
    quota: Quota = field(default_factory=Quota)
    error: str | None = None
    last_error: str | None = None
    verified: bool = False

    @property
    def id(self):
        return self.profile.id

    def catalog(self, items: list[dict]):
        result = {}
        for item in items:
            native = item["native_id"]
            if not re.fullmatch(r"[\w.:\-+/]{1,200}", native, flags=re.ASCII):
                continue
            # Keep the model ID stable even if the display name or pricing changes.
            key = (
                "agy:"
                + self.id
                + ":"
                + hashlib.sha256(native.encode()).hexdigest()[:32]
            )
            google = self.profile.source == "google"
            group = quota_group(native) if google else "key"
            result[key] = {
                **item,
                "id": key,
                "connection_id": self.id,
                "source": self.profile.source,
                "billing": "account" if google else "paid",
                "pool_id": pool(self.id, group),
                "supported_usage_fields": fields(group in ("gemini", "other")),
            }
        self.models = result
