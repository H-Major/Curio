"""Read bounded, user-level settings only. Never source shell or project files."""

import base64
import hashlib
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from codex_programs.paths import host_auth_file
from db import Fault, require
from opencode.local_providers import native_env
from opencode.models import PROVIDERS, endpoint
from personal_credentials import Model, Profile
from personal_credentials.models import NativeConnection
from personal_credentials.safe import directory, encode, read, regular
from personal_credentials.vault import check_metadata
from private_files import is_link

from . import local_sources as local


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


@dataclass(repr=False)
class Candidate:
    profile: Profile
    secret: object
    slot: str
    default: str | None = None
    helper: tuple[str, ...] = ()
    host_login: bool = False

    def connection(self, owner, h, identity=None):
        p = self.profile
        identity = identity or p.identity
        origin = digest(
            [
                owner,
                h,
                self.slot,
                p.provider,
                p.kind,
                p.purpose,
                p.base_url,
                p.protocol,
                self.helper,
            ]
        )
        cid = digest([origin, identity])[:32]
        if h != "dsh":
            cid = str(UUID(cid))
        item = NativeConnection(
            **{
                **p.model_dump(),
                "identity": identity,
                "connection_id": cid,
                "enabled": p.purpose != "oauth" or bool(identity),
                "endpoint_id": origin[:32] if p.base_url else None,
                "origin": origin,
                "source_revision": digest(p.model_dump(exclude={"alias"})),
                "default_model": self.default,
                "host_login": self.host_login,
            }
        )
        check_metadata(item, self.secret)
        return item


def codex():
    path = host_auth_file().with_name("config.toml")
    cfg = (
        tomllib.loads(local.codex_file(path, 1024**2).decode("utf-8-sig"))
        if path.exists()
        else {}
    )
    profile = cfg.get("profiles", {}).get(cfg.get("profile"))
    if isinstance(profile, dict):
        cfg.update({k: profile[k] for k in ("model", "model_provider") if k in profile})
    active = cfg.get("model_provider", "openai")
    base = os.getenv("OPENAI_BASE_URL")
    file_key = None
    try:
        for source in local.codex(native=True):
            p, key = source.selected()
            if p.purpose == "api_key":
                if source.slot == local.CODEX_FILE_KEY:
                    file_key = key["OPENAI_API_KEY"]
                    if active != "openai":
                        continue
                if base:
                    continue
            yield Candidate(
                p, key, source.slot, cfg.get("model") if active == "openai" else None
            )
    except Exception:  # noqa: BLE001 - independent providers can still be used
        yield None
    providers = dict(cfg.get("model_providers", {}))
    if base:
        providers["environment"] = {"base_url": base, "env_key": "OPENAI_API_KEY"}
    for name, config in providers.items():
        if not isinstance(config, dict) or not re.fullmatch(r"[\w.-]{1,64}", name):
            continue
        try:
            if config.get("wire_api", "responses") != "responses" or any(
                config.get(k)
                for k in ("http_headers", "env_http_headers", "query_params")
            ):
                yield None
                continue
            address = endpoint(config["base_url"], native=True)
            env = config.get("env_key")
            key = native_env(env) if env else config.get("experimental_bearer_token")
            if (
                not env
                and not key
                and config.get("requires_openai_auth") is True
                and name == active
            ):
                key = file_key
            helper = config.get("auth", {})
            command = ()
            if not key and helper.get("command"):
                args = helper.get("args", [])
                if not isinstance(args, list) or not all(
                    isinstance(x, str) for x in args
                ):
                    raise ValueError
                command = (helper["command"], *args)
            if not command and not local.valid_key(key):
                yield None
                continue
            model = (
                cfg.get("model") if name == active or name == "environment" else None
            )
            yield Candidate(
                Profile(
                    alias=name,
                    kind="codex",
                    provider="openai",
                    purpose="api_key",
                    base_url=address,
                    protocol="responses",
                ),
                {"OPENAI_API_KEY": key},
                name,
                model,
                command,
            )
        except (Fault, KeyError, TypeError, AttributeError, ValueError):
            yield None


def opencode():
    from isolation.opencode.device import local_access
    from opencode.local_providers import discover

    defaults = []
    for src in discover(native=True, defaults=defaults):
        info = src.info
        try:
            if (
                info.status != "available"
                or info.kind == "provider"
                and info.provider not in PROVIDERS
                or info.kind == "console"
                and info.provider != "opencode"
            ):
                yield None
                continue
            identity = None
            if info.method == "anonymous" and src.url:
                purpose, secret = "anonymous", None
            elif info.method == "key":
                key = src.value["key"]
                if not local.valid_key(key):
                    raise ValueError
                purpose, secret = "api_key", {"type": "api", "key": key}
            elif info.method == "oauth" and info.kind == "console":
                identity, secret = local_access(src.value)
                purpose = "oauth"
            else:
                yield None
                continue
            prefix = info.provider + "/"
            default = defaults[-1] if defaults else ""
            name = info.name + (f" · {info.account}" if info.account else "")
            yield Candidate(
                Profile(
                    alias=name,
                    kind=info.kind,
                    provider="ct-custom" if src.url else info.provider,
                    identity=identity,
                    purpose=purpose,
                    base_url=src.url or None,
                    protocol="openai_chat" if src.url else None,
                    models=[Model(id=m) for m in src.models],
                    imported_efforts=src.efforts,
                ),
                secret,
                info.provider + ":" + src.slot,
                default[len(prefix) :]
                if default.startswith(prefix) and (not info.account or info.active)
                else None,
            )
        except Exception:  # noqa: BLE001 - skip a broken account without exposing its fields
            yield None


def google_subscription():
    from antigravity_cli.runtime import (
        CLI_DIR,
        GOOGLE_FILES,
        UNIFIED_SESSION,
        auth_files,
    )

    home = Path.home()
    files = auth_files(home)
    if not files:
        # Older keyring sessions have no unified marker. Neither hint is
        # proof: only the selected program may verify the current identity.
        marker = home / UNIFIED_SESSION
        folder = home / CLI_DIR
        if sys.platform in ("win32", "linux", "darwin") and (
            marker.exists() or folder.is_dir()
        ):
            require(not is_link(marker.parent) and not is_link(folder), "LOGIN_REQUIRED", 403)
            # Markerless Windows keyring probes run in a disposable profile.
            # No host directory or credential file is mounted in that case.
            if marker.exists() or sys.platform != "win32":
                directory(marker.parent, private=False)
                if marker.exists():
                    require(regular(marker).st_size == 0, "LOGIN_REQUIRED", 403)
                if folder.exists():
                    directory(folder, private=False)
            yield Candidate(
                Profile(
                    alias="Google 订阅",
                    provider="google",
                    kind="google",
                    purpose="oauth",
                ),
                None,
                "windows-agy" if sys.platform == "win32" else "host-agy",
                host_login=True,
            )
        return
    directory(home / CLI_DIR.parent, private=False)
    directory(home / CLI_DIR, private=False)
    # Some file-backed CLI installations keep the empty session marker in
    # the shared .gemini directory. It cannot authorize anything on its own.
    unified = home / UNIFIED_SESSION
    if len(files) == 1 and files[0].name == GOOGLE_FILES[0]:
        files.append(unified)
    require(len(files) == len(GOOGLE_FILES), "LOGIN_REQUIRED", 403)

    def version(path):
        info = regular(path)
        return (
            info.st_dev,
            info.st_ino,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    before = [version(path) for path in files]
    # Only the original independent marker can carry a non-empty value.
    require(files[1] != unified or before[1][2] == 0, "LOGIN_REQUIRED", 403)
    secret = {}
    for field, path in zip(GOOGLE_FILES, files, strict=True):
        value = (
            b""
            if field == GOOGLE_FILES[1] and not regular(path).st_size
            else read(path, limit=512 * 1024)
        )
        secret[field] = base64.b64encode(value).decode("ascii")
    require(before == [version(path) for path in files], "LOCAL_CONNECTION_CHANGED")
    yield Candidate(
        Profile(alias="Google 订阅", provider="google", kind="google", purpose="oauth"),
        secret,
        "google",
    )


def sources(h):
    from harness_plugins.registry import BUILTINS

    if (spec := BUILTINS.get(h)) and spec.native_sources:
        yield from spec.native_sources()
    elif h == "codex":
        yield from codex()
    elif h == "opencode":
        yield from opencode()
    elif h == "dsh":
        for source in local.dsh(native=True):
            if not source:
                yield None
                continue
            p, key = source.selected()
            yield Candidate(p, key, source.slot)
    elif h == "antigravity":
        for source in local.antigravity():
            yield Candidate(source.profile, source.binding, source.slot)
        yield from google_subscription()


def scan(owner, h):
    found = {}
    failed = 0
    try:
        for source in sources(h):
            if len(found) >= 512:
                break
            try:
                if source is None:
                    failed += 1
                    continue
                item = source.connection(owner, h)
                found[item.origin] = source
            except Exception:  # noqa: BLE001 - never expose input or credentials
                failed += 1
    except Exception:  # noqa: BLE001 - host input may be partially written
        failed += 1
    return found, failed


def helper_id(command):
    from isolation.process import trusted_file

    path = Path(command[0])
    require(
        path.is_absolute()
        and trusted_file(str(path))
        and len(command) <= 32
        and all(len(x) <= 512 for x in command),
        "PERMISSION_DENIED",
        403,
    )
    with path.open("rb") as file:
        return digest([command, hashlib.file_digest(file, "sha256").hexdigest()])
