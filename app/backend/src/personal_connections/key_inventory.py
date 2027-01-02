"""Owner-only, redacted index. Never persist native secrets or run credential helpers."""

import asyncio
import hmac
from contextlib import suppress

from pydantic import Field

from db import Fault, require
from personal_credentials import VaultError
from personal_credentials.models import Identifier, Positive, Tag

from . import contracts as dto
from .key_catalog import PRODUCTS
from .policy import target


class Entry(dto.Empty):
    id: Identifier
    revision: Positive
    enabled: bool
    provider: Tag
    group: Identifier
    suffix: str = Field(max_length=4)
    alias: str
    base_url: str | None = Field(default=None, exclude_if=lambda v: v is None)
    origin: str | None = None
    shareable: bool = False


def provider_for(h, item):
    if item.purpose != "api_key":
        return None
    if item.managed_key:
        return item.managed_key.provider
    if item.base_url:
        for name, product in PRODUCTS.items():
            if h not in product.targets or item.base_url != product.url:
                continue
            if item.protocol == (
                "anthropic_messages" if name == "anthropic" else "openai_chat"
            ):
                return name
            if h == "codex" and name == "openai" and item.protocol == "responses":
                return name
        return "custom"
    if h == "dsh" and item.provider == "deepseek-official":
        return "deepseek"
    return item.provider if item.provider in PRODUCTS else "custom"


def unpack(h, stored):
    if isinstance(stored, dict):
        return stored.get("OPENAI_API_KEY" if h == "codex" else "key")
    return stored if isinstance(stored, str) else None


def group(action, provider, value):
    # Keep the original equality tag for existing managed connections.
    data = f"curio-managed-key-v1\x00{action.who.user_id}\x00{provider}\x00{value}"
    return hmac.digest(action.service.auth.store.secret, data.encode(), "sha256").hex()[
        :32
    ]


def key_tag(action, item, value):
    destination = provider_for(action.h, item)
    if destination == "custom":
        destination = f"custom\x00{item.protocol}\x00{item.base_url}"
    return group(action, destination, value)


def describe(action, item, value=None):
    provider = provider_for(action.h, item)
    # Unknown or unapproved sources are distinct even when aliases/tails match.
    tag, suffix = item.connection_id, ""
    if meta := item.managed_key:
        tag, suffix = meta.group, meta.suffix
    elif value:
        tag = key_tag(action, item, value)
        suffix = value[-4:] if len(value) >= 12 else ""
    return Entry(
        id=item.connection_id,
        revision=item.revision,
        provider=provider,
        enabled=item.enabled,
        group=tag,
        suffix=suffix,
        alias=item.alias,
        base_url=item.base_url if provider == "custom" else None,
        shareable=bool(
            item.enabled and provider in PRODUCTS and (item.managed_key or value)
        ),
    )


def saved(action, manifest):
    rows = []
    action.service.auth.check_live(action.who)
    for item in manifest.connections:
        if item.purpose != "api_key":
            continue
        value = None
        if (
            not item.managed_key
            and manifest.enabled
            and item.enabled
            and not item.needs_reauth
        ):
            with suppress(Fault, VaultError):
                target(action.service.auth, action.h, item)
                value = unpack(
                    action.h,
                    action.vault.reveal(
                        action.h,
                        item.connection_id,
                        expected_revision=item.revision,
                        identity_version=item.identity_version,
                        authorize=lambda current, old=item: current == old,
                    ),
                )
        rows.append(describe(action, item, value))
    return rows


def project_native(action, sources, mode):
    manager = action.service.native
    owner, h = action.who.user_id, action.h
    rows = []
    for origin, candidate in sources.items():
        if candidate.profile.purpose != "api_key":
            continue
        item = candidate.connection(owner, h)
        enabled = origin not in manager.disabled
        value = (
            unpack(h, candidate.secret) if enabled and not candidate.helper else None
        )
        entry = describe(action, item, value)
        entry.origin = origin
        entry.revision = mode.revision
        entry.enabled = enabled
        rows.append(entry)
    return rows


async def scan_keys(action, *, fresh=False):
    from . import native

    manager = action.service.native
    mode = manager.admin(action.who)
    if not mode.enabled:
        return []
    h = action.h
    rows = manager.key_index.get(h)
    if fresh or rows is None:
        sources, _ = await asyncio.to_thread(native.scan, action.who.user_id, h)
        require(mode == manager.admin(action.who), "REVISION_CONFLICT")
        rows = project_native(action, sources, mode)
        manager.key_index[h] = rows
    return [
        row.model_copy(
            update={
                "revision": mode.revision,
                "shareable": row.shareable
                and "host.manage" in action.who.permissions
                and row.id in manager.catalogs.get(h, {}),
            }
        )
        for row in rows
    ]


async def native_source(action, ref, provider):
    """A local, explicit copy pins the selected source, product, value and mode."""
    from . import native

    manager = action.service.native
    owner, h = action.who.user_id, action.h
    require("host.manage" in action.who.permissions, "PERMISSION_DENIED", 403)
    mode = manager.admin(action.who)
    item = manager.catalogs.get(h, {}).get(ref.id)
    require(
        mode.enabled
        and mode.revision == ref.revision
        and item
        and item.origin not in manager.disabled
        and provider_for(h, item) == provider,
        "LOCAL_CONNECTION_CHANGED",
    )
    manifest = action.vault.list(h)
    grant = action.grant(
        f'"{manifest.revision}"', profile=item, execute=True, reauth=True
    )

    def check():
        require(
            manager.admin(action.who) == mode
            and item.origin not in manager.disabled
            and manager.catalogs.get(h, {}).get(ref.id) == item,
            "LOCAL_CONNECTION_CHANGED",
        )

    grant.source_guard = check

    async def read():
        grant.check()
        sources, _ = await asyncio.to_thread(native.scan, owner, h)
        grant.check()
        candidate = sources.get(item.origin)
        require(
            candidate
            and not candidate.helper
            and candidate.connection(owner, h).source_revision == item.source_revision,
            "LOCAL_CONNECTION_CHANGED",
        )
        value = unpack(h, candidate.secret)
        require(
            value and group(action, provider, value) == ref.group,
            "LOCAL_CONNECTION_CHANGED",
        )
        return value

    return grant, await read(), read
