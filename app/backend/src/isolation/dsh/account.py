"""Official local account flow. The OAuth grant is never given to the CLI."""

import asyncio
import base64
import hashlib
import json
import re
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

from db import Fault, require
from dsh_cli.imports import grant
from dsh_cli.profiles import AUTH
from personal_connections.driver import Result
from personal_connections.profiles import validate_link

from .. import egress, proxy
from ..loopback import Callback
from ..process import target

PLATFORM = "https://platform.deepseek.com"
API = "https://api.deepseek.com"
INIT = "/auth-api/v0/dsh/auth_init"
EXCHANGE = "/auth-api/v0/dsh/auth_exchange"
WHO = "/auth-api/v0/users/current"
BALANCE = "/api/v0/users/get_user_summary"
CALLBACK = "/oauth/callback"


def encode(value):
    return json.dumps(
        value, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def decode(raw):
    def unique(items):
        result = dict(items)
        require(len(result) == len(items), AUTH, 503)
        return result

    value = json.loads(raw.decode(), object_pairs_hook=unique)
    require(isinstance(value, dict), AUTH, 503)
    return value


def checked(value):
    require(isinstance(value, str) and re.fullmatch(r"[!-~]{1,4096}", value), AUTH, 403)
    return value


def key(profile, secret):
    if profile.kind == "account":
        record = grant(secret)
        require(
            record and record == secret and type(record["payload"]["version"]) is int,
            "LOGIN_REQUIRED",
            403,
        )
        assert record
        return {"x-dsh-auth-token": checked(record["payload"]["token"])}
    if profile.purpose == "anonymous":
        require(not secret and profile.kind == "custom", AUTH, 403)
        return {}
    require(profile.purpose == "api_key", AUTH, 403)
    if profile.protocol == "anthropic_messages":
        return {"x-api-key": checked(secret)}
    return {"authorization": "Bearer " + checked(secret)}


async def fetch(ctx, path, headers, body=None):
    ctx.authorize()
    require(
        not ctx.profile.endpoint_id
        and path in (WHO, BALANCE, INIT, EXCHANGE, "/models"),
        AUTH,
        403,
    )
    origin = API if path == "/models" else PLATFORM
    payload = b""
    if body is not None:
        payload = encode(body)
        headers = {**headers, "content-type": "application/json"}
    msg = egress.Forward(path, headers, payload)
    service = egress.Service(origin, lambda _: egress.Local(403, b""))
    # The inspection timer already bounds DNS, CONNECT and the model GET
    # together. An inner eight-second timer can cut off a DNS retry.
    timed_catalog = (
        path == "/models"
        and body is None
        and getattr(ctx, "timing", None) is not None
    )
    proxy_catalog = timed_catalog and proxy.select(API.removeprefix("https://"), 443)
    async with (
        asyncio.timeout(None if proxy_catalog else 8),
        egress.exchange(ctx, service, "POST" if body else "GET", msg) as response,
    ):
        if timed_catalog:
            if response.status_code == 401:
                raise Fault("LOGIN_REQUIRED", 403)
            if response.status_code in {502, 503, 504}:
                raise Fault("CATALOG_TRANSPORT_INTERRUPTED", 503)
        require(
            response.status_code == 200
            and response.headers.get("content-encoding", "identity") == "identity",
            AUTH,
            503,
        )
        data = bytearray()
        async for part in response.aiter_bytes():
            ctx.authorize()
            require(len(data) + len(part) <= 1024**2, AUTH, 503)
            data.extend(part)
        result = decode(data)
    ctx.authorize()
    if path == "/models":
        return result
    envelope = result.get("data")
    require(
        result.get("code") == 0
        and isinstance(envelope, dict)
        and envelope.get("biz_code") == 0
        and isinstance(envelope.get("biz_data"), dict),
        AUTH,
        403,
    )
    return envelope["biz_data"]


async def identity(ctx, secret, *, login=False):
    headers = key(ctx.profile, secret)
    user = await fetch(ctx, WHO, headers)
    uid = checked(user.get("id"))
    identity = hashlib.sha256(("dsh:" + uid).encode()).hexdigest()
    require(login or ctx.profile.identity == identity, AUTH, 403)
    label = next(
        (
            v
            for v in [user.get(k) for k in ("mobile", "mobile_number", "email")]
            if isinstance(v, str) and v
        ),
        "",
    )
    balance = None
    try:
        wallets = (await fetch(ctx, BALANCE, headers)).get("normal_wallets")
        if (
            isinstance(wallets, list)
            and len(wallets) == 1
            and isinstance(wallets[0], dict)
        ):
            item = wallets[0]
            amount = item.get("balance")
            if (
                item.get("currency") in ("CNY", "USD")
                and isinstance(amount, str)
                and re.fullmatch(r"-?[0-9]{1,18}(?:\.[0-9]{1,12})?", amount)
            ):
                balance = {"amount": amount, "currency": item["currency"]}
    except (OSError, ValueError, TimeoutError, Fault):
        ctx.authorize()
    masked = label[:1] + "***" + label[-2:] if len(label) > 4 else "***"
    return Result(
        identity=identity,
        secret=secret if login else None,
        masked_identity=masked,
        balance=balance,
    )


async def sign_in(ctx, present):
    """A single origin, session, PKCE verifier and state per pending flow."""
    require(not ctx.remote and ctx.profile.kind == "account", AUTH, 403)
    ctx.authorize()
    challenge_input = secrets.token_urlsafe(32)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(challenge_input.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    state = secrets.token_urlsafe(32)
    callback = Callback(ctx, CALLBACK)
    redirect = await callback.bind()
    try:
        init = await fetch(
            ctx,
            INIT,
            {},
            {
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "redirect_uri": redirect,
                "locale": "zh-CN",
                "login_source": "web",
            },
        )
        link = init["authorize_url"]
        validate_link("dsh", link, None)
        duration = init["expires_in"]
        require(
            type(duration) in (int, float)
            and 0 < duration < 86400
            and init.get("authorize_id"),
            AUTH,
            503,
        )
        async with asyncio.timeout(min(300, duration)):
            ctx.authorize()
            present(link, None, min(300, duration))
            code = await callback.wait(state)
            reply = await fetch(
                ctx,
                EXCHANGE,
                {},
                {
                    "code": code,
                    "code_verifier": challenge_input,
                    "redirect_uri": redirect,
                    "device_id": str(uuid4()),
                    "device_model": target().device_model,
                    "os_version": target().system,
                },
            )
            complete = urlsplit(reply["authorized_url"])
            require(
                reply.keys() <= {"token", "authorized_url", "user"}
                and complete.scheme == "https"
                and complete.netloc == "platform.deepseek.com"
                and complete.path == "/dsh/authorized",
                AUTH,
                503,
            )
            return {
                "kind": "grant",
                "payload": {
                    "issuer": PLATFORM,
                    "token": checked(reply["token"]),
                    "version": 1,
                },
            }
    finally:
        await callback.close()
