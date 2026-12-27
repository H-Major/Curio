"""Own the single native loopback callback and its short-lived PKCE grant."""

import asyncio
import base64
import errno
import hashlib
import secrets
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit

from db import Fault, require
from harness_plugins.codex.spec import BROWSER
from personal_connections.profiles import validate_link
from personal_credentials.safe import decode

from .. import egress
from ..egress import Forward, allow
from ..loopback import Callback
from . import authorization as auth

PARAMS = dict(BROWSER.parameters)
REDIRECT = urlsplit(PARAMS["redirect_uri"])
if REDIRECT.hostname != "127.0.0.1" or REDIRECT.port is None:
    raise ValueError("Codex callback must be bound to IPv4 loopback")
PORT: int = REDIRECT.port


class BrowserGrant(auth.Grant):
    """Only the matching authorization code and verifier may leave Curio."""

    def __init__(self):
        super().__init__()
        self.code: str | None = None
        self.challenge: str | None = None

    def dispatch(self, r):
        allow(
            self.code
            and self.challenge
            and not self.consumed
            and r.path == auth.TOKEN
            and r.method == "POST"
            and not r.query
            and len(r.body) <= 32768
        )
        auth.check_exchange(
            r.body,
            PARAMS["client_id"],
            PARAMS["redirect_uri"],
            self.code,
            self.challenge,
        )
        self.consumed = True
        self.code = None
        # Reject any additional attempt to obtain a platform API key.
        return Forward(
            auth.TOKEN,
            {"content-type": "application/x-www-form-urlencoded"},
            r.body,
            self.issued_tokens,
        )


def credentials_for(issued):
    # The account hint from this exchange is never sufficient to log in.
    # Verify the selected account against the provider before publishing.
    tokens = {
        key: auth.required(issued, key)
        for key in ("id_token", "access_token", "refresh_token")
    }
    try:
        _, payload, _ = tokens["id_token"].split(".")
        claims = decode(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        account = claims["https://api.openai.com/auth"]
        tokens["account_id"] = auth.required(account, "chatgpt_account_id")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Fault(auth.ERROR, 403) from None
    return {
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "last_refresh": datetime.now(UTC).isoformat(),
        "tokens": tokens,
    }


async def authorize(ctx, present, callback):
    # The CLI and Curio now share the network stack. Only Curio binds
    # the registered redirect port. No second listener or callback relay.
    step = BrowserGrant()
    verifier = secrets.token_urlsafe(32)
    state = secrets.token_urlsafe(32)
    step.challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .decode()
        .rstrip("=")
    )
    url = (
        auth.AUTH
        + BROWSER.path
        + "?"
        + urlencode(PARAMS | {"state": state, "code_challenge": step.challenge})
    )
    validate_link(ctx.harness_id, url, None, browser=True)
    ctx.authorize()
    present(url, None, 300)
    step.code = await callback.wait(state)
    ctx.authorize()
    body = urlencode(
        {
            "grant_type": "authorization_code",
            "code": step.code,
            "code_verifier": verifier,
            "client_id": PARAMS["client_id"],
            "redirect_uri": PARAMS["redirect_uri"],
        }
    ).encode("ascii")
    request = step.dispatch(egress.Request("POST", auth.TOKEN, "", {}, body))
    service = auth.upstream(auth.AUTH, step.dispatch)
    async with egress.exchange(ctx, service, "POST", request) as response:
        require(response.status_code == 200, auth.ERROR, 403)
        step.issued_tokens(response.status_code, await egress.bounded(response))
    ctx.authorize()
    credentials = credentials_for(step.issued)
    identity = step.check(credentials)
    await auth.verified_route(ctx, credentials)
    return identity, credentials


async def login(ctx, present):
    if ctx.remote or not ctx.prefer_browser:
        return await auth.device(ctx, present)
    callback = Callback(ctx, REDIRECT.path, allow_scope=True, expected_issuer=auth.AUTH)
    try:
        redirect = await callback.bind(PORT)
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        # No browser URL has been issued. Do not touch the other listener.
        return await auth.device(ctx, present)
    try:
        require(redirect == PARAMS["redirect_uri"], auth.ERROR, 503)
        async with asyncio.timeout(300):
            return await authorize(ctx, present, callback)
    finally:
        await callback.close()
