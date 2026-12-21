"""Bridge a single local OAuth callback to the initiating CLI's private loopback."""

import asyncio
import errno
from urllib.parse import parse_qs, urlencode, urlsplit

from db import Fault, require
from harness_plugins.codex.spec import BROWSER
from personal_connections.profiles import validate_link
from personal_credentials.safe import decode

from .. import egress
from ..egress import Forward, Local, Network, allow
from ..loopback import Callback
from ..process import Process
from . import authorization as auth

PARAMS = dict(BROWSER.parameters)
REDIRECT = urlsplit(PARAMS["redirect_uri"])
if REDIRECT.hostname != "127.0.0.1" or REDIRECT.port is None:
    raise ValueError("Codex callback must be bound to IPv4 loopback")
PORT: int = REDIRECT.port


class BrowserGrant(auth.Grant):
    """The CLI retains the verifier. Only the matching authorization code may leave."""

    def __init__(self):
        super().__init__()
        self.code: str | None = None
        self.challenge: str | None = None
        self.route: bytes | None = None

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

    def account(self, r):
        auth.check_account_request(r)
        if self.route is None:
            raise Fault(auth.ERROR, 403)
        return Local(200, self.route)

    async def verify_account(self, ctx, credentials):
        # /success starts the CLI's short account routing deadline. Complete
        # the one upstream check first, keeping only this grant's verified row.
        service = auth.upstream(auth.CHAT, self.account)
        msg = Forward(auth.CHECK, auth.headers(credentials))
        async with egress.exchange(ctx, service, "GET", msg) as response:
            raw = await egress.bounded(response)
            route = auth.routing(credentials, response.status_code, raw)
        ctx.authorize()
        self.route = route


async def inside(process, path, status):
    # Never relay HTTP headers, redirects, HTML or browser-supplied paths.
    response = await process.request(
        op="manager",
        port=PORT,
        method="GET",
        path=path,
        headers={"Host": REDIRECT.netloc, "Connection": "close"},
    )
    require(response["status"] == status, auth.ERROR, 403)


async def completed(ctx, child, login_id):
    assert child.stdout
    for _ in range(64):
        line = await child.stdout.readline()
        require(line and len(line) <= 1024**2, auth.ERROR, 503)
        answer = decode(line)
        if answer.get("method") == "account/login/completed":
            data = answer["params"]
            require(
                data["loginId"] == login_id and data["success"] is True, auth.ERROR, 403
            )
            ctx.authorize()
            return
    raise Fault(auth.ERROR, 503)


async def authorize(ctx, present, callback):
    plan = auth.plan_for(ctx)
    plan.command += ["app-server"]
    step = BrowserGrant()
    network = Network(
        ctx,
        {
            auth.AUTH: auth.upstream(auth.AUTH, step.dispatch),
            auth.CHAT: auth.upstream(auth.CHAT, step.account),
        },
    )
    process = Process(ctx.authorize, network)
    try:
        child = await process.start(plan, timeout=300)
        result = await auth.account_request(
            ctx, child, "account/login/start", {"type": "chatgpt"}
        )
        require(result["type"] == "chatgpt", auth.ERROR, 403)
        login_id = auth.required(result, "loginId")
        url = result["authUrl"]
        validate_link(ctx.harness_id, url, None, browser=True)
        fields = parse_qs(urlsplit(url).query)
        state = fields["state"][0]
        step.challenge = fields["code_challenge"][0]
        ctx.authorize()
        present(url, None, 300)
        step.code = await callback.wait(state)
        query = urlencode({"state": state, "code": step.code})
        await inside(process, REDIRECT.path + "?" + query, 302)
        credentials = await auth.read_auth(process)
        identity = step.check(credentials)
        await step.verify_account(ctx, credentials)
        # The CLI finalizes the transaction after its internal success page.
        await inside(process, "/success", 200)
        await completed(ctx, child, login_id)
        return identity, credentials
    except Fault:
        if network.proxy_failed:
            raise Fault("PROXY_UNAVAILABLE", 503) from None
        raise
    finally:
        await process.close()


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
