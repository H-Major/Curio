"""Import explicit files in a frozen snapshot. Never discover native user profiles."""

import base64
import re
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

from antigravity_cli.profiles import Settings as Google
from codex_programs.models import Preferences
from dsh_cli.profiles import Settings as DeepSeek
from harness_versions.models import History

from .models import HARNESSES, Connection, Manifest, Model, Profile
from .safe import (
    check,
    check_path,
    decode,
    directory,
    encode,
    protected,
    read,
    regular,
    write,
)
from .setup import StoredVault, _remember, verify_connections


def _json(path: Path, default=None) -> Any:
    check_path(path)
    return decode(read(path, private=False)) if path.exists() else default


@contextmanager
def _snapshot(path: Path):
    # The migration coordinator must first merge any committed WAL into the copy.
    # immutable=1 prevents even transient writes to the source directory.
    regular(path, private=False)
    for suffix in ("-wal", "-journal"):
        other = path.with_name(path.name + suffix)
        check_path(other)
        if other.exists():
            check(not regular(other, private=False).st_size)
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * 1024**2)
        yield db


def _scopes(root: Path, filename="connections.json"):
    check_path(root)
    if root.exists():
        for folder in sorted(directory(root, private=False).iterdir()):
            check_path(folder)
            if not folder.is_dir():
                continue
            data = _json(folder / filename)
            if data is not None:
                check(re.fullmatch("[a-zA-Z0-9_.-]{1,128}", folder.name))
                yield folder, data


def _digest(value):
    return sha256(value.encode()).hexdigest() if value else None


def _profile(cid, profile: Profile, secret):
    # Preserve unresolved private files for lossless recovery, but never infer
    # account ownership (or select a default organization) from a refresh token.
    if profile.purpose == "oauth" and not profile.identity:
        profile = profile.model_copy(update={"enabled": False, "remote_allowed": False})
    # Only validated profile fields cross into the plaintext manifest.
    return Connection(
        **profile.model_dump(),
        connection_id=cid,
        credential_ref=uuid4().hex if secret is not None else None,
    ), secret


def _codex(source, owner_id, programs):
    choices = {}
    for folder, data in _scopes(source / "codex-programs", "preferences.json"):
        choices[folder.name] = Preferences.model_validate(data).model_dump(mode="json")
    with _snapshot(source / "learning.sqlite3") as db:
        records = {
            name: decode(data)
            for name, data in db.execute(
                "SELECT key,value_json FROM settings WHERE key IN ('codex_auth','global')"
            )
        }
    mode = records.get("codex_auth", {}).get("mode", "app")
    check(mode in ("app", "reuse"))
    settings = records.get("global", {})
    programs["codex"] = {
        "scopes": choices,
        "suggestions": {
            k: settings[k]
            for k in ("codex_path", "acp_adapter_path")
            if settings.get(k)
        },
    }
    cid = str(uuid5(UUID(owner_id), "codex-legacy-login"))
    if mode == "reuse":
        yield _profile(
            cid,
            Profile(
                alias="Codex",
                kind="codex",
                provider="openai",
                purpose="host",
                enabled=False,
                remote_allowed=False,
            ),
            None,
        )
        return
    data = _json(source / "codex-login" / "auth.json")
    if data:
        tokens = data.get("tokens") or {}
        key = data.get("OPENAI_API_KEY")
        check(
            isinstance(key, str)
            and key.strip()
            or any(tokens.get(k) for k in ("access_token", "refresh_token", "id_token"))
        )
        yield _profile(
            cid,
            Profile(
                alias="Codex",
                kind="codex",
                provider="openai",
                purpose="api_key" if key else "oauth",
                identity=_digest(tokens.get("account_id")),
            ),
            data,
        )


def _scoped(source, h, programs):
    programs[h] = {}
    for folder, data in _scopes(source / (h + "-home")):
        settings = (
            Google.model_validate(data)
            if h == "antigravity"
            else DeepSeek.model_validate(data)
        )
        programs[h][folder.name] = settings.model_dump(
            mode="json", include={"selection", "history", "download_source"}
        )
        if isinstance(settings, Google):
            for p in settings.connections:
                secret = p.key
                host = p.method == "host"
                if p.method == "private":
                    auth = (
                        folder
                        / "logins"
                        / str(p.login_id)
                        / ".gemini"
                        / "antigravity-cli"
                    )
                    files = {}
                    for filename in (
                        "antigravity-oauth-token-unified",
                        "antigravity-oauth-token-unified-session",
                    ):
                        candidate = auth / filename
                        check_path(candidate)
                        if candidate.exists():
                            files[filename] = base64.b64encode(
                                read(candidate, private=False)
                            ).decode()
                    check(files)
                    secret = files
                yield _profile(
                    p.id,
                    Profile(
                        alias=p.alias,
                        kind=p.source,
                        provider="google",
                        identity=p.identity,
                        purpose="host" if host else "api_key" if p.key else "oauth",
                        enabled=p.enabled and not host,
                        remote_allowed=not host,
                    ),
                    secret,
                )
        else:
            for d in settings.connections:
                host = d.origin == "host"
                secret = None
                if not host:
                    if d.secret:
                        secret = _json(folder / "secrets" / (d.secret + ".json"))
                        check(secret is not None)
                    check(settings.stamp(secret) == d.stamp)
                    check(secret or d.kind == "custom")
                yield _profile(
                    d.id,
                    Profile(
                        alias=d.alias,
                        kind=d.kind,
                        provider=d.provider,
                        # v1 stored Settings.stamp(uid) under a per-profile
                        # key. The opaque grant carries no uid, and this
                        # HMAC cannot authorize a new execution identity.
                        identity=None
                        if d.kind == "account" and not host
                        else d.identity,
                        purpose="host"
                        if host
                        else "oauth"
                        if d.kind == "account"
                        else "api_key"
                        if secret
                        else "anonymous",
                        enabled=d.enabled and not host and not d.base_url,
                        remote_allowed=not host,
                        base_url=d.base_url,
                        protocol=d.protocol,
                        models=[Model.model_validate(m.model_dump()) for m in d.models],
                    ),
                    secret,
                )


def _native(data: Path, provider: str):
    path = data / "opencode.db"
    check_path(path)
    if path.exists():
        with _snapshot(path) as db:
            if db.execute(
                "SELECT 1 FROM sqlite_schema WHERE name='credential' AND type='table'"
            ).fetchone():
                rows = db.execute(
                    "SELECT value FROM credential WHERE integration_id=? AND active=1 LIMIT 2",
                    (provider,),
                ).fetchall()
                check(len(rows) <= 1)
                # Never resurrect a removed native credential from auth.json.
                return decode(rows[0][0]) if rows else None
    return _json(data / "auth.json", {}).get(provider)


def _console_identity(profile, secret):
    if not secret or profile["kind"] != "console" or profile["provider"] != "opencode":
        return None
    metadata = secret.get("metadata", {})
    if (
        not isinstance(metadata, dict)
        or metadata.get("server")
        not in (None, "https://opencode.ai/console", "https://console.opencode.ai")
        or secret.get("enterpriseUrl")
        or metadata.get("enterpriseUrl")
        or secret.get("methodID", "device") != "device"
        or type(secret.get("expires")) is not int
        or not all(
            isinstance(secret.get(k), str) and re.fullmatch(r"[!-~]{1,8192}", secret[k])
            for k in ("access", "refresh")
        )
    ):
        return None
    values = []
    for key, nested in (("accountId", "accountID"), ("orgID", "orgID")):
        value = secret.get(key, metadata.get(nested))
        if (
            not isinstance(value, str)
            or not re.fullmatch(r"[a-zA-Z0-9._-]{1,256}", value)
            or metadata.get(nested, value) != value
        ):
            return None
        values.append(value)
    return sha256(encode(values)).hexdigest()


def _opencode(source, programs):
    root = source / "opencode-home"
    config = _json(root / "connections.json", {})
    programs["opencode"] = {
        "path": config.get("path", ""),
        "desktop_identity": config.get("desktop_identity", ""),
        "download_source": config.get("download_source", "auto"),
        "programs": {
            k: History.model_validate(v).model_dump(mode="json")
            for k, v in config.get("programs", {}).items()
        },
    }
    enabled = config.get("enabled", False)
    result = []
    for p in config.get("connections", []):
        cid = p["id"]
        check(str(UUID(cid)) == cid)
        method = p["method"]
        check(method in ("key", "oauth", "anonymous"))
        purpose = (
            "api_key"
            if method == "key"
            else "oauth"
            if method == "oauth"
            else "anonymous"
        )
        secret = None
        if method != "anonymous":
            secret = _native(root / "profiles" / cid / "data", p["provider"])
            if secret:
                check(
                    secret["type"]
                    in (("key", "api") if method == "key" else ("oauth",))
                )
        url = p.get("base_url")
        models = p.get("model_ids") or ([p["model_id"]] if p.get("model_id") else [])
        result.append(
            _profile(
                cid,
                Profile(
                    alias=p["alias"],
                    kind=p["kind"],
                    provider=p["provider"],
                    purpose=purpose,
                    enabled=p.get("enabled", True)
                    and not url
                    and (method == "anonymous" or bool(secret)),
                    remote_allowed=p.get("lan_enabled", False),
                    base_url=url,
                    protocol="openai_chat" if url else None,
                    models=[Model(id=m) for m in models],
                    imported_efforts=p.get("imported_efforts", {}),
                    effort_overrides=p.get("effort_overrides", {}),
                    identity=_console_identity(p, secret)
                    if method == "oauth"
                    else None,
                ),
                secret,
            )
        )
    return enabled, result


@protected
def migrate(source: Path, home: Path, owner_id: str, instance: Path) -> dict:
    vault = StoredVault._stage(instance, owner_id, home)
    source = directory(source.absolute(), private=False)
    check(
        not vault.home.is_relative_to(source) and not source.is_relative_to(vault.home)
    )
    programs = {}
    oc_enabled, oc = _opencode(source, programs)
    groups = {
        "codex": list(_codex(source, owner_id, programs)),
        "antigravity": list(_scoped(source, "antigravity", programs)),
        "dsh": list(_scoped(source, "dsh", programs)),
        "opencode": oc,
    }
    # Unknown-to-legacy plugins get no credentials. Retained historical IDs
    # remain covered by offline verification even if no adapter is registered.
    installed = sorted(set(HARNESSES) | {h for h, items in groups.items() if items})
    for h in installed:
        values = groups.get(h, [])
        manifest = Manifest(
            owner_id=owner_id,
            harness_id=h,
            enabled=oc_enabled
            if h == "opencode"
            else any(p.enabled for p, _ in values),
            connections=[p for p, _ in values],
        )
        path = vault._manifest(h, create=True)
        if path.exists():
            existing = vault.list(h)
            check(
                existing.model_dump(exclude={"connections"})
                == manifest.model_dump(exclude={"connections"})
            )
            for old, (new, secret) in zip(existing.connections, values, strict=True):
                check(
                    old.model_dump(exclude={"credential_ref"})
                    == new.model_dump(exclude={"credential_ref"})
                )
                check(
                    (vault._read(h, old)[1] if old.credential_ref else None) == secret
                )
        else:
            for item, secret in values:
                if secret is not None:
                    vault._seal(h, item, secret)
            write(path, manifest.model_dump(), new=True)
    # The offline suggestions contain no credentials and confer no program authority.
    target = (
        directory(vault.instance / "credential-system", create=True)
        / "legacy-programs.json"
    )
    review = {"format_version": 1, "review_required": True, "programs": programs}
    if target.exists():
        check(decode(read(target)) == review)
    else:
        write(target, review, new=True)
    _remember(vault, installed)
    return verify_connections(home, owner_id, instance)
