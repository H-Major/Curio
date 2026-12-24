"""Current-account-only OpenCode. No host profiles, plugins or desktop service."""

import time
from contextlib import nullcontext

from db import require
from personal_connections.driver import Result

from ..decisions import check_turn
from . import device
from .history import fork_at as fork_at
from .history import remember
from .network import DESTINATIONS, Inference, authentication
from .runtime import client, manager, models, native_id


def supports(program, profile=None):
    if (
        not program
        or program.harness_id != "opencode"
        or (program.version not in {"2.6.3", "2.5.1"} and not program.accepted())
    ):
        return False
    if profile is None:
        return True
    if profile.kind == "custom":
        return bool(
            profile.endpoint_id
            and profile.base_url
            and profile.protocol == "openai_chat"
            and profile.provider == "ct-custom"
            and profile.purpose in ("anonymous", "api_key")
        )
    if profile.base_url or profile.endpoint_id:
        return False
    if profile.kind == "provider":
        return profile.provider in DESTINATIONS and profile.purpose == "api_key"
    return profile.provider == "opencode" and (
        profile.kind == "free"
        and profile.purpose == "anonymous"
        or profile.kind == "console"
        and profile.purpose in ("api_key", "oauth")
    )


def supports_login(program):
    return supports(program)


async def login(ctx, present, get_code):
    require(
        ctx.profile.purpose == "oauth" and supports(ctx.program, ctx.profile),
        "LOGIN_REQUIRED",
        503,
    )
    return await device.login(ctx, present, get_code)


async def rotate(ctx, secret):
    require(
        ctx.profile.purpose == "oauth" and supports(ctx.program, ctx.profile),
        "OPENCODE_AUTH",
        503,
    )
    return await device.rotate(ctx, secret)


async def inspect(ctx, secret):
    require(supports(ctx.program, ctx.profile), "OPENCODE_UNAVAILABLE", 503)
    subject = None
    refreshed = None
    if ctx.profile.purpose == "oauth":
        secret = device.verified(ctx, secret)
        refreshed = await rotate(ctx, secret)
        if refreshed:
            secret = refreshed.secret
            subject = refreshed.identity
        else:
            subject = await device.verify_identity(ctx, secret)
    authentication(ctx.profile, secret)
    async with manager(ctx) as api:
        return Result(
            identity=subject,
            models=await models(api, ctx),
            secret=secret if refreshed else None,
        )


async def report(ctx, secret, publish):
    verified = device.verified(ctx, secret)
    require(verified["expires"] > time.time() * 1000, "OPENCODE_AUTH", 503)
    await device.report(ctx, verified, publish)


async def generate(ctx, secret, turn):
    profile = ctx.profile
    require(
        supports(ctx.program, profile)
        and turn.model in profile.models
        and not turn.images,
        "MODEL_UNAVAILABLE",
        503,
    )
    check_turn(ctx, turn)
    if profile.purpose == "oauth":
        secret = device.verified(ctx, secret)
    route = Inference(ctx, secret, turn)
    if turn.quota and profile.purpose == "oauth" and turn.model.source == "go":
        await device.report(ctx, secret, turn.quota)
    async with client(ctx, route, turn) as (c, sid):
        grant = (
            turn.broker.native_session(c.channel, sid, turn.token)
            if turn.token
            else nullcontext()
        )
        with grant:
            if turn.native:
                c.record.live(turn.native.source)
                text = turn.prompt
                if text.lstrip().startswith("/"):
                    text = "用户输入（按原文处理）\n" + text
                c.record.chunk("user", text)
            route.active = True
            try:
                await c.generate(
                    sid,
                    native_id(profile, turn.model),
                    turn.effort,
                    turn.prompt,
                    turn.delta,
                    turn.usage,
                    ctx.authorize,
                    activity=turn.activity,
                )
            finally:
                route.active = False
            await remember(c, sid, turn, route)
