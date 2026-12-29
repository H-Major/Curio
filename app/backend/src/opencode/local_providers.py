"""Read user-level OpenCode providers for import or authorized native reuse.

No host OpenCode process, shell, plugin or project config.
Only the selected account is passed to an isolated native connection.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from contracts import Contract
from db import Fault, require

from .efforts import imported_options
from .models import PROVIDERS, endpoint, valid_id

_PROVIDER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
_SECRET = secrets.token_bytes(32)
_MAX_JSON = 2 * 1024 * 1024
_OAUTH = {
    "opencode": ("device",),
    "openai": ("chatgpt-browser", "chatgpt-headless"),
    "github-copilot": ("device",),
}
_COMPATIBLE = {"@ai-sdk/openai-compatible", "@opencode/ai/providers/openai-compatible"}
# Match strings before comments so URLs and escapes remain intact.
_JSONC = re.compile(r'("(?:[^"\\]|\\.)*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
_COMMA = re.compile(r'("(?:[^"\\]|\\.)*")|,(?=\s*[}\]])')


class LocalProvider(Contract):
    id: str
    provider: str
    name: str
    kind: Literal["provider", "console", "custom"]
    method: Literal["key", "oauth", "anonymous", "unsupported"]
    destination: str | None = None
    models: int = 0
    account: int = 0
    active: bool = False
    status: Literal["available", "configured", "unsupported"] = "available"


@dataclass(repr=False)
class Source:
    info: LocalProvider
    url: str = ""
    models: list[str] = field(default_factory=list)
    efforts: dict[str, dict] = field(default_factory=dict)
    value: dict = field(default_factory=dict)
    slot: str = "config"

    def matches(self, saved: dict) -> bool:
        if self.info.kind == "custom":
            return self.url == saved.get("base_url")
        if self.info.kind == "console":
            return saved["kind"] == "console"
        return saved["kind"] == "provider" and self.info.provider == saved["provider"]


def _read(path: Path, *, comments=False) -> dict:
    if not path.exists():
        return {}
    if not path.is_file() or path.is_symlink():
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(_MAX_JSON + 1)
    if len(raw) > _MAX_JSON:
        raise ValueError
    text = raw.decode("utf-8-sig")
    if comments:
        text = _JSONC.sub(lambda m: m[1] or " ", text)
        text = _COMMA.sub(lambda m: m[1] or "", text)
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise TypeError
    return obj


def _config_paths(env):
    root = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    directory = Path(env.get("OPENCODE_CONFIG_DIR") or root)
    paths = [directory / x for x in ("config.json", "opencode.json", "opencode.jsonc")]
    if extra := env.get("OPENCODE_CONFIG"):
        paths.append(Path(extra))
    return dict.fromkeys(paths)


def has_permission_overrides(env):
    """Don't replace an explicit host policy with Curio's manual defaults."""
    if env.get("OPENCODE_CONFIG"):
        return True
    try:
        for path in _config_paths(env):
            if not path.is_absolute():
                return True
            config = _read(path, comments=True)
            if "permission" in config or "permissions" in config:
                return True
    except (OSError, TypeError, ValueError, RecursionError):
        return True
    return False


def default_agent(env):
    selected = None
    for path in _config_paths(env):
        if not path.is_absolute():
            continue
        try:
            config = _read(path, comments=True)
        except (OSError, TypeError, ValueError, RecursionError):
            continue
        if isinstance(config.get("default_agent"), str):
            selected = config["default_agent"]
    return selected


def _config(defaults=None) -> dict:
    providers = {}
    for path in _config_paths(os.environ):
        if not path.is_absolute():
            raise ValueError
        config = _read(path, comments=True)
        if defaults is not None and isinstance(config.get("model"), str):
            defaults.append(config["model"])
        for section in ("provider", "providers"):
            for pid, entry in config.get(section, {}).items():
                if _PROVIDER.fullmatch(pid):
                    # Ambiguous overrides must not send credentials to a different endpoint.
                    providers[pid] = entry if pid not in providers else None
    return providers


def _token(*parts) -> str:
    # Bind the opaque selection to this server, account revision and destination.
    return hmac.new(
        _SECRET, json.dumps(parts, sort_keys=True).encode(), hashlib.sha256
    ).hexdigest()


def _accounts(data: Path, config: dict, selected: str, *, native=False):
    db = data / (os.getenv("OPENCODE_DB") or "opencode.db")
    if db.exists():
        if not db.is_file() or db.is_symlink():
            raise ValueError
        with closing(
            sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as conn:
            conn.execute("pragma query_only=ON")
            conn.execute("pragma trusted_schema=OFF")
            conn.execute("begin")
            if conn.execute(
                "select 1 from sqlite_master where name='credential' and type='table'"
            ).fetchone():
                # The import preview reads no secrets. Native reuse resolves each account.
                rows = conn.execute("""
                    select id, integration_id, active, time_updated,
                           case when json_valid(value) then json_extract(value,'$.type') end
                    from credential where integration_id is not null
                    order by integration_id, active desc, id limit 512
                """)
                for rid, pid, active, changed, method in rows:
                    if not isinstance(pid, str) or not _PROVIDER.fullmatch(pid):
                        continue
                    token = _token("db", str(db), rid, pid, changed, config.get(pid))
                    value = {}
                    if native or token == selected:
                        raw = conn.execute(
                            "select value from credential where id=?", (rid,)
                        ).fetchone()[0]
                        try:
                            value = json.loads(raw)
                        except (TypeError, ValueError):
                            if not native:
                                raise
                            value = {}
                    yield token, pid, method, bool(active), value, str(rid)
                # V2 may have deleted an account that still exists in legacy auth.json.
                return
    for pid, value in _read(data / "auth.json").items():
        if _PROVIDER.fullmatch(pid) and isinstance(value, dict):
            yield (
                _token("auth", pid, value, config.get(pid)),
                pid,
                value.get("type"),
                True,
                value,
                "auth",
            )


def _uses_provider_connection(spec: dict) -> bool:
    # Never move a model with its own destination or auth to the provider URL.
    for settings in (spec, spec.get("settings", {}), spec.get("options", {})):
        if not isinstance(settings, dict) or any(
            settings.get(k)
            for k in ("provider", "package", "baseURL", "apiKey", "headers")
        ):
            return False
    return True


def _source(
    pid: str, token: str, config, method, active, value, *, native=False, slot="config"
) -> Source:
    console = pid in ("opencode", "opencode-go")
    name = {"opencode": "OpenCode", "opencode-go": "OpenCode Go"}.get(
        pid, PROVIDERS.get(pid, pid)
    )
    info = LocalProvider(
        id=token,
        provider=pid,
        name=name,
        active=active,
        kind="console" if console else "provider",
        method="unsupported",
    )
    src = Source(info, value=value, slot=slot)
    if not isinstance(config, dict):
        return src
    settings = config.get("settings", config.get("options", {}))
    if not isinstance(settings, dict) or config.get("disabled"):
        return src
    package = config.get("package", config.get("npm"))
    base = settings.get("baseURL", config.get("api"))
    models = config.get("models", {})
    if not isinstance(models, dict):
        return src
    eligible = {
        mid: spec
        for mid, spec in models.items()
        if valid_id(mid)
        and isinstance(spec, dict)
        and not spec.get("disabled")
        and spec.get("type", "chat") == "chat"
        and _uses_provider_connection(spec)
    }
    if base or package:
        if (
            console
            or package not in _COMPATIBLE
            or not isinstance(base, str)
            or len(base) > 512
        ):
            return src
        try:
            src.url = endpoint(base, native=native)
        except Fault:
            return src
        info.kind = "custom"
        info.destination = urlsplit(src.url).netloc
        src.models = list(eligible)
        info.models = len(src.models)
        if not src.models:
            return src
    if settings.get("headers") or config.get("headers"):
        return src
    provider = "ct-custom" if src.url else pid
    for mid, spec in eligible.items():
        if options := imported_options(spec, compatible=bool(src.url)):
            src.efforts[f"{provider}/{mid}"] = options
    if method in ("api", "key"):
        info.method = "key"
    elif method == "oauth" and pid in _OAUTH and not src.url:
        info.method = "oauth"
    elif method == "anonymous" and src.url:
        info.method = "anonymous"
    return src


def native_env(name: str):
    if not name.upper().startswith("CURIO_") and re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]{0,110}_(?:KEY|TOKEN)", name
    ):
        return os.getenv(name)
    return None


def _sources(selected: str, *, native=False, defaults=None):
    data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode"
    config = _config(defaults)
    sources = []
    stored = set()
    for token, pid, method, active, value, slot in _accounts(
        data, config, selected, native=native
    ):
        # Never route a stored account key to an address whose configuration
        # explicitly selects a different credential (including a template).
        entry = config.get(pid)
        if isinstance(entry, dict):
            settings = entry.get("settings", entry.get("options", {}))
            if isinstance(settings, dict) and settings.get("apiKey"):
                continue
        stored.add(pid)
        sources.append(
            _source(
                pid,
                token,
                config.get(pid, {}),
                method,
                active,
                value,
                native=native,
                slot=slot,
            )
        )
    for pid, entry in config.items():
        if pid in stored or not isinstance(entry, dict):
            continue
        options = entry.get("settings", entry.get("options", {}))
        if not isinstance(options, dict):
            continue
        key = options.get("apiKey")
        if (
            native
            and isinstance(key, str)
            and (match := re.fullmatch(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", key))
        ):
            key = native_env(match[1]) or key
        if not key and not (options.get("baseURL") or entry.get("api")):
            continue
        method = "anonymous"
        if key:
            method = (
                "key"
                if isinstance(key, str) and "{" not in key and "$" not in key
                else "unsupported"
            )
        sources.append(
            _source(
                pid,
                _token("config", pid, entry),
                entry,
                method,
                False,
                {"key": key},
                native=native,
            )
        )
    return sources


def discover(selected="", *, native=False, defaults=None) -> list[Source]:
    try:
        sources = _sources(selected, native=native, defaults=defaults)
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        sqlite3.Error,
        RecursionError,
    ):
        raise Fault("OPENCODE_LOCAL_READ", 422) from None
    numbers: dict[str, int] = {}
    for src in sources:
        info = src.info
        if info.method == "unsupported":
            info.status = "unsupported"
        numbers[info.provider] = numbers.get(info.provider, 0) + 1
        info.account = numbers[info.provider]
    for src in sources:
        if numbers[src.info.provider] == 1:
            src.info.account = 0
    return sources


def resolve(token: str) -> Source:
    src = next((s for s in discover(token) if s.info.id == token), None)
    require(src and src.info.status == "available", "OPENCODE_LOCAL_CHANGED", 409)
    assert src is not None
    return src


def oauth_value(src: Source) -> dict:
    """Import only native OAuth fields. Never let metadata redirect a token."""
    v = src.value
    methods = _OAUTH[src.info.provider]
    metadata = v.get("metadata") or {}
    method = v.get("methodID", methods[0])
    require(
        method in methods
        and isinstance(metadata, dict)
        and metadata.get("server")
        in (None, "https://opencode.ai/console", "https://console.opencode.ai")
        and not (v.get("enterpriseUrl") or metadata.get("enterpriseUrl"))
        and all(isinstance(v.get(x), str) and v[x] for x in ("access", "refresh"))
        and type(v.get("expires")) is int
        and v["expires"] >= 0,
        "OPENCODE_AUTH",
        422,
    )
    safe = {
        k: metadata[k]
        for k in ("accountID", "orgID", "orgName")
        if isinstance(metadata.get(k), str)
    }
    if isinstance(v.get("accountId"), str):
        safe["accountID"] = v["accountId"]
    return {
        "type": "oauth",
        "methodID": method,
        "access": v["access"],
        "refresh": v["refresh"],
        "expires": v["expires"],
        "metadata": safe,
    }
