"""Managed keys reuse the connection grant, inspection, encryption and publication path."""

import asyncio
import re

from pydantic import SecretStr

from db import Fault, require
from personal_credentials import Model
from personal_credentials.models import Identifier, ManagedKey, Positive, Tag

from . import contracts as dto
from . import custom_keys, profiles
from .key_catalog import PRODUCTS, connection
from .key_inventory import (
    Entry,
    group,
    key_tag,
    native_source,
    provider_for,
    saved,
    scan_keys,
    unpack,
)
from .policy import settings

TARGETS = ("codex", "antigravity", "opencode", "dsh")


class Source(dto.Empty):
    native: bool = False
    group: Identifier | None = None
    harness: Tag
    id: Identifier
    revision: Positive


class Change(dto.Empty):
    provider: Tag
    custom: custom_keys.Custom | None = None
    key: dto.Key | None = None
    source: Source | None = None
    replace_id: Identifier | None = None
    remove_id: Identifier | None = None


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


async def state(action):
    local = await scan_keys(action)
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
    return State(
        revision=manifest.revision,
        reason=reason,
        entries=saved(action, manifest) + local,
    )


async def page(actions):
    states = await asyncio.gather(*(state(actions(h)) for h in TARGETS))
    return Page(
        providers=[
            Choice(id=k, name=p.name, url=p.url, targets=p.targets)
            for k, p in PRODUCTS.items()
        ],
        harnesses=dict(zip(TARGETS, states, strict=True)),
    )


async def duplicate(action, grant, tag):
    local = await scan_keys(action, fresh=True)
    matches = [row for row in saved(action, grant.check()) + local if row.group == tag]
    if not matches:
        return False
    require(
        not grant.cid or any(row.id == grant.cid for row in matches),
        "REVISION_CONFLICT",
    )
    require(any(row.enabled for row in matches), "PERMISSION_DENIED", 403)
    return True


def key_value(key) -> str:
    value = profiles.require_key(key)
    if not value or not re.fullmatch(r"[!-~]+", value):
        raise Fault("VALIDATION_ERROR", 422)
    return value


async def change(actions, h, body, match):
    provider = body.provider
    if custom := body.custom:
        profiles.valid(
            provider == "custom"
            and body.key
            and not (body.source or body.replace_id or body.remove_id)
        )
        action = actions(h)
        value = key_value(body.key)
        request = custom.connection(h, body.key, action.vault.list(h))
        profile, secret = profiles.connect(
            action.service.auth, h, request, discover=custom.model_id is None
        )
        grant = action.grant(match, profile=profile, execute=True, reauth=True)
        if not await duplicate(action, grant, key_tag(action, profile, value)):
            await action.service.connect(
                grant,
                secret,
                initial_models=lambda ctx: custom_keys.initial_models(ctx, value),
            )
        return await state(action)

    if body.remove_id:
        action = actions(h)
        profiles.valid(not (body.key or body.source or body.replace_id))
        item = action.grant(match, body.remove_id, reauth=True).existing
        profiles.valid(provider_for(h, item) == provider)
        await action.disconnect(body.remove_id, match)
        return await state(action)

    product = PRODUCTS.get(provider)
    if not product or h not in product.targets:
        raise Fault("VALIDATION_ERROR", 422)
    action = actions(h)
    profiles.valid((body.key is None) != (body.source is None))
    source = None
    recheck = None
    key = body.key
    if ref := body.source:
        profiles.valid(
            not body.replace_id and ref.harness in product.targets and ref.harness != h
        )
        if ref.native:
            source, stored, recheck = await native_source(
                actions(ref.harness), ref, provider
            )
        else:
            source = actions(ref.harness).grant(
                f'"{ref.revision}"', ref.id, execute=True, reauth=True
            )
            profiles.valid(provider_for(ref.harness, source.existing) == provider)
            stored = unpack(ref.harness, source.reveal())
        if not stored:
            raise Fault("VALIDATION_ERROR", 422)
        key = SecretStr(stored)

    value = key_value(key)
    tag = group(action, provider, value)
    if ref and ref.group:
        profiles.valid(tag == ref.group)
    profile, secret = profiles.connect(
        action.service.auth, h, connection(h, provider, key)
    )
    fields: dict[str, object] = {
        "managed_key": ManagedKey(
            provider=provider, group=tag, suffix=value[-4:] if len(value) >= 12 else ""
        )
    }
    if h == "opencode" and profile.kind == "custom":
        fields["models"] = [Model(id=m) for m in product.models]
    if body.replace_id:
        old = action.grant(match, body.replace_id, reauth=True).existing
        profiles.valid(provider_for(h, old) == provider)
        require(old.enabled, "PERMISSION_DENIED", 403)
        fields.update(alias=old.alias, effort_overrides=old.effort_overrides)
        if old.kind == "custom":
            # A recognized legacy endpoint may use a different adapter from
            # today's preset. Keep its exact route, approval and model list.
            profiles.valid(not old.pending_approval and not old.intranet_pin)
            fields.update(
                kind=old.kind,
                provider=old.provider,
                base_url=old.base_url,
                endpoint_id=old.endpoint_id,
                direct_endpoint=old.direct_endpoint,
                protocol=old.protocol,
                models=old.models,
                imported_efforts=old.imported_efforts,
            )
    profile = profile.model_copy(update=fields)
    grant = action.grant(match, body.replace_id, profile, execute=True, reauth=True)
    grant.key_source = source
    if await duplicate(action, grant, tag):
        return await state(action)
    await action.service.connect(grant, secret, recheck=recheck)
    return await state(action)
