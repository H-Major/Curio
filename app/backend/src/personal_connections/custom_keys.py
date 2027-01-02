"""Initial model discovery for an explicitly entered service and fresh API key."""

import asyncio
import json
from typing import Literal
from urllib.parse import quote, urlsplit

from pydantic import Field

from db import Fault, require
from harness_plugins.catalog import NativeValue, valid
from identity.policy import approved_url, endpoint_url
from opencode.models import valid_id
from personal_credentials import Model

from . import contracts as dto
from . import profiles

UNAVAILABLE = "CUSTOM_MODELS_UNAVAILABLE"


class Custom(dto.Empty):
    base_url: str = Field(min_length=1, max_length=2048)
    protocol: Literal["openai_chat", "anthropic_messages"]
    model_id: NativeValue | None = None

    def connection(self, h, key, manifest):
        profiles.valid(
            h == "dsh" or (h == "opencode" and self.protocol == "openai_chat")
        )
        base = endpoint_url(self.base_url)
        used = {item.alias for item in manifest.connections}
        alias = "自定义服务"
        index = 1
        while alias in used:
            index += 1
            alias = f"自定义服务 {index}"
        if h == "opencode":
            return dto.OpenCode(
                kind="custom",
                alias=alias,
                base_url=base,
                key=key,
                model_id=self.model_id,
            )
        return dto.Dsh(
            kind="custom",
            alias=alias,
            base_url=base,
            key=key,
            protocol=self.protocol,
            models=[dto.Native(id=self.model_id)] if self.model_id else [],
        )


async def initial_models(ctx, key):
    """Use the same grant and public egress as the connection being installed."""
    ctx.authorize()
    profile = ctx.profile
    require(
        urlsplit(profile.base_url).hostname not in ctx.denied_hosts(),
        "ENDPOINT_NOT_PUBLIC",
        422,
    )
    if profile.models:
        # A manual ID skips the catalog request, never public address checks.
        await approved_url(profile.base_url)
        return profile.models
    try:
        async with asyncio.timeout(10):
            models = await read_models(ctx, key)
    except Fault:
        raise
    except Exception:  # noqa: BLE001 - never propagate transport or payload details
        raise Fault(UNAVAILABLE, 422) from None
    ctx.authorize()
    return models


async def read_models(ctx, key):
    from isolation import egress

    anthropic = ctx.profile.protocol == "anthropic_messages"
    headers = (
        {"x-api-key": key, "anthropic-version": "2023-06-01"}
        if anthropic
        else {"authorization": "Bearer " + key}
    )
    path = "/v1/models" if anthropic else "/models"
    service = egress.Service(ctx.profile.base_url, lambda _: egress.Local(403, b""))
    accepted = valid_id if ctx.harness_id == "opencode" else valid
    ids = {}
    cursors = set()
    remaining = 4 * 1024**2
    while True:
        msg = egress.Forward(path, headers)
        async with egress.exchange(ctx, service, "GET", msg) as response:
            require(
                response.status_code == 200
                and response.headers.get("content-encoding", "identity") == "identity",
                UNAVAILABLE,
                422,
            )
            data = bytearray()
            async for chunk in response.aiter_bytes():
                ctx.authorize()
                remaining -= len(chunk)
                require(remaining >= 0, UNAVAILABLE, 422)
                data.extend(chunk)
        payload = json.loads(data)
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise Fault(UNAVAILABLE, 422)
        for row in payload["data"]:
            if not isinstance(row, dict) or not accepted(name := row.get("id")):
                continue
            if name == key or (len(key) >= 8 and key in name):
                continue
            ids[name] = None
        if not anthropic or payload.get("has_more") is not True:
            break
        # The provider may supply a cursor, never a new destination or path.
        cursor = payload.get("last_id")
        if not valid(cursor) or cursor not in ids or cursor in cursors:
            raise Fault(UNAVAILABLE, 422)
        cursors.add(cursor)
        path = "/v1/models?after_id=" + quote(cursor, safe="")
        require(len(path) <= 8192, UNAVAILABLE, 422)
    require(ids, UNAVAILABLE, 422)
    return [Model(id=name) for name in ids]
