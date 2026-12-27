"""Offline authorization and egress contracts. No process, account or network needed."""

import asyncio
import base64
import errno
import hashlib
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from db import Fault, uid
from identity.security import token
from isolation import codex, egress, proxy, proxy_dns
from isolation.codex import authorization as auth
from isolation.codex import browser, quota
from isolation.codex.transport import OAUTH_PATH, USAGE, Channel
from isolation.egress import Request
from personal_connections import Operation
from personal_connections.profiles import validate_link
from personal_credentials import Connection
from personal_credentials.safe import decode, encode


def credentials():
    return {
        "tokens": {
            "account_id": uid(),
            "access_token": token(),
            "refresh_token": token(),
            "id_token": token(),
        }
    }


def post(path, data):
    return Request(
        "POST", path, "", {}, data if isinstance(data, bytes) else encode(data)
    )


def test_browser_grant_is_local_only_fixed_and_single_use():
    grant = browser.BrowserGrant()
    grant.code = token()
    verifier = token()
    grant.challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    params = browser.PARAMS | {"state": token(), "code_challenge": grant.challenge}
    base = auth.AUTH + "/oauth/authorize?"
    url = base + urlencode(params)
    validate_link("codex", url, None, browser=True)
    with pytest.raises(Fault):
        validate_link("codex", url, None)
    for bad in (
        url + "&state=" + token(),
        url + "&code=" + token(),
        url.replace("auth.openai.com", "auth.openai.com@other.invalid"),
        base + urlencode(params | {"code_challenge_method": "plain"}),
        base + urlencode(params | {"redirect_uri": auth.CALLBACK}),
        base + urlencode(params | {"client_id": token()}),
        base + urlencode(params | {"scope": "openid"}),
        base + urlencode(params | {"state": ""}),
    ):
        with pytest.raises(Fault):
            validate_link("codex", bad, None, browser=True)
    fields = {
        "client_id": params["client_id"],
        "redirect_uri": params["redirect_uri"],
        "code_verifier": verifier,
        "code": grant.code,
        "grant_type": "authorization_code",
    }
    for key in fields:
        with pytest.raises(Fault):
            grant.dispatch(
                post(auth.TOKEN, urlencode(fields | {key: token()}).encode())
            )
    good = post(auth.TOKEN, urlencode(fields).encode())
    assert grant.dispatch(good).transform
    with pytest.raises(Fault):
        grant.dispatch(good)
    with pytest.raises(Fault):
        grant.dispatch(post("/api/accounts/deviceauth/usercode", {}))


@pytest.mark.parametrize(
    "case", ["accepted", "other_account", "revoked", "invalid_claims"]
)
async def test_native_browser_uses_one_callback_and_checks_account(monkeypatch, case):
    from check_isolated_codex import sample_identity

    original = credentials()
    account = original["tokens"].pop("account_id")
    if case != "invalid_claims":
        original["tokens"]["id_token"] = sample_identity(account)
    calls = []
    fields = {}
    code = token()

    def authorize():
        if case == "revoked" and calls:
            raise Fault("PERMISSION_DENIED", 403)

    def present(url, manual, timeout):
        assert manual is None and timeout == 300
        validate_link("codex", url, None, browser=True)
        fields.update(parse_qs(urlsplit(url).query))

    async def wait(state):
        assert fields["state"] == [state]
        return code

    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        ctx.authorize()
        calls.append((service.upstream, method, msg.path))
        if method == "POST":
            assert calls == [(auth.AUTH, "POST", auth.TOKEN)]
            auth.check_exchange(
                msg.body,
                browser.PARAMS["client_id"],
                browser.PARAMS["redirect_uri"],
                code,
                fields["code_challenge"][0],
            )
            yield httpx.Response(200, json=original["tokens"])
            return
        assert calls[1:] == [(auth.CHAT, "GET", auth.CHECK)]
        assert msg.headers == auth.headers(
            {"tokens": original["tokens"] | {"account_id": account}}
        )
        record = {
            "id": uid() if case == "other_account" else account,
            "account_routing_override": "NO_CONSTRAINT",
            "workspace_backend_origin": auth.CHAT,
        }
        yield httpx.Response(200, json={"accounts": [record]})

    monkeypatch.setattr(egress, "exchange", exchange)
    ctx = SimpleNamespace(authorize=authorize, harness_id="codex")
    result = browser.authorize(ctx, present, SimpleNamespace(wait=wait))
    if case == "accepted":
        identity, data = await result
        assert data["tokens"] == original["tokens"] | {"account_id": account}
        assert auth.identity(data) == identity
    else:
        with pytest.raises(Fault):
            await result
    assert len(calls) == (2 if case in {"accepted", "other_account"} else 1)


def test_small_clock_step_only_changes_scheduling_before_live_catalog_check(
    monkeypatch,
):
    now = datetime(2026, 1, 1, tzinfo=UTC)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("datetime.datetime", Frozen)
    for seconds in (-1, 0, 5, 10, 11, -86400):
        secret = {"last_refresh": (now + timedelta(seconds=seconds)).isoformat()}
        assert codex.refresh_due(secret) == (seconds > 0 or seconds <= -86400)
        assert codex.refresh_due(secret, before_catalog=True) == (
            seconds > 10 or seconds <= -86400
        )


@pytest.mark.parametrize(
    "method, failure, code, renewals, reads",
    [
        ("oauth", 401, "LOGIN_REQUIRED", 1, 2),
        ("clock_step", 401, "LOGIN_REQUIRED", 1, 2),
        ("clock_step", 403, "LOGIN_REQUIRED", 0, 1),
        ("stale", 401, "LOGIN_REQUIRED", 1, 1),
        ("local", 401, "LOGIN_REQUIRED", 0, 1),
        ("api_key", 401, "LOGIN_REQUIRED", 0, 1),
        ("oauth", 403, "LOGIN_REQUIRED", 0, 1),
        ("oauth", 503, "MODEL_UNAVAILABLE", 0, 1),
        ("oauth", 200, "MODEL_UNAVAILABLE", 0, 1),
        ("oauth", proxy.ProxyError(), "PROXY_UNAVAILABLE", 0, 1),
        ("oauth", proxy_dns.ResolutionError(), "CODEX_DNS_FAILED", 0, 1),
        ("oauth", TimeoutError(), "CONNECTION_CHECK_TIMEOUT", 0, 1),
        ("oauth", OSError(), "CODEX_UNREACHABLE", 0, 1),
    ],
)
async def test_inspection_errors_do_not_replay_or_expose_credentials(
    monkeypatch, method, failure, code, renewals, reads
):
    key = method == "api_key"
    secret: dict = {"OPENAI_API_KEY": token()} if key else credentials()
    if method in {"oauth", "clock_step"}:
        shift = timedelta(seconds=5 if method == "clock_step" else 0)
        secret["last_refresh"] = (datetime.now(UTC) + shift).isoformat()
    elif method == "local":
        secret["local_access"] = True
        secret["tokens"]["refresh_token"] = ""
    item = Connection(
        connection_id=uid(),
        credential_ref=uid(),
        alias="tester",
        kind="codex",
        provider="openai",
        purpose="api_key" if key else "oauth",
        identity=None if key else auth.identity(secret),
    )
    program = SimpleNamespace(version="0.179.0")
    ctx = Operation(uid(), "codex", program, item, item, False, lambda: None)
    attempts, issued = [], []
    marker = token()

    async def refresh(current, old):
        assert current == ctx and old is secret
        issued.append({**old, "tokens": {**old["tokens"], "access_token": token()}})
        return issued[-1]

    @asynccontextmanager
    async def exchange(current, service, verb, msg):
        assert current == ctx and verb == "GET" and "models" in msg.path
        assert service.upstream == (auth.API if key else auth.CHAT)
        assert msg.headers == auth.headers(issued[-1] if issued else secret)
        attempts.append(True)
        if isinstance(failure, Exception):
            raise failure
        yield httpx.Response(failure, content=marker)

    monkeypatch.setattr(codex, "supports", lambda *_: True)
    monkeypatch.setattr(egress, "exchange", exchange)
    monkeypatch.setattr(auth, "refresh", refresh)
    with pytest.raises(Fault) as exc:
        await codex.inspect(ctx, secret)
    assert exc.value.code == code and exc.value.status == 503
    assert len(attempts) == reads and len(issued) == renewals
    assert marker not in str(exc.value) and marker not in repr(exc.value)


@pytest.mark.parametrize("failure", ["expired", "revoked", "cancelled"])
async def test_concurrent_catalog_drains_account_read_before_return(
    monkeypatch, failure
):
    started, closed = asyncio.Event(), asyncio.Event()
    secret = credentials()
    active = True

    def authorize():
        if not active:
            raise Fault("PERMISSION_DENIED", 403)

    ctx = SimpleNamespace(
        profile=SimpleNamespace(purpose="oauth"),
        program=SimpleNamespace(version="0.179.0"),
        authorize=authorize,
        timing=object(),
    )

    @asynccontextmanager
    async def exchange(current, service, method, message):
        nonlocal active
        assert current is ctx and service.upstream == auth.CHAT and method == "GET"
        assert message.headers == auth.headers(secret)
        if message.path == auth.CHECK:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()
        assert "models" in message.path
        await started.wait()
        if failure == "revoked":
            active = False
            yield httpx.Response(200, json={"models": [{"slug": "model"}]})
        elif failure == "cancelled":
            await asyncio.Event().wait()
        else:
            yield httpx.Response(401)

    monkeypatch.setattr(egress, "exchange", exchange)
    async with asyncio.timeout(2):
        task = asyncio.create_task(codex.catalog_sources(ctx, secret))
        await started.wait()
        if failure == "cancelled":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(Fault) as exc:
                await task
            expected = "LOGIN_REQUIRED" if failure == "expired" else "PERMISSION_DENIED"
            assert exc.value.code == expected
        assert closed.is_set()


async def test_login_maps_proxy_failure_after_callback(monkeypatch):
    async def fail(*_args):
        raise proxy.ProxyError

    monkeypatch.setattr(codex, "supports_login", lambda _: True)
    monkeypatch.setattr(browser, "login", fail)
    ctx = SimpleNamespace(program=None, profile=SimpleNamespace(purpose="oauth"))
    with pytest.raises(Fault, match="PROXY_UNAVAILABLE"):
        await codex.login(ctx, None, None)


async def test_browser_preference_fallback_only_for_busy_port(monkeypatch):
    ctx = SimpleNamespace(remote=False, prefer_browser=True, authorize=lambda: None)
    calls = []

    async def device(op, present):
        calls.append("device")

    async def bind(self, port):
        calls.append(port)
        raise OSError(errno.EACCES, "denied")

    monkeypatch.setattr(auth, "device", device)
    with monkeypatch.context() as protected:
        protected.setattr(browser.Callback, "bind", bind)
        with pytest.raises(OSError):
            await browser.login(ctx, None)
        ctx.remote = True
        await browser.login(ctx, None)
        assert calls == [1455, "device"]

    ctx.remote = False
    async with await asyncio.start_server(
        lambda *_: pytest.fail("no connection"), "127.0.0.1", 0
    ) as busy:
        port = busy.sockets[0].getsockname()[1]
        monkeypatch.setattr(browser, "PORT", port)
        await browser.login(ctx, None)
        assert calls == [1455, "device", "device"] and busy.is_serving()


@pytest.mark.parametrize(
    ("status", "body", "blocked"),
    [
        (403, {"error": {"code": "unsupported_country_region_territory"}}, True),
        (403, {"error": {"message": "unsupported_country_region_territory"}}, False),
        (403, {"error": {"code": "access_denied"}}, False),
        (403, b"not JSON", False),
        (429, {"error": {"code": "unsupported_country_region_territory"}}, False),
    ],
)
def test_only_explicit_device_region_refusal_is_identified(status, body, blocked):
    grant = auth.Grant(lambda *_: pytest.fail("no device grant"))
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        grant.user(status, body if isinstance(body, bytes) else encode(body))
    assert grant.region_blocked is blocked
    assert grant.pending is None


def test_private_device_pkce_requires_same_authorization_and_redirect():
    shown = []
    grant = auth.Grant(lambda *args: shown.append(args))
    initial = post("/api/accounts/deviceauth/usercode", {"client_id": "client"})
    approved = grant.dispatch(initial)
    assert approved.transform
    with pytest.raises(Fault):
        approved.transform(
            200, encode({"device_auth_id": token(), "user_code": "not/a/code"})
        )
    with pytest.raises(Fault):
        grant.dispatch(initial)
    data = {"device_auth_id": token(), "user_code": "ABCD-1234"}
    approved.transform(200, encode(data | {"expires_in": 600}))
    assert shown == [(auth.DEVICE, data["user_code"], 300)]
    path = "/api/accounts/deviceauth/token"
    with pytest.raises(Fault):
        grant.dispatch(post(path, data | {"device_auth_id": token()}))
    poll = grant.dispatch(post(path, data))
    assert poll.transform
    verifier = token()
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    code = token()
    poll.transform(
        200,
        encode(
            {
                "code_verifier": verifier,
                "code_challenge": challenge,
                "authorization_code": code,
            }
        ),
    )
    with pytest.raises(Fault):
        grant.dispatch(post(path, data))
    fields = {
        "client_id": "client",
        "code": code,
        "code_verifier": verifier,
        "redirect_uri": auth.CALLBACK,
        "grant_type": "authorization_code",
    }
    for key in ("code", "code_verifier", "client_id", "redirect_uri"):
        with pytest.raises(Fault):
            grant.dispatch(
                post(auth.TOKEN, urlencode(fields | {key: token()}).encode())
            )
    good = post(auth.TOKEN, urlencode(fields).encode())
    exchange = grant.dispatch(good)
    assert exchange.transform
    issued = credentials()
    exchange.transform(200, encode(issued["tokens"]))
    assert grant.check(issued) == auth.identity(issued)
    with pytest.raises(Fault):
        grant.dispatch(good)
    with pytest.raises(Fault):
        grant.check(credentials())


def test_snapshot_and_refresh_cannot_reuse_or_switch_external_account():
    old = credentials()
    assert old["tokens"]["refresh_token"].encode() not in encode(auth.snapshot(old))
    key = token()
    assert key.encode() not in encode(auth.snapshot({"OPENAI_API_KEY": key}))
    grant = auth.Grant(auth=old)
    form = {
        "grant_type": "refresh_token",
        "refresh_token": old["tokens"]["refresh_token"],
    }
    with pytest.raises(Fault):
        grant.dispatch(post(auth.TOKEN, form | {"refresh_token": token()}))
    refresh = grant.dispatch(post(auth.TOKEN, form))
    other = credentials()
    assert refresh.transform
    refresh.transform(200, encode(other["tokens"]))
    with pytest.raises(Fault):
        grant.check(other)
    with pytest.raises(Fault):
        grant.dispatch(post(auth.TOKEN, form))


def test_account_routing_and_quota_never_use_another_workspace():
    original = credentials()
    selected = {
        "id": original["tokens"]["account_id"],
        "account_routing_override": "NO_CONSTRAINT",
        "workspace_backend_origin": auth.CHAT,
    }
    alternate = selected | {"id": uid()}
    raw = auth.routing(original, 200, encode({"accounts": [selected, alternate]}))
    assert decode(raw) == {"accounts": [selected]}
    for records in (
        [alternate],
        [selected, selected],
        [selected | {"workspace_backend_origin": "https://other.invalid"}],
    ):
        with pytest.raises(Fault):
            auth.routing(original, 200, encode({"accounts": records}))
    channel = Channel(
        SimpleNamespace(
            profile=SimpleNamespace(purpose="oauth"), authorize=lambda: None
        ),
        original,
        SimpleNamespace(quota=list.append),
    )
    req = Request("GET", USAGE, "", {}, b"")
    allowed = channel.dispatch(req)
    assert allowed.transform
    with pytest.raises(Fault):
        allowed.transform(200, encode({"account_id": alternate["id"]}))
    with pytest.raises(Fault):
        channel.dispatch(req)
    assert channel.usage_state is None


def test_readonly_transport_suppresses_native_tools_telemetry_and_replay():
    ctx = SimpleNamespace(
        profile=SimpleNamespace(purpose="oauth"), authorize=lambda: None
    )
    turn = SimpleNamespace(
        model=SimpleNamespace(id="model"),
        reader=None,
        search=False,
        effort=None,
        images=None,
        prompt=token(),
    )
    original = credentials()
    channel = Channel(ctx, original, turn)
    body = {
        "model": "model",
        "store": False,
        "stream": True,
        "input": [
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": turn.prompt}],
            }
        ],
        "tools": [
            {"type": "web_search"},
            {"type": "shell"},
            {"type": "function", "name": "run"},
        ],
        "client_metadata": {"device": "fake"},
        "prompt_cache_key": "foreign",
    }
    request = post(OAUTH_PATH, body)
    with pytest.raises(Fault):
        channel.dispatch(request)
    channel.ready = True
    for wrong in (
        {"model": "other"},
        {"input": [{"type": "function_call", "name": "shell"}]},
        {"store": True},
        {"tools_disabled": False},
        {
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "automatic helper"}],
                }
            ]
        },
    ):
        with pytest.raises(Fault):
            channel.dispatch(post(OAUTH_PATH, body | wrong))
    sent = channel.dispatch(request)
    assert sent.headers["authorization"] == auth.headers(original)["authorization"]
    assert not (
        {"client_metadata", "prompt_cache_key", "tools"} & set(decode(sent.body))
    )
    with pytest.raises(Fault):
        channel.dispatch(request)


def test_partial_refresh_requires_unchanged_private_fields():
    original = credentials()
    before = original["tokens"]
    grant = auth.Grant(auth=original)
    step = grant.dispatch(
        post(
            auth.TOKEN,
            {"grant_type": "refresh_token", "refresh_token": before["refresh_token"]},
        )
    )
    assert step.transform
    delta = {"access_token": token()}
    step.transform(200, encode(delta))
    assert grant.check({"tokens": before | delta}) == auth.identity(original)
    for k in ("refresh_token", "id_token", "account_id"):
        with pytest.raises(Fault):
            grant.check({"tokens": before | delta | {k: token()}})


def test_quota_transport_no_replay_no_turn_and_strips_private_fields():
    secret = credentials()
    selected = secret["tokens"]["account_id"]
    ctx = SimpleNamespace(
        profile=SimpleNamespace(purpose="oauth"), authorize=lambda: None
    )
    wire = Channel(ctx, secret, None, reporting=True)
    status = Request("GET", USAGE, "", {}, b"")
    check = Request("GET", auth.CHECK, "", {}, b"")
    for bad in (
        status,
        post(auth.TOKEN, {}),
        post(OAUTH_PATH, {}),
        replace(check, query="user=other"),
    ):
        with pytest.raises(Fault):
            wire.dispatch(bad)
    route = wire.dispatch(check)
    assert route.transform and route.headers == auth.headers(secret)
    route.transform(
        200,
        encode(
            {
                "accounts": [
                    {
                        "id": selected,
                        "workspace_backend_origin": auth.CHAT,
                        "account_routing_override": "NO_CONSTRAINT",
                    }
                ]
            }
        ),
    )
    for bad in (
        check,
        replace(status, method="POST"),
        replace(status, body=b"x"),
        replace(status, query="other=1"),
    ):
        with pytest.raises(Fault):
            wire.dispatch(bad)
    message = wire.dispatch(
        replace(status, headers={"authorization": token(), "chatgpt-account-id": uid()})
    )
    assert message.transform and message.headers == auth.headers(secret)
    with pytest.raises(Fault):
        wire.dispatch(status)
    window = {
        "limit_window_seconds": 18000,
        "used_percent": 100,
        "reset_after_seconds": 300,
        "reset_at": int(time.time()) + 300,
    }
    rate = {"allowed": False, "limit_reached": True, "primary_window": window}
    payload = {
        "plan_type": "plus",
        "account_id": selected,
        "rate_limit": rate,
        "email": token(),
        "credits": {"balance": 99},
    }
    for invalid in (
        payload | {"account_id": uid()},
        payload | {"rate_limit": rate | {"secondary_window": window}},
        payload | {"rate_limit": rate | {"allowed": True}},
        payload | {"rate_limit": rate | {"limit_reached": 1}},
    ):
        with pytest.raises(Fault):
            message.transform(200, encode(invalid))
    for invalid_window in (
        {"used_percent": True},
        {"used_percent": -1},
        {"reset_at": 0},
        {"reset_at": int(time.time()) + 9999999},
        {"limit_window_seconds": 0},
        {"reset_after_seconds": -1},
    ):
        with pytest.raises(Fault):
            message.transform(
                200,
                encode(
                    payload
                    | {"rate_limit": rate | {"primary_window": window | invalid_window}}
                ),
            )
    assert wire.usage_state is None
    raw = message.transform(200, encode(payload))
    assert decode(raw) == {"plan_type": "plus", "rate_limit": rate}
    assert wire.usage_state == "exhausted"
    assert wire.windows == {"PT5H": (100, window["reset_at"])}


def test_quota_complete_matches_fresh_reading_and_incremental_never_exposes_metadata():
    epoch = int(time.time()) + 120
    reset = datetime.fromtimestamp(epoch, UTC).isoformat()
    meter = {"window": "P7D", "usedPercent": 1, "resetsAt": reset}
    pool = {"poolId": "codex", "state": "available", "meters": [meter]}
    expected = {"P7D": (1, epoch)}
    extra = pool | {"meters": [meter | {"note": token()}], "user": token()}
    result = quota.project(
        {"pools": [extra, {"poolId": "private"}]}, "available", expected=expected
    )
    assert result == {"pools": [pool]}
    for records in (
        [],
        [pool, pool],
        [pool | {"state": "exhausted"}],
        [pool | {"meters": [meter, meter]}],
        [pool | {"meters": [meter | {"usedPercent": True}]}],
        [pool | {"meters": [meter | {"window": "PT5H"}]}],
        [pool | {"meters": [meter | {"usedPercent": 2}]}],
        [pool | {"meters": [meter | {"resetsAt": "not-a-date"}]}],
        [pool | {"meters": [meter | {"resetsAt": "2024-01-01T00:00:00Z"}]}],
    ):
        assert quota.project({"pools": records}, "available", expected=expected) is None
    incremental = {"pools": [pool | {"meters": [meter | {"usedPercent": 4}]}]}
    assert quota.project(incremental, None) == incremental
    assert quota.project(incremental, None, expected={}) is None
    stateless = {"pools": [{"poolId": "codex", "meters": [meter | {"usedPercent": 4}]}]}
    assert quota.project(stateless, None) == incremental
    exhausted = {
        "pools": [{"poolId": "codex", "meters": [meter | {"usedPercent": 100}]}]
    }
    assert quota.project(exhausted, None) == {
        "pools": [
            pool
            | {
                "state": "exhausted",
                "meters": [meter | {"usedPercent": 100}],
            }
        ]
    }
    assert quota.project(stateless, None, expected=expected) is None
    assert (
        quota.project(
            {"pools": [{"poolId": "codex", "state": "bogus", "meters": [meter]}]}, None
        )
        is None
    )


async def test_report_requires_same_active_oauth_and_rechecks_after_shutdown(
    monkeypatch,
):
    secret = credentials()
    selected = secret["tokens"]["account_id"]
    item = Connection(
        connection_id=uid(),
        credential_ref=uid(),
        alias="tester",
        kind="codex",
        provider="openai",
        purpose="oauth",
        identity=auth.identity(secret),
    )
    closed = False
    calls = []
    status_code = 200
    epoch = int(time.time()) + 300
    payload = {
        "plan_type": "prolite",
        "account_id": selected,
        "email": token(),
        "credits": {"balance": 99},
        "rate_limit": {
            "allowed": True,
            "limit_reached": False,
            "primary_window": {
                "used_percent": 35,
                "limit_window_seconds": 604800,
                "reset_after_seconds": 300,
                "reset_at": epoch,
            },
        },
    }
    raw_body = encode(payload)

    def authorize():
        if closed:
            raise Fault("PERMISSION_DENIED", 403)

    @asynccontextmanager
    async def exchange(ctx, service, method, msg):
        nonlocal closed
        assert service is auth.METADATA and method == "GET" and msg.path == USAGE
        assert msg.headers == auth.headers(secret) and not msg.body
        calls.append(True)
        try:
            yield httpx.Response(status_code, content=raw_body)
        finally:
            if status_code == 200 and revoke_after_io:
                closed = True

    def no_worker(*_args, **_kwargs):
        pytest.fail("codex.report must not start a sandbox or ACP worker")

    revoke_after_io = True
    monkeypatch.setattr(codex, "supports", lambda *_: True)
    monkeypatch.setattr(codex, "worker", no_worker)
    monkeypatch.setattr(egress, "exchange", exchange)
    ctx = Operation(uid(), "codex", object(), item, item, True, authorize)
    published = []
    for updates in (
        {"enabled": False},
        {"purpose": "api_key"},
    ):
        other = item.model_copy(update=updates)
        with pytest.raises(Fault):
            await codex.report(
                replace(ctx, profile=other, connection=other), secret, published.append
            )
    for invalid, supplied in (
        (replace(ctx, connection=None), secret),
        (
            replace(ctx, connection=item.model_copy(update={"connection_id": uid()})),
            secret,
        ),
        (ctx, credentials()),
    ):
        with pytest.raises(Fault):
            await codex.report(invalid, supplied, published.append)
    assert not calls and not closed

    # Revocation after HTTP I/O must prevent publication.
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        await codex.report(ctx, secret, published.append)
    assert closed and not published and len(calls) == 1

    # 401/403 must fail with LOGIN_REQUIRED without replaying or rotating tokens.
    closed = False
    revoke_after_io = False
    status_code = 401
    with pytest.raises(Fault, match="LOGIN_REQUIRED"):
        await codex.report(ctx, secret, published.append)
    assert not published and len(calls) == 2

    # Wrong account or malformed JSON must be rejected.
    status_code = 200
    for bad in (b"not-json", encode(payload | {"account_id": uid()})):
        raw_body = bad
        with pytest.raises(Fault):
            await codex.report(ctx, secret, published.append)
    assert not published

    # Valid response publishes projected meters once without leaking private fields.
    raw_body = encode(payload)
    await codex.report(ctx, secret, published.append)
    assert published == [
        {
            "pools": [
                {
                    "poolId": "codex",
                    "state": "available",
                    "meters": [
                        {
                            "window": "P7D",
                            "usedPercent": 35,
                            "resetsAt": datetime.fromtimestamp(epoch, UTC).isoformat(),
                        }
                    ],
                }
            ]
        }
    ]


def test_responses_bind_prompt_images_and_fresh_reader_calls_only():
    ctx = SimpleNamespace(
        profile=SimpleNamespace(purpose="oauth"), authorize=lambda: None
    )
    turn = SimpleNamespace(
        model=SimpleNamespace(id="model"),
        reader=True,
        token=token(),
        search=False,
        effort=None,
        images=[{"mime_type": "image/png", "data": "AA=="}],
        prompt="hello",
    )
    channel = Channel(ctx, credentials(), turn)
    channel.ready = True

    def send(items):
        return channel.dispatch(
            post(
                OAUTH_PATH,
                {"model": "model", "store": False, "stream": True, "input": items},
            )
        )

    text = {"type": "input_text", "text": turn.prompt}
    image = {"type": "input_image", "image_url": "data:image/png;base64,AA=="}
    user = {"type": "message", "role": "user", "content": [text, image]}
    for invalid in [
        [],
        [user | {"content": [text]}, user],
        [user | {"role": "developer"}],
        [user | {"content": [text | {"text": "hello other"}, image]}],
        [
            user
            | {"content": [text, image | {"image_url": "data:image/png;base64,AQ=="}]}
        ],
        [user | {"content": [text, image, image]}],
    ]:
        with pytest.raises(Fault):
            send(invalid)
    send([user])
    lookup = {"type": "tool_search_call", "execution": "client", "call_id": "find"}
    found = {
        "type": "tool_search_output",
        "execution": "client",
        "call_id": "find",
        "tools": [],
    }
    call = {
        "type": "function_call",
        "namespace": "mcp__curio_attachments",
        "name": "read_attachment",
        "call_id": "read",
    }
    reply = {"type": "function_call_output", "call_id": "read", "output": "result"}
    for invalid in [
        [user, user],
        [user, reply],
        [user, lookup, reply],
        [user, lookup, found | {"execution": "server"}],
        [user, call, reply | {"call_id": "other"}],
        [user, user, call, reply],
        [user, call, reply, call, reply],
        [user | {"role": "developer"}, call, reply],
    ]:
        with pytest.raises(Fault):
            send(invalid)
    first = [user, lookup, found]
    send(first)
    response = send([*first, call, reply])
    for invalid in [
        [*first, call, reply, lookup, found],
        [
            *first,
            call,
            reply | {"output": "changed"},
            call | {"call_id": "next"},
            reply | {"call_id": "next"},
        ],
        [user, call, reply],
    ]:
        with pytest.raises(Fault):
            send(invalid)

    compact = {"type": "compaction", "encrypted_content": "same-session-opaque"}
    next_input = [compact, call | {"call_id": "fresh"}, reply | {"call_id": "fresh"}]
    with pytest.raises(Fault):
        send(next_input)
    assert response.on_event
    response.on_event({"type": "response.output_item.done", "item": compact})
    for invalid in (
        [compact, call, reply],
        [compact, user, *next_input[1:]],
        [dict(compact, encrypted_content="foreign"), *next_input[1:]],
    ):
        with pytest.raises(Fault):
            send(invalid)
    send(next_input)
    response.on_event({"type": "response.output_item.done", "item": compact})
    with pytest.raises(Fault):
        send([compact, lookup | {"call_id": "other"}, found | {"call_id": "other"}])
    for i in range(61):
        next_input.extend([lookup | {"call_id": str(i)}, found | {"call_id": str(i)}])
        send(next_input)
    assert channel.epoch == 65
    with pytest.raises(Fault):
        send(next_input)


async def test_acp_tools_bind_one_prompt_and_recheck_delivery():
    from isolation.acp_tools import Tools

    granted = True
    calls = []
    turn = SimpleNamespace(
        operations=SimpleNamespace(path="ops", token="execution-secret"),
        reader="reader",
        token="attachment-secret",
    )

    def check():
        if not granted:
            raise Fault("PERMISSION_DENIED", 403)

    async def exchange(endpoint, data):
        nonlocal granted
        calls.append((endpoint, decode(data)))
        if endpoint == "reader":
            granted = False
            return encode({"ok": True, "text": "revoked-content"})
        return encode({"content": [{"type": "text", "text": "ok"}]})

    tools = Tools(turn, exchange, check)
    other = Tools(turn, exchange, check)
    runtime, reader = tools.servers
    assert "secret" not in repr(tools.servers)
    packet = {
        "method": "tools/call",
        "requestId": "wire",
        "sessionId": "active",
        "serverId": runtime.server_id,
        "toolCallId": "call",
        "params": {"name": "execute_code", "arguments": {}, "token": "foreign"},
    }
    for change in (
        {"sessionId": "other"},
        {"sessionId": None},
        {"serverId": other.servers[0].server_id},
        {"serverId": reader.server_id},
        {"method": "resources/read"},
        {"toolCallId": None},
    ):
        assert "error" in await tools.handle(packet | change, "active", True)
    assert "error" in await tools.handle(packet, "active", False)
    assert not calls
    assert "result" in await tools.handle(packet, "active", True)
    assert calls == [
        (
            "ops",
            {
                "method": "tools/call",
                "id": "call",
                "token": turn.operations.token,
                "name": "execute_code",
                "arguments": {},
            },
        )
    ]
    read = packet | {
        "serverId": reader.server_id,
        "params": {"name": "read_attachment", "arguments": {}},
    }
    answer = await tools.handle(read, "active", True)
    assert "error" in answer and "revoked-content" not in repr(answer)
    assert "error" in await tools.handle(packet, "active", True)
    assert len(calls) == 2
