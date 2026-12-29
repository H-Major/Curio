"""Codex subscription authorization and CLI-owned credential rotation, never an ACP operation."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import re
import sys
from urllib.parse import parse_qs

from codex import FEATURES
from db import Fault, require
from personal_credentials.models import NativeConnection
from personal_credentials.safe import VaultError, decode, encode

from .. import egress
from ..egress import Forward, Network, Service, allow
from ..process import Process, image, target
from ..proxy_dns import Resolver

AUTH = "https://auth.openai.com"
CHAT = "https://chatgpt.com"
API = "https://api.openai.com"
CALLBACK = AUTH + "/deviceauth/callback"
DEVICE = AUTH + "/codex/device"
TOKEN = "/oauth/token"
CHECK = "/backend-api/wham/accounts/check"
ERROR = "LOGIN_REQUIRED"
RESOLVERS = {
    site: Resolver(site.removeprefix("https://")) for site in (AUTH, CHAT, API)
}
# Only the fixed, server-constructed subscription metadata GETs use this
# policy. No CLI request, user-supplied endpoint or token exchange can opt in.
METADATA = Service(
    CHAT,
    lambda _: egress.Local(403, b"{}"),
    resolver=Resolver(CHAT.removeprefix("https://"), prefer_encrypted=True),
)


def upstream(site, check):
    return Service(site, check, resolver=RESOLVERS.get(site))


def credential_path():
    return target().paths.private(".codex/auth.json")


def managed_mode(program):
    # ACP 2.14.1 modes are permission presets. Its default "agent" overrides
    # both the configured read-only sandbox and the client approval route.
    return "read-only" if program.acp_version in {"2.14.1", "2.17.0"} else None


def requires_managed_native_chat(profile: object) -> bool:
    # With the macOS desktop host login the unmanaged ACP can time out during
    # account routing. Reuse the qualified catalog path with the same grant.
    return (
        sys.platform == "darwin"
        and isinstance(profile, NativeConnection)
        and profile.purpose == "oauth"
    )


def plan_for(ctx, *, acp=False, search=False):
    ctx.authorize()
    plan = image(ctx.program, adapter=acp)
    plan.env["CODEX_HOME"] = target().paths.private(".codex")
    plan.env["CODEX_PATH"] = plan.cli
    cfg = {
        "cli_auth_credentials_store": "file",
        "sandbox_mode": "read-only",
        "approval_policy": "on-request",
        "project_doc_max_bytes": 0,
        "check_for_update_on_startup": False,
        "web_search": "live" if search else "disabled",
    }
    disabled = (*FEATURES, "code_mode", "code_mode_only", "code_mode_host")
    lines = (
        [k + "=" + encode(v).decode() for k, v in cfg.items()]
        + ["[features]"]
        + [k + "=false" for k in disabled]
    )
    plan.files[target().paths.private(".codex/config.toml")] = (
        "\n".join(lines) + "\n"
    ).encode()
    if acp:
        cfg["features"] = dict.fromkeys(disabled, False)
        if mode := managed_mode(ctx.program):
            plan.env["INITIAL_AGENT_MODE"] = mode
        plan.env["CODEX_CONFIG"] = encode(cfg).decode()
    else:
        plan.outputs = (credential_path(),)
    return plan


def required(data, key):
    value = data.get(key)
    require(
        isinstance(value, str) and re.fullmatch(r"[!-~]{1,16000}", value), ERROR, 403
    )
    return value


def identity(auth):
    require(
        isinstance(auth, dict)
        and not auth.get("OPENAI_API_KEY")
        and isinstance(auth.get("tokens"), dict),
        ERROR,
        403,
    )
    tokens = auth["tokens"]
    for k in ("id_token", "access_token"):
        required(tokens, k)
    if auth.get("local_access") is not True:
        required(tokens, "refresh_token")
    account = required(tokens, "account_id")
    return hashlib.sha256(account.encode()).hexdigest()


def verify(ctx, auth):
    if ctx.profile.purpose == "api_key":
        require(isinstance(auth, dict) and not auth.get("tokens"), ERROR, 403)
        required(auth, "OPENAI_API_KEY")
    else:
        require(
            ctx.profile.identity and identity(auth) == ctx.profile.identity, ERROR, 403
        )


def snapshot(auth) -> dict:
    # The trusted gateway supplies the actual key. ACP never receives a
    # credential that can rotate the account.
    if auth.get("OPENAI_API_KEY"):
        return {"OPENAI_API_KEY": "noncredential"}
    tokens = auth["tokens"]
    return {
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "last_refresh": auth.get("last_refresh"),
        "tokens": {
            "account_id": tokens["account_id"],
            "access_token": tokens["access_token"],
            "id_token": tokens["id_token"],
            "refresh_token": "",
        },
    }


def headers(auth):
    if auth.get("OPENAI_API_KEY"):
        return {"authorization": "Bearer " + required(auth, "OPENAI_API_KEY")}
    return {
        "authorization": "Bearer " + required(auth["tokens"], "access_token"),
        "chatgpt-account-id": required(auth["tokens"], "account_id"),
    }


def routing(auth, status, raw):
    """Only this account and the qualified origin. Never follow a workspace relocation."""
    allow(status == 200)
    seen = decode(raw)["accounts"]
    account = auth["tokens"]["account_id"]
    selected = [entry for entry in seen if entry["id"] == account]
    allow(len(selected) == 1)
    choice = selected[0]
    allow(
        choice["workspace_backend_origin"] in (CHAT, "NO_CONSTRAINT")
        and choice["account_routing_override"] == "NO_CONSTRAINT"
    )
    return encode(
        {
            "accounts": [
                {
                    "id": account,
                    "workspace_backend_origin": choice["workspace_backend_origin"],
                    "account_routing_override": "NO_CONSTRAINT",
                }
            ]
        }
    )


def check_account_request(req):
    allow(req.method == "GET" and req.path == CHECK and not req.query and not req.body)


async def verified_route(ctx, credentials):
    """Verify only this grant's fixed account before the CLI's short read deadline."""
    ctx.authorize()
    msg = Forward(CHECK, headers(credentials))
    async with egress.exchange(ctx, METADATA, "GET", msg) as response:
        require(response.status_code not in (401, 403), ERROR, 503)
        require(response.status_code == 200, "CODEX_UNREACHABLE", 503)
        raw = await egress.bounded(response)
        route = routing(credentials, response.status_code, raw)
    ctx.authorize()
    return route


def account_check(req, auth):
    check_account_request(req)
    return Forward(
        CHECK, headers(auth), transform=lambda status, raw: routing(auth, status, raw)
    )


def check_exchange(body, client, redirect, code, challenge, expected_verifier=None):
    fields = parse_qs(
        body.decode("ascii"),
        strict_parsing=True,
        keep_blank_values=True,
        max_num_fields=5,
    )
    verifier = fields.get("code_verifier", [""])[0]
    allow(re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier))
    digest = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .decode()
        .rstrip("=")
    )
    allow(
        (expected_verifier is None or hmac.compare_digest(verifier, expected_verifier))
        and hmac.compare_digest(digest, challenge)
        and fields
        == {
            "code": [code],
            "code_verifier": [verifier],
            "grant_type": ["authorization_code"],
            "redirect_uri": [redirect],
            "client_id": [client],
        }
    )


class Grant:
    def __init__(self, present=None, auth=None):
        self.present = present
        self.auth = auth
        self.started = self.consumed = False
        self.region_blocked = False
        self.client = self.pending = self.approved = self.issued = None

    def user(self, status, raw):
        # Only the pinned device issuer can set this flag. The sandbox still
        # receives the same generic refusal, never the provider's error body.
        if status == 403 and len(raw) <= 16384:
            try:
                body = decode(raw)
            except (ValueError, VaultError, RecursionError):
                body = None
            if isinstance(body, dict) and isinstance(error := body.get("error"), dict):
                self.region_blocked = (
                    error.get("code") == "unsupported_country_region_territory"
                )
        allow(status == 200)
        result = decode(raw)
        device = required(result, "device_auth_id")
        code = required(result, "user_code")
        allow(re.fullmatch(r"[A-Za-z0-9-]{4,32}", code))
        self.pending = {"device_auth_id": device, "user_code": code}
        expires = min(300, int(result.get("expires_in", 300)))
        allow(expires > 0)
        if self.present is None:
            raise Fault(ERROR, 403)
        self.present(DEVICE, code, expires)
        return raw

    def poll(self, status, raw):
        if status == 200:
            self.pending = None
            self.approved = decode(raw)
        else:
            allow(status in (403, 404))
        return raw

    def issued_tokens(self, status, raw):
        allow(status == 200)
        self.issued = decode(raw)
        required(self.issued, "access_token")
        return raw

    def dispatch(self, r):
        allow(
            r.method == "POST"
            and not r.query
            and not self.consumed
            and len(r.body) <= 32768
        )
        kind = "application/json"
        if self.auth:
            data = decode(r.body)
            allow(
                r.path == TOKEN
                and data["grant_type"] == "refresh_token"
                and set(data)
                <= {"refresh_token", "client_id", "grant_type", "refresh_reason"}
                and hmac.compare_digest(
                    data["refresh_token"], self.auth["tokens"]["refresh_token"]
                )
            )
            self.consumed = True
            transform = self.issued_tokens
        elif r.path == "/api/accounts/deviceauth/usercode":
            data = decode(r.body)
            allow(not self.started and set(data) == {"client_id"})
            self.client = required(data, "client_id")
            self.started = True
            transform = self.user
        elif r.path == "/api/accounts/deviceauth/token":
            allow(self.pending and self.pending == decode(r.body))
            transform = self.poll
        else:
            allow(r.path == TOKEN and self.approved)
            kind = "application/x-www-form-urlencoded"
            if self.approved is None:
                raise Fault(ERROR, 403)
            check_exchange(
                r.body,
                self.client,
                CALLBACK,
                self.approved["authorization_code"],
                self.approved["code_challenge"],
                required(self.approved, "code_verifier"),
            )
            self.consumed = True
            self.approved = None
            transform = self.issued_tokens
        return Forward(r.path, {"content-type": kind}, r.body, transform)

    def check(self, auth):
        account = identity(auth)
        require(self.consumed and self.issued, ERROR, 403)
        if not self.issued:
            raise Fault(ERROR, 403)
        for key in ("refresh_token", "access_token", "id_token"):
            # Partial refresh responses may leave unchanged fields intact.
            # Never publish a credential added by a subprocess itself.
            source = (
                self.issued
                if key in self.issued
                else (self.auth or {}).get("tokens", {})
            )
            require(
                hmac.compare_digest(auth["tokens"][key], required(source, key)),
                ERROR,
                403,
            )
        if self.auth:
            require(identity(self.auth) == account, ERROR, 403)
        return account


async def device(ctx, present):
    plan = plan_for(ctx)
    plan.command += ["login", "--device-auth"]
    step = Grant(present)
    network = Network(ctx, {AUTH: upstream(AUTH, step.dispatch)})
    process = Process(ctx.authorize, network)
    try:
        async with asyncio.timeout(300):
            child = await process.start(plan, timeout=300)
            assert child.stdout and child.stdin
            child.stdin.close()
            # Only the signed-in provider's device response can reach the UI.
            total = 0
            while data := await child.stdout.read(4096):
                total += len(data)
                require(total <= 65536, ERROR, 503)
            status = await child.wait()
            require(not step.region_blocked, "UNSUPPORTED_REGION", 403)
            if status and network.proxy_failed:
                raise Fault("PROXY_UNAVAILABLE", 503)
            require(status == 0, ERROR, 503)
            files = await process.collect()
            ctx.authorize()
            auth = decode(files[credential_path()])
            return step.check(auth), auth
    finally:
        await process.close()


async def account_request(ctx, child, method, params):
    assert child.stdout and child.stdin
    for i, (action, payload) in enumerate(
        [
            ("initialize", {"clientInfo": {"name": "curio", "version": "1"}}),
            (method, params),
        ]
    ):
        ctx.authorize()
        child.stdin.write(
            encode({"id": i, "method": action, "params": payload}) + b"\n"
        )
        await child.stdin.drain()
        for _ in range(64):
            line = await child.stdout.readline()
            require(line and len(line) <= 1024**2, ERROR, 503)
            answer = decode(line)
            if answer.get("id") == i:
                require("error" not in answer, ERROR, 403)
                if i:
                    return answer["result"]
                break
        else:
            raise Fault(ERROR, 503)
    raise Fault(ERROR, 503)


async def read_auth(process):
    files = await process.read_files()
    return decode(files[credential_path()])


async def refresh(ctx, auth):
    verify(ctx, auth)
    if ctx.timing:
        ctx.timing.check_stage = "refresh"
    plan = plan_for(ctx)
    plan.files[credential_path()] = encode(auth)
    plan.command += ["app-server"]
    step = Grant(auth=auth)

    def check(r):
        active = auth
        if step.issued:
            active = {
                "tokens": {
                    **auth["tokens"],
                    "access_token": step.issued["access_token"],
                }
            }
        return account_check(r, active)

    network = Network(
        ctx, {AUTH: upstream(AUTH, step.dispatch), CHAT: upstream(CHAT, check)}
    )
    process = Process(ctx.authorize, network)
    try:
        child = await process.start(plan, timeout=12)
        result = await account_request(
            ctx, child, "account/read", {"refreshToken": True}
        )
        require(result["account"]["type"] == "chatgpt", ERROR, 403)
        updated = await read_auth(process)
        ctx.authorize()
        step.check(updated)
        return updated
    except Fault as exc:
        if exc.code == ERROR and network.proxy_failed:
            raise Fault("PROXY_UNAVAILABLE", 503) from None
        raise
    finally:
        await process.close()
