"""Explicit local admin discovery. Never execute host programs or evaluate templates."""

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from db import Fault, require
from opencode.models import PROVIDERS, endpoint
from personal_credentials import Model, Profile
from personal_credentials.safe import decode, read

CODEX_FILE_KEY = "auth_file_key"


@dataclass(frozen=True, repr=False)
class Source:
    profile: Profile
    # Signed on preview, never exposed. For OpenCode this is an opaque
    # native selection so listing SQLite accounts never reads their secrets.
    binding: Any
    slot: str  # Stable source key, independent of the translated profile alias.
    resolve: Callable | None = None

    def selected(self):
        if self.resolve:
            return self.resolve(self.profile, self.binding)
        return self.profile, self.binding


def valid_key(value, limit=8192):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and re.fullmatch(r"[!-~]+", value)
        and "{" not in value
        and "$" not in value
    )


def codex_file(path, limit):
    if os.name == "nt":
        from .windows_codex import read_profile

        return read_profile(path, limit)
    # An empty TOML document means default settings. A login must never be empty.
    return read(
        path, private=False, limit=limit, allow_empty=path.name == "config.toml"
    )


def codex(*, native=False):
    from codex_programs.paths import host_auth_file
    from isolation.codex import authorization

    path = host_auth_file()
    data = {}
    if path.is_file():
        raw = (
            codex_file(path, 256 * 1024)
            if native
            else read(path, private=False, limit=256 * 1024)
        )
        data = decode(raw)
    key = data.get("OPENAI_API_KEY")
    subscription = {**data, "OPENAI_API_KEY": None}
    if (not key or native) and data.get("tokens"):
        try:
            identity = authorization.identity(subscription)
        except Fault:
            if not native:
                raise
            identity = None
    else:
        identity = None
    if identity:
        # The original CLI remains the sole owner of the refresh token.
        auth = authorization.snapshot(subscription)
        auth.pop("last_refresh", None)
        auth["local_access"] = True
        yield Source(
            Profile(
                alias="Codex订阅",
                kind="codex",
                provider="openai",
                purpose="oauth",
                identity=identity,
            ),
            auth,
            "codex_subscription",
        )
    env = None if os.getenv("OPENAI_BASE_URL") else os.getenv("OPENAI_API_KEY")
    for slot, label, value in (
        (CODEX_FILE_KEY, "Codex", key),
        ("OPENAI_API_KEY", "OpenAI · 环境变量", env if key != env else None),
    ):
        if valid_key(value):
            yield Source(
                Profile(
                    alias=label, kind="codex", provider="openai", purpose="api_key"
                ),
                {"OPENAI_API_KEY": value},
                slot,
            )


def antigravity():
    key = os.getenv("GEMINI_API_KEY")
    if valid_key(key, 512) and not os.getenv("GOOGLE_GEMINI_BASE_URL"):
        yield Source(
            Profile(
                alias="Gemini · 环境变量",
                kind="gemini_key",
                provider="google",
                purpose="api_key",
            ),
            key,
            "gemini",
        )


def dsh(*, native=False):
    from dsh_cli.imports import collect

    items = collect(native=True) if native else collect()
    for item in items:
        route, secret = item.route, item.credential
        if item.reason or not secret and not (native and route.kind == "custom"):
            if native:
                yield None
            continue
        if route.kind == "account":
            alias = "DeepSeek 订阅"
        elif secret and not valid_key(secret, 4096):
            continue
        elif route.kind == "custom":
            alias = (item.profile + " · " + item.name)[:128]
        else:
            alias = "DeepSeek API"
        yield Source(
            Profile(
                alias=alias,
                kind=route.kind,
                provider=route.provider,
                purpose="oauth"
                if route.kind == "account"
                else "api_key"
                if secret
                else "anonymous",
                protocol=route.protocol,
                base_url=endpoint(route.base_url, native=native)
                if route.base_url
                else None,
                models=[Model.model_validate(m.model_dump()) for m in route.models],
            ),
            secret,
            item.source,
        )

    key = os.getenv("DEEPSEEK_API_KEY")
    if (
        valid_key(key, 4096)
        and not os.getenv("DEEPSEEK_BASE_URL")
        and not any(key == item.credential for item in items)
    ):
        yield Source(
            Profile(
                alias="DeepSeek · 环境变量",
                kind="api_key",
                provider="deepseek-official",
                purpose="api_key",
            ),
            key,
            "DEEPSEEK_API_KEY",
        )


def _opencode_secret(profile, selection):
    from isolation.opencode import device
    from opencode.local_providers import resolve

    value = resolve(selection).value
    if profile.purpose == "api_key":
        key = value.get("key")
        require(valid_key(key), "OPENCODE_AUTH", 422)
        return profile, {"type": "api", "key": key}
    identity, access = device.local_access(value)
    return profile.model_copy(update={"identity": identity}), access


def opencode():
    from opencode.local_providers import discover

    for source in discover():
        info = source.info
        if info.method not in ("key", "oauth") or info.status != "available":
            continue
        if info.kind == "provider" and info.provider not in PROVIDERS:
            continue
        if info.kind == "console" and info.provider != "opencode":
            continue
        if info.method == "oauth" and info.kind != "console":
            continue
        secret = source.value.get("key")
        if secret is not None and (
            not valid_key(secret) or secret in info.name or secret in (source.url or "")
        ):
            continue
        name = info.name + (f" · {info.account}" if info.account else "")
        yield Source(
            Profile(
                alias=name,
                kind=info.kind,
                provider="ct-custom" if source.url else info.provider,
                purpose="oauth" if info.method == "oauth" else "api_key",
                protocol="openai_chat" if source.url else None,
                base_url=source.url or None,
                models=[Model(id=m) for m in source.models],
                imported_efforts=source.efforts,
            ),
            info.id,
            source.slot,
            _opencode_secret,
        )
