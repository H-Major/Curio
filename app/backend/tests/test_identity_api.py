"""MU-01/02/03/05/09. Real ASGI, cookies, password verification and system DB."""

import json
import re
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

from db import uid
from identity.core import ACCESS, ANON, DAY, REFRESH
from identity.policy import public_address
from identity.security import token
from route_access import SYSTEM, Audience

ADMIN = "admin@example.org"
EMAIL = "Reader+One@example.org"


@dataclass
class Clock:
    value: float = 1_800_000_000.0

    def __call__(self):
        return self.value


def cred(email, password, **other):
    return {"email": email, "password": password, "password_confirm": password, **other}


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

    def policy(self, **fields):
        p = "/admin/policy"
        version = self.get(p)["revision"]
        return ok(self.api("PATCH", p, fields, version=version))

    def invite(self):
        return ok(self.api("POST", "/admin/invitations"), 201)

    def user(self, email=EMAIL):
        return next(x for x in self.get("/admin/users")["items"] if x["email"] == email)

    def enroll(self, email=EMAIL):
        password = secrets.token_urlsafe()
        code = self.invite()["code"]
        c = browser(self.app)
        payload = cred(email, password, invite_code=code)
        accepted = call(c, bootstrap(c), "POST", "/auth/register", payload)
        assert ok(accepted, 201) == {"state": "active"}
        assert "set-cookie" not in accepted.headers
        assert bootstrap(c)["state"] == "anonymous"
        return Account(
            self.app, self.clock, c, login(c, email.upper(), password), password
        )

    def issue(self):
        u = self.user()
        return ok(
            self.api(
                "POST", f"/admin/users/{u['id']}/recovery-codes", version=u["revision"]
            ),
            201,
        )


@pytest.fixture
def admin(tmp_path):
    codes = []
    clock = Clock()
    app = application(tmp_path, display_setup=codes.append, clock=clock)
    with browser(app) as c:
        password = secrets.token_urlsafe()
        yield Account(app, clock, c, initialize(c, codes[0], password), password)


def test_setup_expiry_reissue_and_single_claim(tmp_path, caplog):
    codes = []
    clock = Clock()
    app = application(tmp_path, display_setup=codes.append, clock=clock)
    with browser(app) as c:
        view = bootstrap(c)
        assert view["setup_required"] and not view["user_access_enabled"]
        assert set(c.cookies) == {ANON}
        password = secrets.token_urlsafe()

        def attempt(code, **fields):
            return call(
                c,
                bootstrap(c),
                "POST",
                "/auth/setup",
                cred(ADMIN, password, setup_code=code, **fields),
            )

        clock.value += 600
        denied(attempt(codes[0]), 422, "SETUP_FAILED")
        app.state.identity.issue_setup(codes.append)
        app.state.identity.issue_setup(codes.append)
        denied(attempt(codes[1]), 422, "SETUP_FAILED")
        denied(attempt(codes[2], role="admin"), 422, "VALIDATION_ERROR")
        ok(attempt(codes[2]), 201)
        assert not bootstrap(c)["setup_required"]
        denied(attempt(codes[2]), 422, "SETUP_FAILED")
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
                403,
                "PERMISSION_DENIED",
            )
        before = dict(c.cookies)
    assert all(
        value not in caplog.text for value in [password, *codes, *before.values()]
    )
    app = application(tmp_path, display_setup=codes.append, clock=clock)
    with browser(app) as c:
        c.cookies.update(before)
        assert bootstrap(c) == view
        assert len(codes) == 3
        assert len(ok(call(c, view, "GET", "/admin/users"))["items"]) == 1


def test_pending_provisioning_does_not_release_another_claim(tmp_path):
    codes = []
    app = application(tmp_path, display_setup=codes.append)

    async def defer(identifier):
        return False

    app.state.identity.provision = defer
    password = secrets.token_urlsafe()
    with browser(app) as c:
        anon = bootstrap(c)
        body = cred(ADMIN, password, setup_code=codes[0])
        accepted = call(c, anon, "POST", "/auth/setup", body)
        assert ok(accepted, 202) == {"state": "provisioning"}
        denied(call(c, anon, "POST", "/auth/setup", body), 422, "SETUP_FAILED")
        denied(
            call(
                c,
                anon,
                "POST",
                "/auth/login",
                {"email": ADMIN, "password": password, "remember": True},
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
    admin.policy(user_access_enabled=True)
    reader = admin.enroll()
    c = browser(admin.app)
    anon = bootstrap(c)
    raw = c.cookies[ANON]
    response = call(
        c,
        anon,
        "POST",
        "/auth/login",
        {"email": EMAIL, "password": reader.password, "remember": remember},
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
            {"email": ADMIN, "password": admin.password, "remember": True},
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
    denied(call(c, view, "POST", "/auth/logout-all"), 403, "REAUTH_REQUIRED")
    ok(call(c, view, "GET", "/auth/sessions"))
    assert bootstrap(c) == view
    view = ok(call(c, view, "POST", "/auth/reauth", {"password": reader.password}))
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


def test_member_password_change_always_requires_current_password(admin):
    admin.policy(user_access_enabled=True)
    reader = admin.enroll()
    new = token()
    body = {"password": new, "password_confirm": new}
    for extra in ({}, {"current_password": None}, {"role": "admin"}):
        denied(
            reader.api("POST", "/auth/password", body | extra), 422, "VALIDATION_ERROR"
        )
    denied(
        reader.api("POST", "/auth/password", body | {"current_password": token()}),
        401,
        "LOGIN_FAILED",
    )
    ok(
        reader.api(
            "POST", "/auth/password", body | {"current_password": reader.password}
        ),
        204,
    )
    assert login(reader.client, EMAIL, new)["user"] == reader.view["user"]


def test_gate_user_state_and_role_matrix(admin):
    policy = "/admin/policy"
    p = admin.get(policy)
    assert not p["user_access_enabled"] and not p["ever_multi_user"]
    denied(admin.api("POST", "/admin/invitations"), 403, "USER_ACCESS_CLOSED")
    change = {"user_access_enabled": True}
    denied(admin.api("PATCH", policy, change), 428, "PRECONDITION_REQUIRED")
    denied(
        admin.api("PATCH", policy, change, **{"If-Match": "1"}), 422, "VALIDATION_ERROR"
    )
    denied(
        admin.api(
            "PATCH", policy, {**change, "sandbox_mode": "auto"}, version=p["revision"]
        ),
        422,
        "VALIDATION_ERROR",
    )
    off = admin.policy(sandbox_mode="off")
    denied(
        admin.api("PATCH", policy, change, version=p["revision"]),
        409,
        "REVISION_CONFLICT",
    )
    fail = admin.api("PATCH", policy, change, version=off["revision"])
    denied(fail, 409, "SANDBOX_REQUIRED")
    assert fail.json()["details"]["revision"] == off["revision"]
    assert admin.get(policy) == off
    admin.policy(sandbox_mode="auto")
    opened = admin.policy(**change)
    assert opened["ever_multi_user"]
    denied(
        admin.api("PATCH", policy, {"sandbox_mode": "off"}, version=opened["revision"]),
        409,
        "USER_ACCESS_OPEN",
    )
    assert admin.get(policy) == opened
    reader = admin.enroll()
    assert reader.view["permissions"] == ["workspace"]
    assert reader.view["user"]["role"] == "user"
    for (method, path), permission in SYSTEM.items():
        if permission.audience in (Audience.ADMIN, Audience.HOST):
            target = re.sub(r"\{[^{}]+\}", uid(), path.removeprefix(API))
            denied(reader.api(method, target), 403, "PERMISSION_DENIED")
    denied(
        reader.api("DELETE", "/auth/sessions/" + admin.view["session"]["id"]),
        404,
        "NOT_FOUND",
    )
    invites = [admin.invite(), admin.invite()]
    recovery = admin.issue()
    closed = admin.policy(user_access_enabled=False)
    assert closed["ever_multi_user"]
    assert not closed["user_access_enabled"]
    assert admin.user()["recovery"] is None
    assert bootstrap(admin.client)["state"] == "authenticated"
    anonym = browser(admin.app)
    anon = bootstrap(anonym)
    payload = cred(EMAIL, reader.password, invite_code=invites[0]["code"])
    denied(
        call(anonym, anon, "POST", "/auth/register", payload), 403, "USER_ACCESS_CLOSED"
    )
    attempt = {"email": EMAIL, "password": reader.password, "remember": True}
    denied(call(anonym, anon, "POST", "/auth/login", attempt), 401, "LOGIN_FAILED")
    assert {r["state"] for r in admin.get("/admin/invitations")["items"]} == {
        "used",
        "revoked",
    }
    admin.policy(**change)
    denied(reader.api("GET", "/auth/sessions"), 401, "SESSION_INVALID")
    denied(reader.api("POST", "/auth/refresh"), 401, "SESSION_INVALID")
    denied(
        call(
            anonym,
            anon,
            "POST",
            "/auth/register",
            dict(payload, email="new@example.org"),
        ),
        422,
        "REGISTRATION_FAILED",
    )
    denied(
        call(
            anonym,
            anon,
            "POST",
            "/auth/recover",
            cred(EMAIL, token(), recovery_code=recovery["code"]),
        ),
        422,
        "RECOVERY_FAILED",
    )
    assert login(anonym, EMAIL, reader.password)["user"] == reader.view["user"]


def test_disable_freeze_undo_and_cannot_skip_deadline(admin):
    admin.policy(user_access_enabled=True)
    reader = admin.enroll()
    record = admin.user()
    base = "/admin/users/" + record["id"]
    disabled = ok(admin.api("POST", base + "/disable", version=record["revision"]))
    assert disabled["state"] == "disabled"
    denied(reader.api("GET", "/auth/sessions"), 401, "SESSION_INVALID")
    denied(
        admin.api("POST", base + "/enable", version=record["revision"]),
        409,
        "REVISION_CONFLICT",
    )
    enabled = ok(admin.api("POST", base + "/enable", version=disabled["revision"]))
    assert enabled["state"] == "active"
    assert bootstrap(reader.client)["state"] == "anonymous"
    login(reader.client, EMAIL, reader.password)
    pending = ok(admin.api("DELETE", base, version=enabled["revision"]), 202)
    assert pending["state"] == "pending_delete"
    assert stamp(pending["delete_after"]) == admin.clock.value + 7 * DAY
    assert bootstrap(reader.client)["state"] == "anonymous"
    denied(
        admin.api("POST", base + "/enable", version=pending["revision"]),
        409,
        "STATE_CONFLICT",
    )
    restored = ok(admin.api("POST", base + "/undo-delete", version=pending["revision"]))
    assert restored["state"] == "disabled" and restored["delete_after"] is None
    again = ok(admin.api("DELETE", base, version=restored["revision"]), 202)
    admin.clock.value += 7 * DAY
    admin.view = ok(admin.api("POST", "/auth/refresh"))
    denied(
        admin.api("POST", base + "/undo-delete", version=again["revision"]),
        409,
        "STATE_CONFLICT",
    )


def test_recovery_codes_only_authorize_one_active_account(admin, caplog):
    admin.policy(user_access_enabled=True)
    reader = admin.enroll()
    old = admin.issue()
    new = admin.issue()
    target = "/admin/users/" + admin.user()["id"] + "/recovery-codes/"
    denied(
        admin.api("DELETE", target + old["id"], version=old["revision"]),
        409,
        "REVISION_CONFLICT",
    )
    c = browser(admin.app)
    replacement = secrets.token_urlsafe()

    def redeem(code, email=EMAIL):
        return call(
            c,
            bootstrap(c),
            "POST",
            "/auth/recover",
            cred(email, replacement, recovery_code=code["code"]),
        )

    for address in (ADMIN, "missing@example.org"):
        denied(redeem(new, address), 422, "RECOVERY_FAILED")
    denied(redeem(old), 422, "RECOVERY_FAILED")
    ok(admin.api("DELETE", target + new["id"], version=new["revision"]), 204)
    denied(redeem(new), 422, "RECOVERY_FAILED")
    expired = admin.issue()
    admin.clock.value += 900
    denied(redeem(expired), 422, "RECOVERY_FAILED")
    admin.view = ok(admin.api("POST", "/auth/refresh"))
    code = admin.issue()
    admin.clock.value += 899
    ok(redeem(code), 204)
    denied(redeem(code), 422, "RECOVERY_FAILED")
    denied(reader.api("GET", "/auth/sessions"), 401, "SESSION_INVALID")
    denied(
        call(
            c,
            bootstrap(c),
            "POST",
            "/auth/login",
            {"email": EMAIL, "password": reader.password, "remember": False},
        ),
        401,
        "LOGIN_FAILED",
    )
    assert login(c, EMAIL, replacement)["user"] == reader.view["user"]
    admin.view = ok(admin.api("POST", "/auth/refresh"))
    audit = admin.get("/admin/audit?limit=100")
    events = {x["event"] for x in audit["items"]}
    assert {
        "recovery.issued",
        "recovery.replaced",
        "recovery.revoked",
        "recovery.used",
    } <= events
    for value in (
        EMAIL,
        ADMIN,
        reader.password,
        replacement,
        old["code"],
        new["code"],
        expired["code"],
        code["code"],
        admin.view["csrf_token"],
        *c.cookies.values(),
    ):
        assert value not in (json.dumps(audit) + caplog.text)
    assert admin.user()["recovery"] is None


def test_invitation_expiry_redaction_and_scoped_cursors(admin):
    admin.policy(user_access_enabled=True)
    first = admin.invite()
    second = admin.invite()
    assert stamp(first["expires_at"]) == admin.clock.value + DAY
    path = "/admin/invitations"
    ok(admin.api("DELETE", path + "/" + second["id"]), 204)
    denied(admin.api("DELETE", path + "/" + second["id"]), 409, "STATE_CONFLICT")
    page = admin.get(path + "?limit=1")
    rest = admin.get(path + "?cursor=" + page["next_cursor"])
    assert rest["next_cursor"] is None
    assert {item["id"] for item in page["items"] + rest["items"]} == {
        first["id"],
        second["id"],
    }
    for value in (first, second):
        assert value["code"] not in json.dumps([page, rest, admin.get("/admin/audit")])
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", value["code"])
    denied(
        admin.api("GET", "/admin/users?cursor=" + page["next_cursor"]),
        422,
        "VALIDATION_ERROR",
    )
    for query in ("?limit=101", "?cursor=invalid", "?limit=30&limit=30", "?role=admin"):
        denied(admin.api("GET", path + query), 422, "VALIDATION_ERROR")
    c = browser(admin.app)
    password = token()
    data = cred(EMAIL, password, invite_code=first["code"])
    denied(
        call(c, bootstrap(c), "POST", "/auth/register", dict(data, role="admin")),
        422,
        "VALIDATION_ERROR",
    )
    admin.clock.value += DAY
    denied(
        call(c, bootstrap(c), "POST", "/auth/register", data),
        422,
        "REGISTRATION_FAILED",
    )
    admin.view = ok(admin.api("POST", "/auth/refresh"))
    assert {x["state"] for x in admin.get(path)["items"]} == {"revoked", "expired"}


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
    ok(
        call(
            remote,
            account,
            "PATCH",
            "/admin/policy",
            {"sandbox_mode": "off"},
            version=revision,
        )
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
    response = remote.get(API + "/admin/users", headers=headers)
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
    denied(call(remote, account, "GET", "/admin/users"), 403, "PERMISSION_DENIED")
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
        "email": "unknown@example.org",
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
    assert admin.client.get(API + "/admin/users").status_code == 401
    for _ in range(5):
        denied(call(c, view, "POST", path, fields), 401, "LOGIN_FAILED")
    blocked = call(c, view, "POST", path, fields)
    denied(blocked, 429, "RATE_LIMITED")
    assert int(blocked.headers["retry-after"]) == 30
    admin.clock.value += 30
    denied(call(c, view, "POST", path, fields), 401, "LOGIN_FAILED")
    assert int(call(c, view, "POST", path, fields).headers["retry-after"]) == 60
    assert fields["email"] not in json.dumps(admin.get("/admin/audit"))
    for _ in range(120):
        admin.app.state.identity.limits.request(admin.view["user"]["id"], "write")
    denied(admin.api("POST", "/admin/invitations"), 429, "RATE_LIMITED")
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
