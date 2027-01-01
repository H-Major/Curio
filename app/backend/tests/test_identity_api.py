"""MU-01/02/03/05/09. Real ASGI, cookies, password verification and system DB."""

import json
import secrets
from dataclasses import dataclass
from datetime import datetime

import pytest
from account_client import (
    API,
    LOCAL,
    PUBLIC,
    application,
    bootstrap,
    browser,
    call,
    initialize,
    login,
)
from fastapi.testclient import TestClient

from identity.core import ACCESS, ANON, DAY, REFRESH
from identity.policy import public_address
from identity.security import token

ADMIN = "admin@example.org"
EMAIL = "Reader+One@example.org"


@dataclass
class Clock:
    value: float = 1_800_000_000.0

    def __call__(self):
        return self.value


def cred(password, **other):
    return {"password": password, "password_confirm": password, **other}


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else {}


def denied(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["code"] == code
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"


def stamp(value):
    return datetime.fromisoformat(value).timestamp()


@dataclass
class Account:
    app: object
    clock: Clock
    client: TestClient
    view: dict
    password: str

    def api(self, method, path, body=None, **extras):
        return call(self.client, self.view, method, path, body, **extras)

    def get(self, path):
        return ok(self.api("GET", path))


@pytest.fixture
def admin(tmp_path):
    clock = Clock()
    app = application(tmp_path, clock=clock)
    with browser(app) as c:
        password = secrets.token_urlsafe()
        yield Account(app, clock, c, initialize(c, password), password)


def test_local_setup_and_single_claim(tmp_path, caplog):
    clock = Clock()
    app = application(tmp_path, clock=clock)
    with browser(app) as c:
        view = bootstrap(c)
        assert view["setup_required"] and not view["user_access_enabled"]
        assert set(c.cookies) == {ANON}
        password = secrets.token_urlsafe()

        def attempt(**fields):
            return call(
                c,
                bootstrap(c),
                "POST",
                "/auth/setup",
                cred(password, **fields),
            )

        clock.value += 600
        denied(attempt(role="admin"), 422, "VALIDATION_ERROR")
        ok(attempt(), 201)
        assert not bootstrap(c)["setup_required"]
        denied(attempt(), 422, "SETUP_FAILED")
        view = login(c, ADMIN, password)
        assert view["user"]["role"] == "admin"
        for verb, path in (
            ("DELETE", ""),
            ("POST", "/disable"),
            ("POST", "/enable"),
            ("POST", "/recovery-codes"),
            ("POST", "/undo-delete"),
        ):
            denied(
                call(
                    c,
                    view,
                    verb,
                    "/admin/users/" + view["user"]["id"] + path,
                    version=1,
                ),
                404,
                "NOT_FOUND",
            )
        before = dict(c.cookies)
    assert all(
        value not in caplog.text for value in [password, *before.values()]
    )
    app = application(tmp_path, clock=clock)
    with browser(app) as c:
        c.cookies.update(before)
        assert bootstrap(c) == view
        assert len(ok(call(c, view, "GET", "/auth/sessions"))["items"]) == 1


def test_pending_provisioning_does_not_release_another_claim(tmp_path):
    app = application(tmp_path)

    async def defer(identifier):
        return False

    app.state.identity.provision = defer
    password = secrets.token_urlsafe()
    with browser(app) as c:
        anon = bootstrap(c)
        body = cred(password)
        accepted = call(c, anon, "POST", "/auth/setup", body)
        assert ok(accepted, 202) == {"state": "provisioning"}
        denied(call(c, anon, "POST", "/auth/setup", body), 422, "SETUP_FAILED")
        denied(
            call(
                c,
                anon,
                "POST",
                "/auth/login",
                {"password": password, "remember": True},
            ),
            401,
            "LOGIN_FAILED",
        )
        assert (
            app.state.identity.db.execute(
                "SELECT count(*) FROM maintenance_jobs"
            ).fetchone()[0]
            == 1
        )


@pytest.mark.parametrize("remember", [False, True])
def test_session_deadlines_activity_cookies_and_reauth(admin, remember):
    c = browser(admin.app)
    anon = bootstrap(c)
    raw = c.cookies[ANON]
    response = call(
        c,
        anon,
        "POST",
        "/auth/login",
        {"password": admin.password, "remember": remember},
    )
    view = ok(response)
    assert set(c.cookies) == {ACCESS, REFRESH}
    cookies = response.headers.get_list("set-cookie")
    for name, age in ((ACCESS, 900), (REFRESH, 14 * DAY)):
        value = next(v for v in cookies if v.startswith(name + "="))
        assert all(
            part in value for part in ["HttpOnly", "Secure", "SameSite=lax", "Path=/"]
        )
        assert "Domain" not in value
        if remember:
            assert f"Max-Age={age}" in value
        else:
            assert "Max-Age" not in value and "Expires=" not in value
    # The same anonymous cookie and token cannot issue a second login.
    old = browser(admin.app)
    old.cookies.set(ANON, raw)
    denied(
        call(
            old,
            anon,
            "POST",
            "/auth/login",
            {"password": admin.password, "remember": True},
        ),
        403,
        "CSRF_INVALID",
    )
    data = view["session"]
    now = admin.clock.value
    ttl = 14 * DAY if remember else 1800
    limit = 90 * DAY if remember else 12 * 3600
    assert stamp(data["access_expires_at"]) == now + 900
    assert stamp(data["idle_expires_at"]) == now + ttl
    assert stamp(data["absolute_expires_at"]) == now + limit
    admin.clock.value += 300
    ok(call(c, view, "GET", "/auth/sessions"))
    assert bootstrap(c) == view
    view = ok(call(c, view, "POST", "/auth/reauth", {"password": admin.password}))
    assert stamp(view["session"]["reauth_until"]) == now + 600
    admin.clock.value = now + 900
    partial = bootstrap(c)
    assert set(partial) == {
        "csrf_token",
        "state",
        "session",
        "entry",
        "user_access_enabled",
        "setup_required",
    }
    assert partial["state"] == "refresh_required" and partial["session"] == {
        "id": data["id"]
    }
    denied(call(c, view, "GET", "/auth/sessions"), 401, "ACCESS_EXPIRED")
    refreshed = ok(call(c, partial, "POST", "/auth/refresh"))
    assert stamp(refreshed["session"]["idle_expires_at"]) == now + ttl + 300
    assert stamp(refreshed["session"]["reauth_until"]) == now + 600
    admin.clock.value += 20
    ok(call(c, refreshed, "GET", "/auth/sessions", **{"X-Curio-Activity": "1"}))
    assert stamp(bootstrap(c)["session"]["idle_expires_at"]) == admin.clock.value + ttl
    admin.clock.value += ttl
    assert bootstrap(c)["state"] == "anonymous"
    denied(call(c, refreshed, "POST", "/auth/refresh"), 401, "SESSION_INVALID")


@pytest.mark.parametrize("remember", [True, False])
def test_activity_never_moves_absolute_deadline(admin, remember):
    c = browser(admin.app)
    v = login(c, ADMIN, admin.password, remember)
    deadline = stamp(v["session"]["absolute_expires_at"])
    while admin.clock.value < deadline - 1:
        admin.clock.value = min(
            deadline - 1, admin.clock.value + (13 * DAY if remember else 1700)
        )
        v = ok(call(c, v, "POST", "/auth/refresh", **{"X-Curio-Activity": "1"}))
        assert stamp(v["session"]["absolute_expires_at"]) == deadline
    assert stamp(v["session"]["idle_expires_at"]) == deadline
    assert stamp(v["session"]["access_expires_at"]) == deadline
    admin.clock.value += 1
    denied(call(c, v, "GET", "/auth/sessions"), 401, "SESSION_INVALID")
    assert bootstrap(c)["state"] == "anonymous"


def test_refresh_race_then_replay_revokes_one_device_even_at_write_limit(admin):
    c = browser(admin.app)
    v = login(c, ADMIN, admin.password)
    stale = browser(admin.app)
    stale.cookies.update(dict(c.cookies))
    refreshed = ok(call(c, v, "POST", "/auth/refresh"))
    assert refreshed["session"]["id"] == v["session"]["id"]
    assert all(c.cookies[key] != stale.cookies[key] for key in (ACCESS, REFRESH))
    admin.clock.value += 4.99
    for action in ("refresh", "logout"):
        denied(call(stale, v, "POST", "/auth/" + action), 409, "REFRESH_RACE")
    assert bootstrap(c)["state"] == "authenticated"
    for _ in range(119):
        admin.app.state.identity.limits.request(v["user"]["id"], "write")
    denied(call(c, v, "POST", "/auth/refresh"), 429, "RATE_LIMITED")
    admin.clock.value += 0.01
    denied(call(stale, v, "POST", "/auth/refresh"), 401, "SESSION_INVALID")
    assert bootstrap(c)["state"] == "anonymous"
    assert admin.get("/auth/sessions")["items"][0]["current"]
    assert any(
        x["event"] == "refresh.replay" for x in admin.get("/admin/audit")["items"]
    )


def test_logout_session_binding_and_password_change(admin):
    other = browser(admin.app)
    view = login(other, ADMIN, admin.password)
    admin.clock.value += 301
    assert len(admin.get("/auth/sessions")["items"]) == 2
    denied(call(other, admin.view, "POST", "/auth/logout"), 401, "SESSION_INVALID")
    assert bootstrap(other) == view
    sid = view["session"]["id"]
    ok(admin.api("DELETE", "/auth/sessions/" + sid), 204)
    assert bootstrap(other)["state"] == "anonymous"
    denied(admin.api("DELETE", "/auth/sessions/" + sid), 404, "NOT_FOUND")
    again = login(other, ADMIN, admin.password)
    replacement = secrets.token_urlsafe()
    body = {"password": replacement, "password_confirm": replacement}
    denied(
        admin.api("POST", "/auth/password", {**body, "password_confirm": token()}),
        422,
        "VALIDATION_ERROR",
    )
    assert bootstrap(other) == again
    ok(admin.api("POST", "/auth/password", body), 204)
    for c in (admin.client, other):
        assert bootstrap(c)["state"] == "anonymous"
    v = login(other, ADMIN, replacement)
    admin.clock.value += 900
    assert bootstrap(other)["state"] == "refresh_required"
    ok(call(other, v, "POST", "/auth/logout"), 204)
    assert not ({ACCESS, REFRESH} & set(other.cookies))
    response = call(other, v, "POST", "/auth/logout")
    ok(response, 204)
    assert "set-cookie" not in response.headers
    a = login(other, ADMIN, replacement)
    b = login(admin.client, ADMIN, replacement)
    admin.clock.value += 300
    ok(call(other, a, "POST", "/auth/logout-all"), 204)
    denied(call(admin.client, b, "GET", "/auth/sessions"), 401, "SESSION_INVALID")


def test_ordinary_access_and_sandbox_routes_are_retired(admin):
    policy = admin.get("/admin/policy")
    assert set(policy) == {"revision", "harnesses", "demo_enabled"}
    assert not admin.view["user_access_enabled"]
    assert "users.manage" not in admin.view["permissions"]
    for method, path in (
        ("POST", "/auth/register"),
        ("POST", "/auth/recover"),
        ("GET", "/admin/users"),
        ("POST", "/admin/invitations"),
        ("GET", "/admin/invitations"),
        ("GET", "/security/sandbox"),
        ("POST", "/security/sandbox/install"),
    ):
        denied(admin.api(method, path), 404, "NOT_FOUND")
    for payload in ({"user_access_enabled": True}, {"sandbox_mode": "auto"}):
        denied(
            admin.api("PATCH", "/admin/policy", payload, version=policy["revision"]),
            404,
            "NOT_FOUND",
        )
    assert admin.get("/admin/policy") == policy
    assert (
        admin.app.state.identity.db.execute("SELECT count(*) FROM users").fetchone()[0]
        == 1
    )


def test_audit_scoped_cursor_and_payload_redaction(admin):
    path = "/admin/audit"
    page = admin.get(path + "?limit=1")
    assert page["next_cursor"]
    rest = admin.get(path + "?cursor=" + page["next_cursor"])
    assert rest["items"] and rest["items"][0]["id"] != page["items"][0]["id"]
    cursor = admin.app.state.identity.sign.dumps(["invitations", 1, "old"])
    for query in (
        "?limit=101",
        "?cursor=invalid",
        "?limit=30&limit=30",
        "?role=admin",
        "?cursor=" + cursor,
    ):
        denied(admin.api("GET", path + query), 422, "VALIDATION_ERROR")
    for secret in (
        admin.password,
        admin.view["csrf_token"],
        *admin.client.cookies.values(),
    ):
        assert secret not in json.dumps(admin.get(path))


@pytest.mark.parametrize("register_in_settings", [True, False])
def test_local_auto_registration_across_protocols(tmp_path, register_in_settings):
    password = secrets.token_urlsafe()
    body = cred(password)
    with browser(application(tmp_path, https=False), base="http://localhost:8000") as c:
        anon = bootstrap(c)
        assert anon["local_auto"] and not anon["setup_required"]
        view = ok(call(c, anon, "POST", "/auth/local"))
        assert view["user"]["email"] == "" and view["setup_required"]
        library = ok(call(c, view, "GET", "/projects"))["library_id"]
        if register_in_settings:
            ok(call(c, view, "POST", "/auth/local/register", body), 201)
            assert not bootstrap(c)["setup_required"]
            denied(
                call(c, view, "POST", "/auth/local/register", body), 422, "SETUP_FAILED"
            )
            denied(
                call(
                    c,
                    view,
                    "POST",
                    "/auth/password",
                    {"password": password, "password_confirm": password},
                ),
                401,
                "LOGIN_FAILED",
            )
            assert bootstrap(c)["session"]["id"] == view["session"]["id"]
        plain = c.cookies

    with browser(application(tmp_path)) as c:
        c.cookies.update(plain)
        anon = bootstrap(c)
        assert anon["state"] == "anonymous" and "local_auto" not in anon
        assert anon["setup_required"] is not register_in_settings
        denied(call(c, anon, "POST", "/auth/local"), 403, "PERMISSION_DENIED")
        if not register_in_settings:
            ok(call(c, anon, "POST", "/auth/setup", body), 201)
        owner = login(c, ADMIN, password)
        assert owner["user"]["id"] == view["user"]["id"]
        assert ok(call(c, owner, "GET", "/projects"))["library_id"] == library

    with browser(application(tmp_path, https=False), base="http://localhost:8000") as c:
        local = ok(call(c, bootstrap(c), "POST", "/auth/local"))
        assert local["user"] == owner["user"]


def test_switch_protocol_preserves_instance_but_keeps_http_local(tmp_path):
    password = secrets.token_urlsafe()
    network = "/admin/network"
    domains = "/settings/public-domains"
    enabled = {"public_access_enabled": True}
    with browser(application(tmp_path)) as client:
        owner = initialize(client, password)
        library = ok(call(client, owner, "GET", "/projects"))["library_id"]
        names = {"previous": [], "domains": ["chat.example.org"]}
        ok(call(client, owner, "PUT", domains, names))
        revision = ok(call(client, owner, "GET", network))["revision"]
        ok(call(client, owner, "PATCH", network, enabled, version=revision))
        secure = client.cookies

    # The fixture supplies a tunnel even here, and the instance has it enabled.
    app = application(tmp_path, https=False)
    with browser(app, base="http://localhost:8000") as client:
        denied(browser(app, "public").get("/"), 403, "PERMISSION_DENIED")
        assert client.get(LOCAL + "/").status_code == 403
        assert client.get("/", headers={"origin": LOCAL}).status_code == 403
        assert client.get("/", headers={"host": "192.168.1.5:8000"}).status_code == 403
        csp = client.get("/").headers["content-security-policy"]
        assert "ws://localhost:8000" in csp and "wss://" not in csp
        anon = bootstrap(client)
        denied(
            call(
                client,
                anon,
                "POST",
                "/auth/login",
                {"password": password, "remember": True},
            ),
            403,
            "PERMISSION_DENIED",
        )
        view = ok(call(client, anon, "POST", "/auth/local"))
        assert view["user"] == owner["user"]
        assert ok(call(client, view, "GET", "/projects"))["library_id"] == library
        current = ok(call(client, view, "GET", network))
        assert not current["public_access_enabled"]
        denied(
            call(client, view, "PATCH", network, enabled, version=current["revision"]),
            409,
            "STATE_CONFLICT",
        )
        refreshed = call(client, view, "POST", "/auth/refresh")
        assert ok(refreshed)["session"]["id"] == view["session"]["id"]
        assert len(client.cookies) == 2 and not set(client.cookies) & set(secure)
        for cookie in refreshed.headers.get_list("set-cookie"):
            assert "Secure" not in cookie and "Domain" not in cookie
            assert "HttpOnly" in cookie and "SameSite=lax" in cookie
        plain = client.cookies

    app = application(tmp_path)
    with browser(app) as client:
        client.cookies.update(plain)
        assert bootstrap(client)["state"] == "anonymous"
        client.cookies.update(secure)
        assert bootstrap(client)["session"]["id"] == owner["session"]["id"]
        assert ok(call(client, owner, "GET", network))["public_access_enabled"]
        assert bootstrap(browser(app, "public"))["state"] == "anonymous"


def test_network_exact_site_membership_and_local_admin(admin):
    remote = browser(admin.app, "public")
    denied(remote.get(API + "/auth/session"), 403, "PERMISSION_DENIED")
    path = "/admin/network"
    domains = "/settings/public-domains"
    names = ["chat.example.org", "elsewhere.example.org"]
    denied(
        admin.api(
            "PATCH",
            path,
            {"public_access_enabled": True},
            version=admin.get(path)["revision"],
        ),
        409,
        "STATE_CONFLICT",
    )
    ok(admin.api("PUT", domains, {"previous": [], "domains": names}))
    denied(
        admin.api("PUT", domains, {"previous": [], "domains": []}),
        409,
        "PUBLIC_DOMAINS_CHANGED",
    )
    opened = ok(
        admin.api(
            "PATCH",
            path,
            {"public_access_enabled": True},
            version=admin.get(path)["revision"],
        )
    )
    assert opened["public_access_enabled"]
    assert remote.get("/setup").status_code == 404
    assert "setup_required" not in bootstrap(remote)
    denied(
        call(remote, bootstrap(remote), "POST", "/auth/setup", {}),
        403,
        "PERMISSION_DENIED",
    )
    remote.cookies.update(dict(admin.client.cookies))
    assert bootstrap(remote)["state"] == "anonymous"
    remote.cookies.clear()
    account = login(remote, ADMIN, admin.password)
    admin.clock.value += 301
    revision = admin.get("/admin/policy")["revision"]
    assert ok(call(remote, account, "GET", "/admin/policy"))["revision"] == revision
    denied(call(remote, account, "GET", "/speech/model"), 403, "PERMISSION_DENIED")
    denied(call(remote, account, "DELETE", "/speech/model"), 403, "PERMISSION_DENIED")
    denied(
        call(remote, account, "POST", "/speech/transcribe", {}), 403, "PERMISSION_DENIED"
    )
    projects = ok(call(remote, account, "GET", "/projects"))
    assert projects["voice"] is None
    denied(
        call(
            remote,
            account,
            "PATCH",
            "/settings",
            {"voice_input": True},
            version=1,
            **{"x-harness-contract": "2", "x-library-id": projects["library_id"]},
        ),
        403,
        "PERMISSION_DENIED",
    )
    denied(
        call(
            remote,
            account,
            "PATCH",
            path,
            {"public_access_enabled": False},
            version=revision,
        ),
        403,
        "PERMISSION_DENIED",
    )
    assert "host.manage" not in account["permissions"]
    assert account["entry"] == "public"
    assert "setup_required" not in account
    headers = {"x-session-id": account["session"]["id"]}
    response = remote.get(API + "/admin/audit", headers=headers)
    assert (
        response.status_code == 200 and "strict-transport-security" in response.headers
    )
    for url in (domains, path, "/admin/endpoints"):
        denied(call(remote, account, "GET", url), 403, "PERMISSION_DENIED")
    second = browser(admin.app, "public", base="https://" + names[1])
    second.cookies.update(dict(remote.cookies))
    assert bootstrap(second)["state"] == "anonymous"
    second.cookies.clear()
    other = login(second, ADMIN, admin.password)
    ok(admin.api("PUT", domains, {"previous": names, "domains": names[1:]}))
    denied(call(remote, account, "GET", "/admin/audit"), 403, "PERMISSION_DENIED")
    ok(admin.api("PUT", domains, {"previous": names[1:], "domains": names}))
    assert bootstrap(remote)["state"] == "anonymous"
    assert bootstrap(second) == other
    ok(
        admin.api(
            "PATCH",
            path,
            {"public_access_enabled": False},
            version=admin.get(path)["revision"],
        )
    )
    assert second.get(API + "/auth/session").status_code == 403
    ok(
        admin.api(
            "PATCH",
            path,
            {"public_access_enabled": True},
            version=admin.get(path)["revision"],
        )
    )
    assert bootstrap(second)["state"] == "anonymous"
    assert bootstrap(admin.client) == admin.view
    ok(admin.api("PUT", domains, {"previous": names, "domains": []}))
    assert not admin.get(path)["public_access_enabled"]


def test_identity_limiter_strict_fields_and_header_integrity(admin):
    c = browser(admin.app)
    view = bootstrap(c)
    path = "/auth/login"
    fields = {
        "password": secrets.token_urlsafe(),
        "remember": True,
    }
    denied(
        call(c, view, "POST", path, fields, **{"X-CSRF-Token": "bad"}),
        403,
        "CSRF_INVALID",
    )
    denied(call(c, view, "POST", path, fields, Origin=PUBLIC), 403, "PERMISSION_DENIED")
    denied(
        call(c, view, "POST", path, dict(fields, remember=1)), 422, "VALIDATION_ERROR"
    )
    denied(
        call(c, view, "POST", path, dict(fields, padding="A" * 16384)),
        413,
        "PAYLOAD_TOO_LARGE",
    )
    headers = {"Origin": LOCAL, "X-CSRF-Token": view["csrf_token"]}
    denied(c.post(API + path, headers=headers, content=b"{}"), 415, "VALIDATION_ERROR")
    headers["Content-Type"] = "application/json"
    denied(
        c.post(API + path, headers=headers, content=b'{"email":"a","email":"b"}'),
        422,
        "VALIDATION_ERROR",
    )
    denied(
        call(
            c,
            view,
            "POST",
            path,
            fields,
            Cookie=f"{ANON}={c.cookies[ANON]}; {ANON} =x",
        ),
        401,
        "SESSION_INVALID",
    )
    assert admin.client.get(API + "/admin/audit").status_code == 401
    for _ in range(5):
        denied(call(c, view, "POST", path, fields), 401, "LOGIN_FAILED")
    blocked = call(c, view, "POST", path, fields)
    denied(blocked, 429, "RATE_LIMITED")
    assert int(blocked.headers["retry-after"]) == 30
    admin.clock.value += 30
    denied(call(c, view, "POST", path, fields), 401, "LOGIN_FAILED")
    assert int(call(c, view, "POST", path, fields).headers["retry-after"]) == 60
    assert fields["password"] not in json.dumps(admin.get("/admin/audit"))
    for _ in range(120):
        admin.app.state.identity.limits.request(admin.view["user"]["id"], "write")
    denied(admin.api("POST", "/auth/reauth"), 429, "RATE_LIMITED")
    ok(admin.api("POST", "/auth/logout"), 204)


def test_endpoint_canonicalization_revocation_and_preconditions(admin, monkeypatch):
    checked = []

    async def safe(host, port):
        checked.append((host, port))
        return ["203.0.113.42"]

    monkeypatch.setattr("identity.policy.resolve_public", safe)
    path = "/admin/endpoints"
    v = admin.get(path)["revision"]

    def add(url, version=v):
        return admin.api(
            "POST", path, {"harness_id": "opencode", "base_url": url}, version=version
        )

    for url in (
        "http://api.example.org",
        "https://a@api.example.org",
        "https://127.0.0.1",
        "https://bad.local",
        "https://api.example.org/%2f",
        "https://api.example.org/..",
        "https://api.example.org?value",
        "https://api.example.org#item",
    ):
        denied(add(url), 422, "VALIDATION_ERROR")
    assert not checked
    url = "https://API.example.org:443/v1/"
    data = ok(add(url), 201)
    assert checked == [("api.example.org", 443)]
    first = data["items"][0]
    assert first["base_url"] == "https://api.example.org/v1"
    assert admin.get("/connection/endpoints") == {"items": [first]}
    denied(add(url), 409, "REVISION_CONFLICT")
    removed = ok(
        admin.api("DELETE", path + "/" + first["id"], version=data["revision"])
    )
    assert removed["items"] == []
    again = ok(add(url, removed["revision"]), 201)
    assert again["items"][0]["id"] != first["id"]
    for address in (
        "::1",
        "::ffff:127.0.0.1",
        "64:ff9b::808:808",
        "127.0.0.1",
        "224.0.0.1",
        "169.254.169.254",
        "100.64.1.1",
        "192.168.1.1",
        "fc00::1",
    ):
        assert not public_address(address)


def test_tunnel_port_setting_validation_env_and_disable(tmp_path, monkeypatch):
    password = secrets.token_urlsafe()
    path = "/settings/tunnel-port"
    domains = "/settings/public-domains"
    network = "/admin/network"
    monkeypatch.delenv("CURIO_TUNNEL_PORT", raising=False)
    with browser(application(tmp_path, tunnel_port=8001)) as client:
        owner = initialize(client, password)
        status = ok(call(client, owner, "GET", path))
        assert status["saved_port"] is None and status["active_port"] == 8001
        assert status["tunnel_active"] and not status["env_override"]
        assert status["local_port"] == 8000 and status["restart_required"] is True
        matched = ok(call(client, owner, "PUT", path, {"previous": None, "port": 8001}))
        assert matched["restart_required"] is False
        denied(
            call(client, owner, "PUT", path, {"previous": 8001, "port": 8000}),
            409,
            "TUNNEL_PORT_CONFLICT",
        )
        denied(
            call(client, owner, "PUT", path, {"previous": 8001, "port": 0}),
            422,
            "VALIDATION_ERROR",
        )
        denied(
            call(client, owner, "PUT", path, {"previous": 8001, "port": True}),
            422,
            "VALIDATION_ERROR",
        )
        saved = ok(call(client, owner, "PUT", path, {"previous": 8001, "port": 8002}))
        assert saved["saved_port"] == 8002 and saved["port"] == 8002
        assert saved["restart_required"] is True
        denied(
            call(client, owner, "PUT", path, {"previous": None, "port": 8003}),
            409,
            "TUNNEL_PORT_CHANGED",
        )
        ok(call(client, owner, "PUT", domains, {"previous": [], "domains": ["chat.example.org"]}))
        rev = ok(call(client, owner, "GET", network))["revision"]
        ok(call(client, owner, "PATCH", network, {"public_access_enabled": True}, version=rev))
        closed = ok(call(client, owner, "PUT", path, {"previous": 8002, "port": None}))
        assert closed["saved_port"] is None and closed["restart_required"] is True
        assert not ok(call(client, owner, "GET", network))["public_access_enabled"]

        monkeypatch.setenv("CURIO_TUNNEL_PORT", "8001")
        env_state = ok(call(client, owner, "GET", path))
        assert env_state["env_override"] and env_state["port"] == 8001
        assert env_state["restart_required"] is False
        denied(
            call(client, owner, "PUT", path, {"previous": None, "port": 8002}),
            409,
            "TUNNEL_PORT_ENV_OVERRIDE",
        )
