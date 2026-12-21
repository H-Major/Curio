"""One CLI device authorization. Preserve the real grants only in the parent."""

import asyncio
import hashlib
import re
import secrets
import time
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from db import require
from personal_connections.driver import Result
from personal_credentials.safe import decode, encode

from .. import egress
from ..egress import Forward, Local, Network, Service, allow
from .network import checked
from .runtime import OFFICIAL, manager, models

ISSUE = "/console/auth/device/code"
POLL = "/console/auth/device/token"
USER = "/console/api/user"
ORGS = "/console/api/orgs"
BEGIN = "integration/opencode/connect/oauth"
CLIENT = "opencode-cli"
JSON = {"content-type": "application/json"}
ERROR = "OPENCODE_AUTH"


def identifier(raw):
    allow(isinstance(raw, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,256}", raw))
    return raw


def identity(user, org):
    return hashlib.sha256(encode([identifier(user), identifier(org)])).hexdigest()


def _console(secret):
    """Read only native Console fields, including credentials from a v1 workspace."""
    require(isinstance(secret, dict) and secret.get("type") == "oauth", ERROR, 503)
    meta = secret.get("metadata") or {}
    require(
        isinstance(meta, dict)
        and meta.get("server")
        in (None, OFFICIAL + "/console", "https://console.opencode.ai")
        and not (secret.get("enterpriseUrl") or meta.get("enterpriseUrl"))
        and secret.get("methodID", "device") == "device"
        and type(secret.get("expires")) is int,
        ERROR,
        503,
    )
    user = secret.get("accountId", meta.get("accountID"))
    org = secret.get("orgID", meta.get("orgID"))
    require(
        user
        and org
        and meta.get("accountID", user) == user
        and meta.get("orgID", org) == org,
        ERROR,
        503,
    )
    return identity(user, org), {
        "type": "oauth",
        "access": checked(secret.get("access")),
        "expires": secret["expires"],
        "accountId": user,
        "orgID": org,
    }


def local_access(secret):
    subject, access = _console(secret)
    require(access["expires"] > time.time() * 1000, ERROR, 503)
    return subject, {**access, "local_access": True}


def verified(ctx, secret):
    subject, access = _console(secret)
    require(subject == ctx.profile.identity, ERROR, 503)
    if secret.get("local_access") is True:
        require(access["expires"] > time.time() * 1000, ERROR, 503)
        return {**access, "local_access": True}
    return {**access, "refresh": checked(secret.get("refresh"))}


async def allowance(ctx, secret):
    """Go reports used percentages. No inference, billing action or Key fallback."""
    service = Service(OFFICIAL, lambda _: Local(403, b""))
    headers = {
        "authorization": "Bearer " + checked(secret["access"]),
        "x-opencode-org-id": identifier(secret["orgID"]),
        "accept": "application/json",
    }
    async with egress.exchange(
        ctx, service, "GET", Forward("/zen/go/v1/usage", headers)
    ) as response:
        require(response.status_code == 200, ERROR, 503)
        data = decode(await egress.bounded(response))["usage"]
    result = {}
    for name in ("rolling", "weekly", "monthly"):
        value = data[name]
        reset = datetime.fromisoformat(value["resetsAt"])
        allow(reset.tzinfo and value["status"] in ("ok", "rate-limited"))
        used = value["percent"]
        allow(type(used) in (int, float) and 0 <= used <= 100)
        result[name] = {"percent": used, "resetsAt": int(reset.timestamp() * 1000)}
    return {"go": result}


async def report(ctx, secret, publish):
    ctx.authorize()
    try:
        async with asyncio.timeout(3):
            data = await allowance(ctx, secret)
    except Exception:  # noqa: BLE001 - optional telemetry must not expose upstream details
        # Missing or expired telemetry never supplies a synthetic balance.
        ctx.authorize()
        return
    ctx.authorize()
    publish(data)


def orgs(data):
    allow(isinstance(data, list) and 1 <= len(data) <= 256)
    result = [identifier(d["id"]) for d in data]
    allow(len(result) == len(set(result)))
    return result


def credentials(doc):
    lifetime = doc.get("expires_in", 0)
    allow(type(lifetime) is int and 0 < lifetime <= 366 * 24 * 3600)
    allow(doc.get("token_type", "Bearer").lower() == "bearer")
    return {
        "type": "oauth",
        "access": checked(doc["access_token"]),
        "refresh": checked(doc["refresh_token"]),
        "expires": int((time.time() + lifetime) * 1000),
    }


class Device:
    def __init__(self, ctx):
        self.ctx = ctx
        self.device = None
        self.code = None
        self.duration = 0
        self.public = None
        self.nonce = secrets.token_urlsafe(32)
        self.api = secrets.token_urlsafe(32)
        self.token = None
        self.user = None
        self.organizations = []
        self.org = None
        self.network = Network(ctx, {OFFICIAL: Service(OFFICIAL, self.check)})

    def begin(self, status, raw):
        allow(status == 200 and self.device is None)
        doc = decode(raw)
        self.device = checked(doc["device_code"])
        self.code = checked(doc["user_code"])
        allow(re.fullmatch(r"[A-Za-z0-9-]{4,32}", self.code))
        self.duration = doc["expires_in"]
        allow(type(self.duration) is int and 0 < self.duration < 86400)
        self.public = doc.get("verification_uri_complete") or doc["verification_uri"]
        parts = urlsplit(self.public)
        allow(
            parts.scheme == "https"
            and parts.netloc == "opencode.ai"
            and parts.path == "/authorize"
            and not parts.fragment
        )
        allow(
            not parts.query
            or parse_qs(parts.query, strict_parsing=True) == {"user_code": [self.code]}
        )
        doc["device_code"] = self.nonce
        return encode(doc)

    def receive(self, status, raw):
        doc = decode(raw)
        if status == 400:
            allow(
                doc.get("error")
                in (
                    "authorization_pending",
                    "slow_down",
                    "expired_token",
                    "access_denied",
                )
            )
            return encode({"error": doc["error"]})
        allow(status == 200 and not self.token)
        self.token = credentials(doc)
        if doc.get("org_id") is not None:
            self.org = identifier(doc["org_id"])
        return encode(
            {
                "access_token": self.api,
                "refresh_token": self.nonce,
                "token_type": "Bearer",
                "expires_in": doc["expires_in"],
                "org_id": self.org,
            }
        )

    def remember_user(self, status, raw):
        allow(status == 200)
        data = decode(raw)
        user = identifier(data["id"])
        allow(self.user in (None, user))
        self.user = user
        return encode(
            {"id": user, "email": "account@example.invalid", "name": "CurioTree"}
        )

    def remember_orgs(self, status, raw):
        allow(status == 200)
        values = orgs(decode(raw))
        allow(not self.organizations or self.organizations == values)
        # Never guess the billed organization from a list of memberships.
        allow(self.org in values if self.org else len(values) == 1)
        self.organizations = values
        return encode([{"id": k, "name": "Profile", "role": "member"} for k in values])

    def check(self, req):
        self.ctx.authorize()
        allow(not req.query and not self.ctx.profile.endpoint_id)
        if req.method == "POST":
            data = decode(req.body)
            if req.path == ISSUE:
                allow(
                    not self.device
                    and data == {"client_id": CLIENT, "supports_org_scope": True}
                )
                return Forward(ISSUE, JSON, encode(data), self.begin)
            allow(
                self.device
                and req.path == POLL
                and not self.token
                and data
                == {
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": self.nonce,
                    "client_id": CLIENT,
                }
            )
            return Forward(
                POLL, JSON, encode({**data, "device_code": self.device}), self.receive
            )
        allow(
            req.method == "GET"
            and self.token
            and req.headers.get("authorization") == "Bearer " + self.api
        )
        assert self.token
        headers = {"authorization": "Bearer " + self.token["access"]}
        if req.path in (USER, ORGS):
            return Forward(
                req.path,
                headers,
                transform=self.remember_user
                if req.path == USER
                else self.remember_orgs,
            )
        allow(
            req.path == "/console/api/v2/config"
            and req.headers.get("x-org-id") in self.organizations
        )
        allow(self.org in (None, req.headers["x-org-id"]))
        self.org = req.headers["x-org-id"]
        return Local(200, b"{}")


async def login(ctx, present, get_code):
    device = Device(ctx)
    async with manager(ctx, device.network) as api:
        attempt = await api.call(BEGIN, {"methodID": "device"}) or {}
        key = attempt.get("attemptID")
        require(
            device.code
            and attempt.get("mode") == "auto"
            and attempt.get("url") == device.public
            and attempt.get("instructions") == "Enter code: " + device.code
            and isinstance(key, str)
            and re.fullmatch("con_[a-zA-Z0-9]{8,96}", key),
            ERROR,
            503,
        )
        present(device.public, device.code, expires_in=min(300, device.duration))
        assert isinstance(key, str)
        while True:
            ctx.authorize()
            status = await api.call(BEGIN + "/" + key) or {}
            if status["status"] == "complete":
                break
            require(status["status"] in ("pending", "waiting"), ERROR, 503)
            await asyncio.sleep(1)
        org = device.org or (
            device.organizations[0] if len(device.organizations) == 1 else None
        )
        require(
            device.user and device.token and org in device.organizations, ERROR, 503
        )
        secret = {**(device.token or {}), "orgID": org, "accountId": device.user}
        return Result(
            identity=identity(device.user, org),
            secret=secret,
            models=await models(api, ctx),
        )


async def verify_identity(ctx, secret):
    allow(secret.get("type") == "oauth" and secret["expires"] > time.time() * 1000)
    service = Service(OFFICIAL, lambda _: Local(403, b""))
    headers = {"authorization": "Bearer " + checked(secret["access"])}

    async def fetch(path):
        ctx.authorize()
        async with egress.exchange(
            ctx, service, "GET", Forward(path, headers)
        ) as reply:
            require(reply.status_code == 200, ERROR, 503)
            result = decode(await egress.bounded(reply))
        ctx.authorize()
        return result

    user = identifier((await fetch(USER))["id"])
    current = orgs(await fetch(ORGS))
    require(user == secret["accountId"] and secret["orgID"] in current, ERROR, 503)
    return identity(user, secret["orgID"])


async def rotate(ctx, secret):
    ctx.authorize()
    expected = ctx.profile.identity
    secret = verified(ctx, secret)
    if secret.get("local_access") or secret["expires"] > time.time() * 1000 + 60000:
        return None
    request = Forward(
        POLL,
        JSON,
        encode(
            {
                "grant_type": "refresh_token",
                "client_id": CLIENT,
                "refresh_token": checked(secret["refresh"]),
            }
        ),
    )
    service = Service(OFFICIAL, lambda _: Local(403, b""))
    async with egress.exchange(ctx, service, "POST", request) as response:
        require(response.status_code == 200, ERROR, 503)
        doc = decode(await egress.bounded(response))
    ctx.authorize()
    require(doc.get("org_id") in (None, secret["orgID"]), ERROR, 503)
    updated = {
        **credentials(doc),
        "accountId": secret["accountId"],
        "orgID": secret["orgID"],
    }
    require(await verify_identity(ctx, updated) == expected, ERROR, 503)
    return Result(identity=expected, secret=updated)
