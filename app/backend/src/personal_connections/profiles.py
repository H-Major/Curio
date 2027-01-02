"""Build bounded profiles from typed requests, never from host configuration."""

import re
from dataclasses import replace
from typing import NotRequired, TypedDict
from urllib.parse import parse_qs, urlsplit

from pydantic import SecretStr

from db import Fault, require, uid
from harness_plugins.registry import BUILTINS
from opencode.models import PROVIDERS, valid_id
from opencode.models import endpoint as normalize_url
from personal_credentials import Model, Profile
from personal_credentials.models import NativeConnection
from personal_credentials.safe import encode

from . import contracts as dto
from .driver import Result


def valid(ok):
    require(ok, "VALIDATION_ERROR", 422)


def endpoint(auth, harness, identifier):
    require(
        harness in BUILTINS.matching(lambda s: s.features.custom_endpoint),
        "NOT_FOUND",
        404,
    )
    row = auth.db.execute(
        """SELECT base_url,revision FROM allowed_endpoints
        WHERE endpoint_id=? AND harness_id=? AND enabled=1""",
        (identifier, harness),
    ).fetchone()
    if row is None:
        raise Fault("NOT_FOUND", 404)
    return row["base_url"], row["revision"]


class CustomTarget(TypedDict):
    base_url: str
    endpoint_id: str
    direct_endpoint: NotRequired[bool]


def custom_target(auth, h, body) -> CustomTarget:
    # A directly entered address belongs to this connection only. Legacy IDs
    # retain their original shared endpoint and revocation semantics.
    if body.base_url is not None:
        valid(body.endpoint_id is None and BUILTINS.require(h).features.custom_endpoint)
        address = normalize_url(body.base_url)
        valid(
            address.startswith("https://") and "?" not in address and "#" not in address
        )
        return {"base_url": address, "endpoint_id": uid(), "direct_endpoint": True}
    valid(body.endpoint_id)
    address, _ = endpoint(auth, h, body.endpoint_id)
    return {"base_url": address, "endpoint_id": body.endpoint_id}


def models(values: list[dto.Native]):
    valid(values and len({item.id for item in values}) == len(values))
    return [Model.model_validate(m.model_dump()) for m in values]


def require_key(key: SecretStr | None):
    if not key:
        return None
    value = key.get_secret_value()
    valid(value.strip() == value and value and value.isprintable())
    return value


def connect(auth, h, body, *, discover=False):
    spec = BUILTINS.require(h)
    value = require_key(body.key)
    purpose = "api_key" if value else "anonymous"
    if isinstance(body, dto.OpenCode):
        provider = spec.login_provider
        extra = {}
        if body.kind == "custom":
            valid(not body.provider)
            if body.model_id is None:
                valid(discover)
            else:
                valid(valid_id(body.model_id))
            provider = "ct-custom"
            label = spec.display_name
            extra = {
                **custom_target(auth, h, body),
                "protocol": "openai_chat",
                "models": [Model(id=body.model_id)] if body.model_id else [],
            }
        else:
            valid(not body.model_id and not body.endpoint_id and not body.base_url)
            if body.kind == "provider":
                valid(body.provider in PROVIDERS and value)
                provider = body.provider or ""
                label = PROVIDERS[provider]
            else:
                valid(not body.provider and (body.kind == "free") == (value is None))
                label = spec.display_name + (" Free" if not value else " Console")
        profile = Profile(
            alias=body.alias or label,
            kind=body.kind,
            provider=provider,
            purpose=purpose,
            **extra,
        )
        secret = {"type": "api", "key": value} if value else None
    elif isinstance(body, dto.OfficialKey):
        key = spec.key_profile
        if not key or not value or spec.routes not in {"device", "key"}:
            raise Fault("VALIDATION_ERROR", 422)
        limit = 8192 if spec.routes == "device" else 512
        valid(len(value) <= limit and re.fullmatch(r"[!-~]+", value))
        profile = Profile(
            alias=body.alias, kind=key.kind, provider=key.provider, purpose="api_key"
        )
        secret = key.encode(value)
    else:
        valid(isinstance(body, dto.Dsh))
        secret = value
        if body.kind == "custom":
            valid(body.protocol)
            profile = Profile(
                alias=body.alias,
                kind=body.kind,
                provider="curio",
                purpose=purpose,
                protocol=body.protocol,
                **custom_target(auth, h, body),
                models=[] if discover and not body.models else models(body.models),
            )
        else:
            valid(
                value
                and not body.endpoint_id
                and not body.base_url
                and not body.models
                and not body.protocol
            )
            key = spec.key_profile
            if not key or not value:
                raise Fault("VALIDATION_ERROR", 422)
            profile = Profile(
                alias=body.alias,
                kind=key.kind,
                provider=key.provider,
                purpose="api_key",
            )
            secret = key.encode(value)
    if value:
        needle = encode(value)
        valid(
            (needle[1:-1] if len(value) >= 8 else needle)
            not in encode(profile.model_dump())
        )
    return profile, secret


def login_profile(h, body):
    spec = BUILTINS.require(h)
    alias = body.alias
    if spec.routes == "provider" and "alias" not in body.model_fields_set:
        alias = spec.display_name + " Console"
    return Profile(
        alias=alias, kind=spec.login_kind, provider=spec.login_provider, purpose="oauth"
    )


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
    valid(len(set(names)) == len(names) and all(valid_id(n) for n in names))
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
    if BUILTINS.require(manifest.harness_id).features.connections == "single":
        require(replacing or not manifest.connections, "REVISION_CONFLICT")
        return
    if BUILTINS.require(manifest.harness_id).routes != "provider":
        return
    for item in manifest.connections:
        if item.connection_id == replacing:
            continue
        require(
            (item.kind, item.provider, item.base_url)
            != (profile.kind, profile.provider, profile.base_url),
            "OPENCODE_CHANGED",
        )


def validate_link(h, url, device_code, *, browser=False):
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
    spec = BUILTINS.require(h)
    if browser and device_code is None and (web := spec.browser_login):
        base = "https://" + spec.login_host + web.path
        require(url.startswith(base + "?"), "LOGIN_REQUIRED", 503)
        fields = parse_qs(
            link.query, keep_blank_values=True, strict_parsing=True, max_num_fields=16
        )
        for key in ("state", "code_challenge"):
            values = fields.pop(key, [])
            require(
                len(values) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{43}", values[0]),
                "LOGIN_REQUIRED",
                503,
            )
        require(fields == {k: [v] for k, v in web.parameters}, "LOGIN_REQUIRED", 503)
        return
    require(
        link.scheme == "https"
        and (link.netloc, link.path) == (spec.login_host, spec.login_path),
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
    if spec.routes == "device":
        require(not link.query and device_code, "LOGIN_REQUIRED", 503)
    if spec.routes == "key":
        require(
            query.get("code_challenge_method") == ["S256"]
            and re.fullmatch(r"[A-Za-z0-9_-]{43}", query.get("code_challenge", [""])[0])
            and query.get("state", [""])[0]
            and query.get("redirect_uri") == [spec.login_redirect],
            "LOGIN_REQUIRED",
            503,
        )
    if device_code is not None:
        require(
            spec.routes in ("device", "provider")
            and re.fullmatch(r"[A-Za-z0-9-]{4,32}", device_code),
            "LOGIN_REQUIRED",
            503,
        )


def checked_result(result: Result, profile: Profile, login: bool = False):
    require(isinstance(result, Result), "HARNESS_UNAVAILABLE", 503)
    if login or profile.purpose == "oauth" and result.secret is not None:
        # An OS-managed native login returns only the verified identity.
        host_login = isinstance(profile, NativeConnection) and profile.host_login
        require(
            result.identity
            and re.fullmatch(r"[a-f0-9]{64}", result.identity)
            and (result.secret is None if host_login else result.secret),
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
            len({m.id for m in result.models}) == len(result.models)
            and all(isinstance(m, Model) for m in result.models),
            "MODEL_UNAVAILABLE",
            503,
        )
    if profile.kind == "custom" and profile.provider in {"ct-custom", "curio"}:
        expected = [custom_name(m) for m in profile.models]
        by_name = {custom_name(m): m for m in result.models or []}
        # A native program may only expose part of its current host configuration.
        # Keep the confirmed choices in configuration order. Explicit Curio manifests
        # still require the complete list when saved or revalidated.
        require(
            result.models
            and len(by_name) == len(result.models)
            and by_name.keys() <= set(expected)
            and (isinstance(profile, NativeConnection) or len(by_name) == len(expected)),
            "MODEL_UNAVAILABLE",
            503,
        )
        result = replace(result, models=[by_name[name] for name in expected if name in by_name])
    # A raw address, provider account identifier or upstream message is not a display name.
    label = result.masked_identity
    if not label or not re.fullmatch(
        r"[\w.+-]{0,4}\*{2,16}[\w.+-]{0,4}(?:@[\w.-]{1,64})?", label
    ):
        label = None
    return replace(result, masked_identity=label)
