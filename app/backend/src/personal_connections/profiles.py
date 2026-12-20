"""Build bounded profiles from typed requests, never from host configuration."""

import re
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

from pydantic import SecretStr

from db import Fault, require
from opencode.models import PROVIDERS, SAFE_ID
from personal_credentials import Model, Profile
from personal_credentials.safe import encode

from . import contracts as dto
from .driver import Result


def valid(ok):
    require(ok, "VALIDATION_ERROR", 422)


def endpoint(auth, harness, identifier):
    row = auth.db.execute(
        """SELECT base_url,revision FROM allowed_endpoints
        WHERE endpoint_id=? AND harness_id=? AND enabled=1""",
        (identifier, harness),
    ).fetchone()
    if row is None:
        raise Fault("NOT_FOUND", 404)
    return row["base_url"], row["revision"]


def models(values: list[dto.Native]):
    valid(values and len({item.id for item in values}) == len(values))
    return [Model.model_validate(m.model_dump()) for m in values]


def require_key(key: SecretStr | None):
    if not key:
        return None
    value = key.get_secret_value()
    valid(value.strip() == value and value and value.isprintable())
    return value


def connect(auth, h, body):
    value = require_key(body.key)
    purpose = "api_key" if value else "anonymous"
    if isinstance(body, dto.OpenCode):
        provider = "opencode"
        extra = {}
        if body.kind == "custom":
            valid(
                body.endpoint_id
                and body.model_id
                and SAFE_ID.fullmatch(body.model_id)
                and not body.provider
            )
            if not body.model_id:
                raise Fault("VALIDATION_ERROR", 422)
            address, _ = endpoint(auth, h, body.endpoint_id)
            provider = "ct-custom"
            label = "OpenCode"
            extra = {
                "base_url": address,
                "protocol": "openai_chat",
                "endpoint_id": body.endpoint_id,
                "models": [Model(id=body.model_id)],
            }
        else:
            valid(not body.model_id and not body.endpoint_id)
            if body.kind == "provider":
                valid(body.provider in PROVIDERS and value)
                provider = body.provider or ""
                label = PROVIDERS[provider]
            else:
                valid(not body.provider and (body.kind == "free") == (value is None))
                label = "OpenCode Free" if not value else "OpenCode Console"
        profile = Profile(
            alias=body.alias or label,
            kind=body.kind,
            provider=provider,
            purpose=purpose,
            **extra,
        )
        secret = {"type": "api", "key": value} if value else None
    elif isinstance(body, dto.OfficialKey):
        if h == "codex":
            valid(value and re.fullmatch(r"[!-~]{1,8192}", value))
            profile = Profile(
                alias=body.alias, kind="codex", provider="openai", purpose="api_key"
            )
            secret = {"OPENAI_API_KEY": value}
        else:
            valid(h == "antigravity" and value and re.fullmatch(r"[!-~]{1,512}", value))
            profile = Profile(
                alias=body.alias,
                kind="gemini_key",
                provider="google",
                purpose="api_key",
            )
            secret = value
    else:
        valid(isinstance(body, dto.Dsh))
        if body.kind == "custom":
            valid(body.endpoint_id and body.protocol)
            address, _ = endpoint(auth, h, body.endpoint_id)
            profile = Profile(
                alias=body.alias,
                kind=body.kind,
                provider="curiotree",
                purpose=purpose,
                protocol=body.protocol,
                base_url=address,
                endpoint_id=body.endpoint_id,
                models=models(body.models),
            )
        else:
            valid(
                value and not body.endpoint_id and not body.models and not body.protocol
            )
            profile = Profile(
                alias=body.alias,
                kind="api_key",
                provider="deepseek-official",
                purpose="api_key",
            )
        secret = value
    if value:
        needle = encode(value)
        valid(
            (needle[1:-1] if len(value) >= 8 else needle)
            not in encode(profile.model_dump())
        )
    return profile, secret


def login_profile(h, body):
    if h == "codex":
        return Profile(alias="Codex", kind="codex", provider="openai", purpose="oauth")
    kind, provider = {
        "antigravity": ("google", "google"),
        "dsh": ("account", "deepseek-account"),
        "opencode": ("console", "opencode"),
    }[h]
    return Profile(alias=body.alias, kind=kind, provider=provider, purpose="oauth")


def custom_name(model: Model):
    # Legacy manifests kept the raw allowlist. Inspected catalogs qualify IDs.
    return model.id.removeprefix("ct-custom/") if model.source == "custom" else model.id


def restore_custom(profile: Profile, old) -> Profile:
    """Keep explicit model choices only on a replacement of the exact same service."""
    if not (
        old
        and old.kind == profile.kind == "custom"
        and old.provider == profile.provider == "ct-custom"
        and old.base_url == profile.base_url
        and old.protocol == profile.protocol == "openai_chat"
        and old.models
        and custom_name(old.models[0]) == profile.models[0].id
    ):
        return profile
    names = [custom_name(m) for m in old.models]
    valid(len(set(names)) == len(names) and all(SAFE_ID.fullmatch(n) for n in names))
    allowed = {"ct-custom/" + n for n in names}
    # Never carry over credentials, program/tool evidence, or endpoint approval.
    return Profile.model_validate(
        {
            **profile.model_dump(),
            "models": [Model(id=n) for n in names],
            "imported_efforts": {
                k: v for k, v in old.imported_efforts.items() if k in allowed
            },
            "effort_overrides": {
                k: v for k, v in old.effort_overrides.items() if k in allowed
            },
        }
    )


def check_duplicate(manifest, profile, replacing):
    if manifest.harness_id == "codex":
        require(replacing or not manifest.connections, "REVISION_CONFLICT")
        return
    if manifest.harness_id != "opencode":
        return
    for item in manifest.connections:
        if item.connection_id == replacing:
            continue
        require(
            (item.kind, item.provider, item.base_url)
            != (profile.kind, profile.provider, profile.base_url),
            "OPENCODE_CHANGED",
        )


URLS = {
    "codex": ("auth.openai.com", "/codex/device"),
    "opencode": ("opencode.ai", "/authorize"),
    "antigravity": ("accounts.google.com", "/o/oauth2/auth"),
    "dsh": ("platform.deepseek.com", "/dsh/authorize"),
}


def validate_link(h, url, device_code):
    """Driver owns OAuth state/PKCE binding. Also refuse links outside the fixed authorization surface."""
    require(
        isinstance(url, str)
        and re.fullmatch(r"[!-~]{1,8192}", url)
        and "#" not in url
        and "\\" not in url,
        "LOGIN_REQUIRED",
        503,
    )
    link = urlsplit(url)
    require(
        link.scheme == "https" and (link.netloc, link.path) == URLS[h],
        "LOGIN_REQUIRED",
        503,
    )
    query = parse_qs(link.query, keep_blank_values=True, max_num_fields=48)
    require(
        all(
            len(v) == 1
            and k.lower()
            not in {
                "access_token",
                "refresh_token",
                "token",
                "id_token",
                "code",
                "api_key",
                "client_secret",
                "code_verifier",
            }
            for k, v in query.items()
        ),
        "LOGIN_REQUIRED",
        503,
    )
    if h == "codex":
        require(not link.query and device_code, "LOGIN_REQUIRED", 503)
    if h == "antigravity":
        require(
            query.get("code_challenge_method") == ["S256"]
            and re.fullmatch(r"[A-Za-z0-9_-]{43}", query.get("code_challenge", [""])[0])
            and query.get("state", [""])[0]
            and query.get("redirect_uri")
            == ["https://antigravity.google/oauth-callback"],
            "LOGIN_REQUIRED",
            503,
        )
    if device_code is not None:
        require(
            h in ("codex", "opencode")
            and re.fullmatch(r"[A-Za-z0-9-]{4,32}", device_code),
            "LOGIN_REQUIRED",
            503,
        )


def checked_result(result: Result, profile: Profile, login: bool = False):
    require(isinstance(result, Result), "HARNESS_UNAVAILABLE", 503)
    if login or profile.purpose == "oauth" and result.secret is not None:
        require(
            result.identity
            and re.fullmatch(r"[a-f0-9]{64}", result.identity)
            and result.secret,
            "LOGIN_REQUIRED",
            503,
        )
    if not login:
        require(
            result.secret is None or profile.purpose == "oauth", "LOGIN_REQUIRED", 503
        )
        if profile.purpose == "oauth":
            require(
                profile.identity and result.identity == profile.identity,
                "LOGIN_REQUIRED",
                403,
            )
    if result.models is not None:
        require(
            len(result.models) <= 512
            and len({m.id for m in result.models}) == len(result.models)
            and all(isinstance(m, Model) for m in result.models),
            "MODEL_UNAVAILABLE",
            503,
        )
    if profile.kind == "custom" and profile.provider == "ct-custom":
        # Discovery may reorder the list. Don't silently lose a migrated model,
        # change the primary model, or accept an unrequested addition.
        expected = [custom_name(m) for m in profile.models]
        by_name = {custom_name(m): m for m in result.models or []}
        require(
            result.models
            and len(by_name) == len(result.models) == len(expected)
            and set(expected) == by_name.keys(),
            "MODEL_UNAVAILABLE",
            503,
        )
        result = replace(result, models=[by_name[name] for name in expected])
    # A raw address, provider account identifier or upstream message is not a display name.
    label = result.masked_identity
    if not label or not re.fullmatch(
        r"[\w.+-]{0,4}\*{2,16}[\w.+-]{0,4}(?:@[\w.-]{1,64})?", label
    ):
        label = None
    return replace(result, masked_identity=label)
