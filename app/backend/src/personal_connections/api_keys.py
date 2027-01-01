"""Managed keys reuse the connection grant, inspection, encryption and publication path."""

import hmac
import re

from pydantic import Field, SecretStr

from db import require
from personal_credentials import Model
from personal_credentials.models import Identifier, ManagedKey, Positive, Tag

from . import contracts as dto
from . import profiles
from .key_catalog import PRODUCTS, connection
from .policy import settings

TARGETS = ("codex", "antigravity", "opencode", "dsh")


class Source(dto.Empty):
    harness: Tag
    id: Identifier
    revision: Positive


class Change(dto.Empty):
    provider: Tag
    key: dto.Key | None = None
    source: Source | None = None
    replace_id: Identifier | None = None
    remove_id: Identifier | None = None


class Entry(dto.Empty):
    id: Identifier
    revision: Positive
    enabled: bool
    provider: Tag
    group: Identifier
    suffix: str = Field(max_length=4)


class State(dto.Empty):
    revision: Positive
    reason: str | None
    entries: list[Entry]


class Choice(dto.Empty):
    id: Tag
    name: str
    url: str
    targets: list[str]


class Page(dto.Empty):
    providers: list[Choice]
    harnesses: dict[str, State]


def state(action):
    h = action.h
    service = action.service
    service.auth.check_live(action.who)
    manifest = action.vault.list(h)
    program = service.programs.get(h)
    reason = None
    if not settings(service.auth, h)[1] or not manifest.enabled:
        reason = "disabled"
    elif not program or not service.driver.supports(h, program):
        reason = "unavailable"
    elif h == "codex" and any(not c.managed_key for c in manifest.connections):
        reason = "occupied"
    return State(
        revision=manifest.revision,
        reason=reason,
        entries=[
            Entry(
                id=c.connection_id,
                revision=c.revision,
                enabled=c.enabled,
                **c.managed_key.model_dump(),
            )
            for c in manifest.connections
            if c.managed_key
        ],
    )


def page(actions):
    return Page(
        providers=[
            Choice(id=k, name=p.name, url=p.url, targets=p.targets)
            for k, p in PRODUCTS.items()
        ],
        harnesses={h: state(actions(h)) for h in TARGETS},
    )


def group(action, provider, value):
    # Opaque per-owner equality tag. Never share ciphertext across grant boundaries.
    data = f"curio-managed-key-v1\x00{action.who.user_id}\x00{provider}\x00{value}"
    return hmac.digest(action.service.auth.store.secret, data.encode(), "sha256").hex()[
        :32
    ]


async def change(actions, h, body, match):
    provider = body.provider
    product = PRODUCTS.get(provider)
    profiles.valid(product and h in product.targets)
    action = actions(h)
    if body.remove_id:
        profiles.valid(not (body.key or body.source or body.replace_id))
        item = action.grant(match, body.remove_id, reauth=True).existing
        profiles.valid(item.managed_key and item.managed_key.provider == provider)
        await action.disconnect(body.remove_id, match)
        return state(action)

    profiles.valid((body.key is None) != (body.source is None))
    source = None
    key = body.key
    if ref := body.source:
        profiles.valid(
            not body.replace_id and ref.harness in product.targets and ref.harness != h
        )
        source = actions(ref.harness).grant(
            f'"{ref.revision}"', ref.id, execute=True, reauth=True
        )
        meta = source.existing.managed_key
        profiles.valid(meta and meta.provider == provider)
        stored = source.reveal()
        if ref.harness == "codex":
            stored = stored["OPENAI_API_KEY"]
        elif ref.harness == "opencode":
            stored = stored["key"]
        key = SecretStr(stored)

    value = profiles.require_key(key)
    profiles.valid(value and re.fullmatch(r"[!-~]+", value))
    tag = group(action, provider, value)
    if source:
        profiles.valid(tag == source.existing.managed_key.group)
    profile, secret = profiles.connect(
        action.service.auth, h, connection(h, provider, key)
    )
    fields = {
        "managed_key": ManagedKey(
            provider=provider, group=tag, suffix=value[-4:] if len(value) >= 12 else ""
        )
    }
    if h == "opencode" and profile.kind == "custom":
        fields["models"] = [Model(id=m) for m in product.models]
    if body.replace_id:
        old = action.grant(match, body.replace_id, reauth=True).existing
        profiles.valid(old.managed_key and old.managed_key.provider == provider)
        require(old.enabled, "PERMISSION_DENIED", 403)
        fields.update(alias=old.alias, effort_overrides=old.effort_overrides)
        if old.kind == "custom":
            profiles.valid(
                old.base_url == profile.base_url and old.protocol == profile.protocol
            )
            fields.update(models=old.models)
    profile = profile.model_copy(update=fields)
    grant = action.grant(match, body.replace_id, profile, execute=True, reauth=True)
    grant.key_source = source
    for item in grant.check().connections:
        meta = item.managed_key
        if meta and meta.group == tag:
            require(
                not grant.cid or grant.cid == item.connection_id, "REVISION_CONFLICT"
            )
            require(item.enabled, "PERMISSION_DENIED", 403)
            return state(action)
    await action.service.connect(grant, secret)
    return state(action)
