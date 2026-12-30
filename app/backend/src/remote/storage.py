"""Host-only configuration and per-instance encrypted node identity."""

from __future__ import annotations

import ctypes
import hashlib
import ipaddress
import os
import re
import secrets
import socket
import sys
from contextlib import suppress
from importlib import import_module
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from platformdirs import user_config_path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from db import uid
from personal_credentials.keys import b64, external, unb64
from personal_credentials.safe import (
    check,
    check_path,
    decode,
    directory,
    encode,
    read,
    write,
)


def origin(value: str) -> str:
    if not value:
        return ""
    if re.search(r"[\s\\@?#\x00-\x1f\x7f%]", value):
        raise ValueError("INVALID_ORIGIN")
    url = urlsplit(value)
    hostname = url.hostname
    if (
        not hostname
        or url.scheme != "https"
        or url.path not in {"", "/"}
        or url.netloc.endswith(":")
    ):
        raise ValueError("INVALID_ORIGIN")
    try:
        addr = ipaddress.ip_address(hostname)
    except ValueError:
        host = hostname.encode("idna").decode("ascii").lower()
        if len(host) > 253 or not all(
            re.fullmatch(r"(?!-)[a-z0-9-]{1,63}(?<!-)", part)
            for part in host.split(".")
        ):
            raise ValueError("INVALID_ORIGIN") from None
    else:
        host = f"[{addr}]" if addr.version == 6 else str(addr)
    if url.port == 0:
        raise ValueError("INVALID_ORIGIN")
    return f"https://{host}" + (f":{url.port}" if url.port not in (None, 443) else "")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Policy(Strict):
    lan: bool = True
    p2p: bool = True
    relay: bool = True
    auto_upgrade: bool = True


class Config(Strict):
    version: Literal[1] = 1
    revision: int = Field(default=1, ge=1)
    origin: str = ""
    pin: str | None = None
    owner_id: str = ""
    machine_id: str = Field(default_factory=uid)
    name: str = Field(default_factory=lambda: socket.gethostname()[:64] or "Curio")
    policy: Policy = Field(default_factory=Policy)
    enabled: bool = False
    allow_inbound: bool = False
    secret_ref: str | None = None

    @field_validator("name")
    @classmethod
    def name_valid(cls, value):
        value = value.strip()
        if not 1 <= len(value) <= 64 or not value.isprintable():
            raise ValueError
        return value

    @field_validator("origin")
    @classmethod
    def origin_valid(cls, value):
        return origin(value)

    @field_validator("pin")
    @classmethod
    def pin_valid(cls, value):
        if not value:
            return None
        value = value.lower().removeprefix("sha256:").replace(":", "")
        if not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError
        return value

    def checked(self):
        if self.pin:
            ipaddress.ip_address(urlsplit(self.origin).hostname or "")
        if (
            self.enabled
            and not self.origin
            or self.allow_inbound
            and not (self.enabled and self.secret_ref)
        ):
            raise ValueError
        return self


def _keychain(ref: str, action: str, key: bytes = b"") -> bytes:
    # The key never appears in an argument list or environment.
    from ctypes import byref, c_uint32, c_void_p

    framework = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    service = b"Curio Remote"
    account = ref.encode("ascii")
    args = (None, len(service), service, len(account), account)
    if action == "save":
        check(framework.SecKeychainAddGenericPassword(*args, len(key), key, None) == 0)
        return key
    item, data, length = c_void_p(), c_void_p(), c_uint32()
    check(
        framework.SecKeychainFindGenericPassword(
            *args, byref(length), byref(data), byref(item)
        )
        == 0
    )
    try:
        if action == "erase":
            check(framework.SecKeychainItemDelete(item) == 0)
            return b""
        return ctypes.string_at(data, length.value)
    finally:
        framework.SecKeychainItemFreeContent(None, data)
        ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        ).CFRelease(item)


class Storage:
    def __init__(self, instance: Path):
        self.instance = instance.absolute()
        self.config = self.instance / "remote.json"
        self.slot = hashlib.sha256(os.fsencode(self.instance)).hexdigest()[:32]

    def path(self, ref: str, *, keys=False):
        check(re.fullmatch(r"[0-9a-f]{32}", ref))
        root = user_config_path("Curio", appauthor=False)
        folder = external(
            root / ("remote-keys" if keys else "remote") / self.slot, self.instance
        )
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        return directory(folder) / ref

    def key(self, ref: str, action: str, key: bytes = b""):
        if sys.platform == "darwin":
            return _keychain(ref, action, key)
        path = self.path(ref, keys=True)
        if action == "erase":
            path.unlink(missing_ok=True)
            return b""
        if action == "save":
            blob = key
            if sys.platform == "win32":
                blob = import_module("win32crypt").CryptProtectData(
                    key, None, None, None, None, 1
                )
            write(path, {"value": b64(blob)}, new=True)
            return key
        data = unb64(decode(read(path))["value"])
        if sys.platform == "win32":
            return import_module("win32crypt").CryptUnprotectData(
                data, None, None, None, 1
            )[1]
        return data

    def erase(self, ref: str | None):
        if ref:
            with suppress(Exception):
                self.key(ref, "erase")
            with suppress(Exception):
                self.path(ref).unlink(missing_ok=True)

    def aad(self, config: Config):
        return encode([self.slot, config.owner_id, config.origin, config.secret_ref])

    def load(self):
        check_path(self.config)
        if not self.config.exists():
            return Config(), {}
        cfg = Config.model_validate(decode(read(self.config))).checked()
        if not cfg.secret_ref:
            return cfg, {}
        blob = decode(read(self.path(cfg.secret_ref)))
        key = self.key(cfg.secret_ref, "read")
        secret = AESGCM(key).decrypt(
            unb64(blob["nonce"]), unb64(blob["value"]), self.aad(cfg)
        )
        return cfg, decode(secret)

    def commit(self, previous: Config, updated: Config, private: dict | None = None):
        updated = updated.model_copy(update={"revision": previous.revision + 1})
        old = previous.secret_ref
        if private is not None:
            updated.secret_ref = secrets.token_hex(16) if private else None
        updated.checked()
        if private and updated.secret_ref:
            ref = updated.secret_ref
            nonce = secrets.token_bytes(12)
            key = self.key(ref, "save", AESGCM.generate_key(bit_length=256))
            data = AESGCM(key).encrypt(nonce, encode(private), self.aad(updated))
            write(self.path(ref), {"nonce": b64(nonce), "value": b64(data)}, new=True)
        write(self.config, updated.model_dump())
        if old and old != updated.secret_ref:
            self.erase(old)
        return updated
