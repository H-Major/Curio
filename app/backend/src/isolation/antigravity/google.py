"""Google CLI OAuth and same-account renewal, isolated from model generation.

File grants are staged in an operation-specific home. The native host login
uses the selected CLI to verify its own identity without exporting a grant.
Successful sign-in never replaces program qualification.
"""

import asyncio
import base64
import hashlib
import re

from antigravity_cli.profiles import account_id, masked
from antigravity_cli.runtime import (
    GOOGLE_FILES,
    UNIFIED_SESSION,
    google_email,
    host_login_env,
    host_login_home,
    policy,
)
from db import Fault, require
from harness_plugins.antigravity.spec import SPEC
from personal_credentials.models import NativeConnection
from personal_credentials.safe import decode, encode

from ..authorization_code import AuthorizationCode, unique
from ..egress import Forward, Local, Network, Service, allow, prepare_mapped_dns
from ..process import Process, image, target

TOKEN = "https://oauth2.googleapis.com"
INFO = "https://www.googleapis.com"
CATALOG = "https://daily-cloudcode-pa.googleapis.com"
REDIRECT = SPEC.login_redirect
FAILURE = "LOGIN_REQUIRED"
FLEXIBLE = "https://www.googleapis.com/auth/flexible-api"
USER = "openid https://www.googleapis.com/auth/userinfo.email"
PROFILE = USER + " https://www.googleapis.com/auth/userinfo.profile"
CLOUD = " ".join(
    "https://www.googleapis.com/auth/" + name
    for name in (
        "cloud-platform",
        "userinfo.email",
        "userinfo.profile",
        "cclog",
        "experimentsandconfigs",
    )
)
AICODE = CLOUD + " https://www.googleapis.com/auth/aicode"


class Consent(AuthorizationCode):
    def __init__(self, url):
        super().__init__(SPEC, url)

    def complete(self, response):
        # Google may display only the one-time code. This flow is bound to
        # the authenticated initiating device. consume() must still verify
        # the original client, redirect and S256 proof before any exchange.
        if isinstance(response, str) and re.fullmatch(
            r"4/[A-Za-z0-9._~+-]{20,4094}", response
        ):
            allow(self.state and not self.consumed and self.code is None)
            self.state = None
            self.code = response
            return response
        return super().complete(response)

    def check_request(self, auth):
        allow(
            set(auth)
            == {
                "access_type",
                "client_id",
                "code_challenge",
                "code_challenge_method",
                "prompt",
                "redirect_uri",
                "response_type",
                "scope",
                "state",
            }
        )
        allow(
            auth["access_type"] == "offline"
            and auth["scope"] == FLEXIBLE
            and re.fullmatch(
                r"[a-zA-Z0-9.-]+\.apps\.googleusercontent\.com", auth["client_id"]
            )
        )

    def check_extra(self, fields):
        allow(
            set(fields) <= {"scope", "authuser", "prompt", "iss", "hd"}
            and fields.get("iss", "https://accounts.google.com")
            == "https://accounts.google.com"
        )

    def consume(self, fields):
        allow("scope" not in fields or fields["scope"] == USER)
        super().consume(fields)


class Routes:
    def __init__(self, ctx):
        self.ctx = ctx
        self.consent: Consent | None = None
        self.pending_tokens: dict[bytes, object] = {}
        self.denied = False

    def token_response(self, key, attempt, status, raw):
        # A failed exchange cannot be masked by a cached "signed in" status.
        if status in (400, 401, 403):
            self.denied = True
        elif status == 200 and self.pending_tokens.get(key) is attempt:
            data = decode(raw)
            if (
                isinstance(data, dict)
                and isinstance(data.get("access_token"), str)
                and data.get("access_token")
                and not data.get("error")
            ):
                del self.pending_tokens[key]
        return raw

    def check_tokens(self):
        # A timeout, rate limit or malformed response is not evidence of revocation.
        require(not self.denied, FAILURE, 403)
        require(not self.pending_tokens, "PROVIDER_UNAVAILABLE", 503)

    def token(self, r):
        allow(r.path == "/token" and r.method == "POST" and not r.query)
        data = unique(r.body.decode("ascii"))
        base = {"client_id", "client_secret", "grant_type"}
        if data["grant_type"] == "authorization_code":
            fields = base | {"code", "code_verifier", "redirect_uri"}
            # Some releases explicitly request the identity scope. Consent
            # checks its exact value, independently of the CLI version.
            allow(set(data) in (fields, fields | {"scope"}) and self.consent)
            if self.consent:
                self.consent.consume(data)
        else:
            # Native agy may renew the original grant without requesting a scope.
            # Never synthesize a scope or accept arbitrary additional fields.
            fields = base | {"refresh_token"}
            allow(data["grant_type"] == "refresh_token")
            if "scope" in data:
                allow(set(data) == fields | {"scope"} and data["scope"] in {CLOUD, AICODE, PROFILE})
            else:
                profile = getattr(self.ctx, "profile", None)
                allow(
                    set(data) == fields
                    and isinstance(profile, NativeConnection)
                    and profile.kind == "google"
                    and profile.purpose == "oauth"
                )
        # agy can retry the same refresh after a failed TLS handshake. A
        # successful retry settles only this grant and scope. A late response
        # cannot settle a newer attempt, and explicit rejection stays fatal.
        key = hashlib.sha256(encode(data)).digest()
        attempt = object()
        self.pending_tokens[key] = attempt
        return Forward(
            r.path,
            {"content-type": "application/x-www-form-urlencoded"},
            r.body,
            transform=lambda status, raw: self.token_response(
                key, attempt, status, raw
            ),
        )

    def userinfo(self, r):
        allow(
            r.path == "/oauth2/v2/userinfo"
            and r.method == "GET"
            and not r.query
            and not r.body
        )
        return Forward(r.path, {"authorization": r.headers["authorization"]})

    def directory(self, r) -> Forward | Local:
        allow(r.method == "POST" and not r.query and len(r.body) <= 16384)
        data = decode(r.body)
        if r.path == "/v1internal:loadCodeAssist":
            allow(set(data) in ({"metadata"}, {"cloudaicompanionProject", "metadata"}))
        else:
            allow(
                r.path
                in {
                    "/v1internal:fetchAvailableModels",
                    "/v1internal:listExperiments",
                    "/v1internal:fetchUserInfo",
                    "/v1internal:retrieveUserQuotaSummary",
                    "/v1internal:fetchAdminControls",
                }
                and set(data) == {"project"}
            )
        return Forward(r.path, self.headers(r), r.body)

    def headers(self, r):
        auth = r.headers["authorization"]
        allow(re.fullmatch(r"Bearer [!-~]+", auth))
        headers = {
            "authorization": auth,
            "content-type": "application/json",
        }
        if "x-aicode-account-track" in r.headers:
            headers["x-aicode-account-track"] = r.headers["x-aicode-account-track"]
        agent = r.headers.get("user-agent", "")
        if agent.startswith(f"antigravity/cli/{self.ctx.program.version} "):
            headers["user-agent"] = agent
        return headers

    def token_service(self):
        return Service(TOKEN, self.token)

    def catalog_service(self):
        return Service(CATALOG, self.directory)

    def network(self):
        return Network(
            self.ctx,
            {
                TOKEN: self.token_service(),
                INFO: Service(INFO, self.userinfo),
                CATALOG: self.catalog_service(),
            },
        )


def private(name):
    return target().paths.private(".gemini/antigravity-cli/" + name)


def unified_marker():
    return target().paths.private(UNIFIED_SESSION.as_posix())


def outputs():
    return (*map(private, GOOGLE_FILES), unified_marker())


def mount(plan, secret, profile=None):
    if home := host_login_home(profile, secret):
        plan.env.update(host_login_env(home))
        return
    require(secret is not None, FAILURE, 403)
    allow(type(secret) is dict and secret.keys() == set(GOOGLE_FILES))
    for name, value in secret.items():
        plan.files[private(name)] = base64.b64decode(value, validate=True)
    if not secret[GOOGLE_FILES[1]]:
        plan.files[unified_marker()] = b""


class _Starting(Exception):
    """A single CLI status read may race with keyring initialization."""


async def prepare_host_dns(ctx, *, catalog=False):
    if not (isinstance(ctx.profile, NativeConnection) and ctx.profile.host_login):
        return
    routes = Routes(ctx)
    # Use the service that the next CLI will contact. The identity probe has
    # already prepared the token address when we get to the ACP directory.
    service = routes.catalog_service() if catalog else routes.token_service()
    async with asyncio.timeout(30):
        await prepare_mapped_dns(ctx, service)


async def status(ctx, secret):
    try:
        # Keep resolution outside the CLI's shorter HTTP timer.
        await prepare_host_dns(ctx)
        async with asyncio.timeout(30):
            for delay in (0, 0.25, 0.75):
                if delay:
                    await asyncio.sleep(delay)
                ctx.authorize()
                try:
                    return await _status_once(ctx, secret)
                except _Starting:
                    continue
            raise Fault(FAILURE, 403)
    except TimeoutError:
        raise Fault("NETWORK_TIMEOUT", 503) from None


async def _status_once(ctx, secret):
    plan = image(ctx.program)
    plan.merge_stderr = True
    plan.command += ["login", "--status"]
    mount(plan, secret, ctx.profile)
    if secret is not None:
        plan.outputs = outputs()
    routes = Routes(ctx)
    sandbox = Process(ctx.authorize, routes.network())
    try:
        child = await sandbox.start(plan)
        assert child.stdin and child.stdout
        child.stdin.close()
        output = await finish(child, routes)
        email = google_email(output)
        identity = account_id(email)
        require(
            not ctx.profile.identity or identity == ctx.profile.identity,
            FAILURE,
            403,
        )
        ctx.authorize()
        if secret is None:
            return identity, None, None
        return identity, masked(email), await credentials(ctx, sandbox)
    finally:
        await sandbox.close()


async def finish(child, routes):
    # Pipes can split even a short status line. Drain to EOF within the caller's deadline.
    output = bytearray()
    while chunk := await child.stdout.read(8192):
        output.extend(chunk)
        require(len(output) <= 8192, FAILURE, 503)
    status = await child.wait()
    routes.check_tokens()
    if status:
        # Never expose CLI diagnostics, which can contain account details.
        reason = output.lower()
        if b"invalid_grant" in reason or b"revoked" in reason:
            raise Fault(FAILURE, 403)
        if any(word in reason for word in (b"timeout", b"timed out", b"deadline exceeded")):
            raise Fault("NETWORK_TIMEOUT", 503)
        if b"not signed in" in reason:
            raise _Starting
        raise Fault("ANTIGRAVITY_UNAVAILABLE", 503)
    return bytes(output)


async def credentials(ctx, sandbox):
    # Only login and status may publish files. Never accept changes from a turn.
    files = await sandbox.collect()
    ctx.authorize()
    primary, marker, unified = outputs()
    require(
        files.get(primary)
        and set(files) <= {primary, marker, unified}
        and (marker in files or unified in files)
        and (unified not in files or files[unified] == files.get(marker, b"") == b""),
        FAILURE,
        403,
    )
    return {
        GOOGLE_FILES[0]: base64.b64encode(files[primary]).decode("ascii"),
        GOOGLE_FILES[1]: base64.b64encode(files.get(marker, b"")).decode("ascii"),
    }


async def select_plan(ctx, child):
    # Approved plans can already be selected by the provider. EOF alone
    # proves nothing: the caller checks a clean exit, the consumed PKCE
    # exchange, both credential files and the CLI identity in a fresh job.
    try:
        prompt = await child.stdout.readuntil(b"Enter plan number (")
    except asyncio.IncompleteReadError as exc:
        require(
            len(exc.partial) <= 8192 and b"Select a plan for" not in exc.partial,
            FAILURE,
            503,
        )
        return
    suffix = await child.stdout.readuntil(b"): ")
    require(
        len(prompt) <= 4096
        and b"Select a plan for" in prompt
        and suffix == b"1-1, or q to cancel): ",
        FAILURE,
        503,
    )
    ctx.authorize()
    child.stdin.write(b"1\n")
    await child.stdin.drain()


async def qualify(ctx, present, get_code):
    ctx.authorize()
    plan = image(ctx.program)
    plan.command += ["login", "--no-browser"]
    plan.outputs = outputs()
    plan.files[private("settings.json")] = encode(policy(False, False))
    routes = Routes(ctx)
    sandbox = Process(ctx.authorize, routes.network())
    try:
        async with asyncio.timeout(300):
            child = await sandbox.start(plan, timeout=300)
            assert child.stdout and child.stdin
            line = b""
            for _ in range(10):
                line = await child.stdout.readline()
                require(line and len(line) <= 8194, FAILURE, 503)
                if line.strip().startswith(b"https://"):
                    break
            url = line.strip().decode("ascii")
            routes.consent = Consent(url)
            present(url)
            code = routes.consent.complete(await get_code())
            ctx.authorize()
            child.stdin.write((code + "\n").encode("ascii"))
            await child.stdin.drain()
            await select_plan(ctx, child)
            child.stdin.close()
            await finish(child, routes)
            require(routes.consent.consumed, FAILURE, 503)
            secret = await credentials(ctx, sandbox)
    finally:
        await sandbox.close()
    return await status(ctx, secret)
