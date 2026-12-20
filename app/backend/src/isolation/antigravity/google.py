"""Native OAuth qualification, deliberately closed to accounts until ACP isolation passes.

The login and status commands see only an empty private HOME or the files from
this operation. The directory worker has no model or prompt egress. In
particular, a successful sign-in is never treated as execution qualification.
"""

import asyncio
import base64
import hashlib
import hmac
import re
from urllib.parse import parse_qs, urlsplit

from antigravity_cli.profiles import account_id, masked
from antigravity_cli.runtime import GOOGLE_FILES, google_email, policy
from db import require
from personal_connections.profiles import validate_link
from personal_credentials.safe import decode, encode

from ..egress import Forward, Network, Service, allow
from ..process import HOME, Process, image

TOKEN = "https://oauth2.googleapis.com"
INFO = "https://www.googleapis.com"
CATALOG = "https://daily-cloudcode-pa.googleapis.com"
REDIRECT = "https://antigravity.google/oauth-callback"
ROOT = HOME + "/.gemini/antigravity-cli/"
FILES = tuple(ROOT + name for name in GOOGLE_FILES)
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


def unique(data):
    values = parse_qs(
        data, keep_blank_values=True, max_num_fields=16, strict_parsing=True
    )
    allow(all(len(item) == 1 and item[0] for item in values.values()))
    return {name: item[0] for name, item in values.items()}


class Consent:
    def __init__(self, url):
        validate_link("antigravity", url, None)
        auth = unique(urlsplit(url).query)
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
            auth["response_type"] == "code"
            and auth["access_type"] == "offline"
            and auth["scope"] == FLEXIBLE
            and re.fullmatch(
                r"[a-zA-Z0-9.-]+\.apps\.googleusercontent\.com", auth["client_id"]
            )
            and re.fullmatch(r"[a-zA-Z0-9_-]{22,128}", auth["state"])
        )
        self.scope = auth["scope"]
        self.client = auth["client_id"]
        self.challenge = auth["code_challenge"]
        self.state = auth["state"]
        self.code = None
        self.consumed = False

    def complete(self, response):
        allow(
            self.state
            and re.fullmatch(r"[!-~]{1,8192}", response)
            and "#" not in response
        )
        base, _, fields = response.partition("?")
        allow(base == REDIRECT)
        data = unique(fields)
        allow(
            set(data) <= {"state", "code", "scope", "authuser", "prompt", "iss", "hd"}
            and data.get("iss", "https://accounts.google.com")
            == "https://accounts.google.com"
            and hmac.compare_digest(data["state"], self.state or "")
            and re.fullmatch(r"[A-Za-z0-9./_~+-]{1,4096}", data["code"])
        )
        self.state = None
        self.code = data["code"]
        return self.code

    def consume(self, fields):
        allow(
            not self.consumed
            and self.code
            and fields["redirect_uri"] == REDIRECT
            and fields["client_id"] == self.client
            and (
                "scope" not in fields
                or (self.scope == FLEXIBLE and fields["scope"] == USER)
            )
            and hmac.compare_digest(fields["code"], self.code)
        )
        proof = (
            base64.urlsafe_b64encode(
                hashlib.sha256(fields["code_verifier"].encode("ascii")).digest()
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        allow(hmac.compare_digest(self.challenge, proof))
        self.consumed = True
        self.code = None


class Routes:
    def __init__(self, ctx):
        self.ctx = ctx
        self.consent: Consent | None = None

    def token(self, r):
        allow(r.path == "/token" and r.method == "POST" and not r.query)
        data = unique(r.body.decode("ascii"))
        base = {"client_id", "client_secret", "grant_type"}
        if data["grant_type"] == "authorization_code":
            fields = base | {"code", "code_verifier", "redirect_uri"}
            if self.ctx.program.version == "1.6.0":
                fields.add("scope")
            allow(set(data) == fields and self.consent)
            if self.consent:
                self.consent.consume(data)
        else:
            scopes = {CLOUD, AICODE}
            if self.ctx.program.version == "1.6.0":
                scopes.add(PROFILE)
            allow(
                data["grant_type"] == "refresh_token"
                and set(data) == base | {"refresh_token", "scope"}
                and data["scope"] in scopes
            )
        return Forward(
            r.path, {"content-type": "application/x-www-form-urlencoded"}, r.body
        )

    def userinfo(self, r):
        allow(
            r.path == "/oauth2/v2/userinfo"
            and r.method == "GET"
            and not r.query
            and not r.body
        )
        return Forward(r.path, {"authorization": r.headers["authorization"]})

    def directory(self, r):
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
        headers = {
            "authorization": r.headers["authorization"],
            "content-type": "application/json",
        }
        if "x-aicode-account-track" in r.headers:
            headers["x-aicode-account-track"] = r.headers["x-aicode-account-track"]
        return Forward(r.path, headers, r.body)

    def network(self):
        return Network(
            self.ctx,
            {
                TOKEN: Service(TOKEN, self.token),
                INFO: Service(INFO, self.userinfo),
                CATALOG: Service(CATALOG, self.directory),
            },
        )


def mount(plan, secret: dict[str, str]):
    allow(type(secret) is dict and secret and secret.keys() <= set(GOOGLE_FILES))
    for name, value in secret.items():
        plan.files[ROOT + name] = base64.b64decode(value, validate=True)


async def status(ctx, secret):
    plan = image(ctx.program)
    plan.command += ["login", "--status"]
    mount(plan, secret)
    output = await Process(ctx.authorize, Routes(ctx).network()).output(plan)
    email = google_email(output)
    return account_id(email), masked(email)


async def qualify(ctx, present, get_code):
    ctx.authorize()
    plan = image(ctx.program)
    plan.command += ["login", "--no-browser"]
    plan.outputs = FILES
    plan.files[ROOT + "settings.json"] = encode(policy(False, False))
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
            # The UI allows only an existing single plan. Never choose among
            # plans, create a subscription or acknowledge a changed prompt.
            prompt = await child.stdout.readuntil(b"Enter plan number (")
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
            child.stdin.close()
            remaining = await child.stdout.read(8193)
            require(
                len(remaining) <= 8192
                and await child.wait() == 0
                and routes.consent.consumed,
                FAILURE,
                503,
            )
            if control := getattr(sandbox, "control", None):
                await control
            ctx.authorize()
            secret = {name: sandbox.outputs[ROOT + name] for name in GOOGLE_FILES}
    finally:
        await sandbox.close()
    encoded = {
        name: base64.b64encode(value).decode("ascii") for name, value in secret.items()
    }
    identity, label = await status(ctx, encoded)
    return identity, label, encoded
