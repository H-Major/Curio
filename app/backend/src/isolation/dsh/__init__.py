"""Explicitly qualified dsh versions. No host credentials or legacy launches."""

import asyncio
from dataclasses import replace

from account_programs.qualification import qualified_here
from db import require, uid
from dsh_cli.profiles import POLICY
from dsh_cli.verification import question
from personal_connections.driver import Result, Verification
from personal_connections.incremental import discovery
from personal_credentials.models import NativeConnection

from ..decisions import check_turn
from ..turn import Turn
from ..verification import sample_attachment
from . import account
from .runtime import catalog, client


def supports(program, profile=None) -> bool:
    return bool(
        program
        and program.harness_id == "dsh"
        and (
            (program.electron and program.accepted())
            or (
                (program.version == "0.3.0-rc.3" or program.accepted())
                and program.script
                and program.node
                and program.wheel_package is None
            )
            or (
                program.wheel_package is not None
                and (program.accepted() if program.permits else qualified_here(program))
            )
        )
        and (
            profile is None
            or (profile.kind, profile.provider, profile.purpose)
            in {
                ("account", "deepseek-account", "oauth"),
                ("api_key", "deepseek-official", "api_key"),
                ("custom", "curio", "api_key"),
                ("custom", "curio", "anonymous"),
            }
        )
    )


def supports_login(program) -> bool:
    return supports(program)


def check(ctx):
    ctx.authorize()
    require(supports(ctx.program, ctx.profile), POLICY, 503)


async def login(ctx, present, get_code) -> Result:
    check(ctx)
    secret = await account.sign_in(ctx, present)
    result = await account.identity(ctx, secret, login=True)
    return replace(result, models=await catalog(ctx, secret))


async def inspect(ctx, secret) -> Result:
    check(ctx)
    result = (
        # A newly confirmed host grant has no account ID until WHO succeeds.
        await account.identity(
            ctx,
            secret,
            login=ctx.profile.identity is None
            and (not ctx.remote or isinstance(ctx.profile, NativeConnection)),
        )
        if ctx.profile.kind == "account"
        else Result()
    )
    identify = discovery(ctx).identify
    if result.identity and identify:
        await identify(result.identity)
    return replace(result, models=await catalog(ctx, secret))


async def rotate(ctx, secret) -> Result | None:
    """The v1 grant is opaque. Only the login attempt has an expires_in.

    There is no refresh endpoint. Reject unknown formats before creating a
    process. An invalidated grant requires a new interactive login.
    """
    check(ctx)
    if ctx.profile.purpose == "oauth":
        require(ctx.profile.identity, "LOGIN_REQUIRED", 403)
        account.key(ctx.profile, secret)
    return None


async def run(ctx, secret, turn):
    check(ctx)
    require(
        any(m.id == turn.model.id for m in ctx.profile.models), "MODEL_UNAVAILABLE", 403
    )
    async with client(ctx, secret, turn) as acp:
        await acp.generate(
            turn.model.id,
            turn.effort,
            turn.prompt,
            turn.delta,
            turn.usage,
            turn.approve,
            ctx.authorize,
            turn.activity,
            turn.replace,
        )
        ctx.authorize()
        return acp.completed


async def generate(ctx, secret, turn) -> None:
    check_turn(ctx, turn)
    if ctx.profile.purpose == "oauth":
        # A v1 account has one operation, the turn itself. Driver.generate
        # has just verified both executable trees and the runtime. This
        # local check must never produce or silently consume a replacement.
        require(await rotate(ctx, secret) is None, "LOGIN_REQUIRED", 403)
    await run(ctx, secret, turn)


async def verify(ctx, secret, model: str, read: bool, search: bool) -> Verification:
    check(ctx)
    native = next((item for item in ctx.profile.models if item.id == model), None)
    require(native, "MODEL_UNAVAILABLE", 403)
    assert native

    async def allow():
        ctx.authorize()
        return search

    aid = uid() if read else None
    answer = []
    turn = Turn(
        native,
        None,
        search,
        question(aid, search) if read or search else "请只回复 OK。",
        answer.append,
        lambda *_: None,
        allow,
    )
    async with sample_attachment(turn, aid), asyncio.timeout(175):
        await run(ctx, secret, turn)
    ctx.authorize()
    text = "".join(answer).strip()
    return Verification(
        bool(text),
        turn.results.get("read") == "supported",
        turn.results.get("search") == "supported",
        turn.results.get("read_search") == "supported",
    )
