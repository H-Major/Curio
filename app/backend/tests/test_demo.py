"""AC-39. Exercise the public boundary with separate devices and real workspaces."""

from contextlib import contextmanager

import pytest
from account_client import PUBLIC, application, bootstrap, browser, call, initialize
from test_identity_api import Clock, denied, ok

from identity.security import token


@pytest.fixture
def site(tmp_path, monkeypatch):
    with configured(tmp_path, monkeypatch) as live:
        yield live


@contextmanager
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "vault" / "test.key"))
    codes = []
    clock = Clock()
    app = application(tmp_path, display_setup=codes.append, clock=clock)
    with browser(app) as c:
        password = token()
        view = initialize(c, codes[0], password)

        def admin(path="/admin/demo", method="GET", data=None, **headers):
            version = ok(call(c, view, "GET", "/admin/policy"))["revision"]
            return call(c, view, method, path, data, version=version, **headers)

        ok(
            admin(
                "/settings/public-domains",
                "PUT",
                {"previous": [], "domains": ["chat.example.org"]},
            )
        )
        ok(admin("/admin/network", "PATCH", {"public_access_enabled": True}))
        app.state.portal = c.portal
        yield app, admin, password


def prepare(client, key):
    return ok(
        call(client, bootstrap(client), "POST", "/auth/demo/prepare", {"key": key})
    )["intent_id"]


def enter(client, intent, switch=False):
    return call(
        client,
        bootstrap(client),
        "POST",
        "/auth/demo/enter",
        {"intent_id": intent, "confirm_switch": switch},
    )


def link(admin):
    return ok(admin("/admin/demo/link", "POST"))["url"].split("#demo=")[1]


def test_source_labels():
    from types import SimpleNamespace

    from workspaces.demo import source_tags

    for url, pin, expected in (
        ("http://[::1]:8080", None, ["local", "http"]),
        ("https://192.168.1.20", None, ["intranet"]),
        ("http://model.example.org", "pinned", ["intranet", "http"]),
        ("https://model.example.org", None, []),
    ):
        assert source_tags(SimpleNamespace(base_url=url, intranet_pin=pin)) == expected


def test_shared_link(site):
    app, admin, _ = site

    def toggle(value):
        return ok(admin("/admin/demo", "PATCH", {"enabled": value}))

    assert ok(admin())["state"] == "off"
    assert toggle(True)["state"] == "ready"
    assert "sandbox_mode" not in ok(admin())
    key = link(admin)
    a, b = browser(app, "public"), browser(app, "public")
    a.portal = b.portal = app.state.portal
    intent = prepare(a, key)
    assert bootstrap(a)["state"] == "anonymous"
    denied(enter(b, intent), 403, "DEMO_UNAVAILABLE")
    one = ok(enter(a, intent))
    denied(enter(a, intent), 403, "DEMO_UNAVAILABLE")
    two = ok(enter(b, prepare(b, key)))
    assert one["user"] == two["user"] and one["session"]["id"] != two["session"]["id"]
    assert one["user"]["role"] == "demo" and not one["user"]["email"]
    assert not one["user_access_enabled"]
    assert admin("/admin/users").status_code == 404
    for m, p in (
        ("GET", "/admin/demo"),
        ("PATCH", "/admin/demo"),
        ("POST", "/auth/password"),
        ("GET", "/auth/sessions"),
        ("GET", "/speech/model"),
        ("POST", "/speech/transcribe"),
        ("GET", "/backups"),
        ("PATCH", "/connection/fake/activation"),
        ("POST", "/usage/quota"),
    ):
        denied(call(a, one, m, p), 403, "PERMISSION_DENIED")
    lib = ok(call(a, one, "GET", "/projects"))["library_id"]
    assert (
        lib
        == ok(call(b, two, "GET", "/projects"))["library_id"]
        != ok(admin("/projects"))["library_id"]
    )
    headers = {"X-Harness-Contract": "2", "X-Library-Id": lib}
    first = ok(call(a, one, "GET", "/settings", **headers))
    saved = ok(call(a, one, "PATCH", "/settings", {"approval_mode": "manual"},
                    version=first["settings_revision"], **headers))
    assert saved["approval_mode"] == "manual"
    assert ok(call(a, one, "GET", "/settings", **headers))["approval_mode"] == "manual"
    assert ok(call(b, two, "GET", "/settings", **headers))["approval_mode"] == "auto"
    for value in (True, False):
        denied(
            admin("/admin/policy", "PATCH", {"user_access_enabled": value}),
            404,
            "NOT_FOUND",
        )
        assert bootstrap(b)["user"] == two["user"]
    previous = prepare(b, key)
    toggle(False)
    assert bootstrap(a)["state"] == bootstrap(b)["state"] == "anonymous"
    toggle(True)
    assert link(admin) == key
    denied(enter(b, previous), 403, "DEMO_UNAVAILABLE")
    live = ok(enter(a, prepare(a, key)))
    assert live["user"] == one["user"]
    ok(admin("/admin/demo/rotate", "POST"))
    assert bootstrap(a)["state"] == "anonymous"
    denied(
        call(b, bootstrap(b), "POST", "/auth/demo/prepare", {"key": key}),
        403,
        "DEMO_UNAVAILABLE",
    )
    assert link(admin) != key


def test_restart_keeps_link_workspace_and_selection(tmp_path, monkeypatch):
    with configured(tmp_path, monkeypatch) as (app, admin, _):
        path = "/admin/demo/harnesses/fake"
        ok(admin(path, "PATCH", {"enabled": True}))
        headers = {
            "X-Harness-Contract": "2",
            "X-Library-Id": ok(admin("/projects"))["library_id"],
        }
        first = ok(admin(path + "/models/query", "POST", {"limit": 1}, **headers))
        assert first["catalog"]["next_cursor"]
        pick = first["items"][0]["option_id"]
        ok(
            admin(
                path + "/models",
                "PATCH",
                {
                    "option_id": pick,
                    "catalog_revision": first["catalog"]["revision"],
                    "selected": True,
                },
                **headers,
            )
        )
        denied(
            admin(
                path + "/models/query",
                "POST",
                {"cursor": first["catalog"]["next_cursor"]},
                **headers,
            ),
            409,
            "CATALOG_CHANGED",
        )
        ok(admin("/admin/demo", "PATCH", {"enabled": True}))
        key = link(admin)
        a = browser(app, "public")
        a.portal = app.state.portal
        who = ok(enter(a, prepare(a, key)))
        projects = ok(call(a, who, "GET", "/projects"))

    restarted = application(tmp_path, clock=Clock())
    with browser(restarted, "public") as visitor:
        view = ok(enter(visitor, prepare(visitor, key)))
        assert view["user"] == who["user"]
        assert (
            ok(call(visitor, view, "GET", "/projects"))["library_id"]
            == projects["library_id"]
        )
        caps = ok(
            call(visitor, view, "GET", "/capabilities", **{"X-Harness-Contract": "2"})
        )
        assert len([m for h in caps["harnesses"] for m in h["models"]]) == 1

        # A background source refresh must reach the visitor even without an admin lease.
        with visitor.websocket_connect(
            PUBLIC.replace("https://", "wss://") + "/api/v1/ws",
            headers={"origin": PUBLIC},
        ) as socket:
            socket.send_json(
                {
                    "type": "auth",
                    "library_id": projects["library_id"],
                    "session_id": view["session"]["id"],
                    "csrf_token": view["csrf_token"],
                }
            )
            assert socket.receive_json()["type"] == "auth.ok"
            gateway = restarted.state.gateway

            def notify():
                source = gateway.connections.directory(gateway.demo.vault.owner_id)
                source.notify("fake")

            assert visitor.portal is not None
            visitor.portal.call(notify)
            socket.send_json({"type": "subscribe", "branch_ids": []})
            assert socket.receive_json()["type"] == "capabilities.changed"


def test_public_account_switch_and_expired_intent(site):
    from account_client import login

    from identity.demo import INTENT_TTL

    app, admin, password = site
    ok(admin("/admin/demo", "PATCH", {"enabled": True}))
    c = browser(app, "public")
    c.portal = app.state.portal
    original = login(c, "admin@example.org", password)
    key = link(admin)
    intent = prepare(c, key)
    denied(enter(c, intent), 409, "DEMO_SWITCH_REQUIRED")
    assert bootstrap(c) == original
    assert ok(enter(c, intent, True))["user"]["role"] == "demo"
    assert app.state.identity.by_id(original["session"]["id"])["revoked_at"]
    ok(call(c, bootstrap(c), "POST", "/auth/logout"), 204)
    intent = prepare(c, key)
    app.state.identity.clock.value += INTENT_TTL
    denied(enter(c, intent), 403, "DEMO_UNAVAILABLE")


@pytest.mark.parametrize("h", ["opencode", "codex", "antigravity", "dsh"])
def test_model_grant_and_revocation(site, monkeypatch, h):
    import asyncio

    from personal_driver import enable_driver

    from db import uid
    from isolation.decisions import check_turn
    from personal_credentials import Model, Profile, Vault

    app, admin, _ = site
    gateway = app.state.gateway
    drive = app.state.portal.call(enable_driver, app)
    monkeypatch.setattr(gateway.programs, "get", drive.programs.get)
    monkeypatch.setattr(gateway.driver, "supports", drive.supports)
    library = ok(admin("/projects"))["library_id"]
    owner = ok(admin("/auth/session"))["user"]["id"]
    store = Vault(gateway.auth.store.root, owner)
    state = store.list(h)
    if not state.enabled:
        store.set_enabled(h, True, expected_revision=state.revision)
    key = token()
    model = Model(
        id="sample",
        source="provider",
        billing="paid",
        program_fingerprint=drive.programs[h].fingerprint,
    )
    profile = Profile(
        alias="private-source",
        kind="provider",
        provider="test",
        purpose="api_key",
        models=[model],
    )
    item = store.create(h, profile, key, expected_revision=store.list(h).revision)
    if h == "opencode":
        store.create(h, profile, token(), expected_revision=store.list(h).revision)
    path = f"/admin/demo/harnesses/{h}"
    group = ok(admin(path, "PATCH", {"enabled": True}))
    headers = {"X-Harness-Contract": "2", "X-Library-Id": library}

    def choose(selected):
        rows = ok(admin(path + "/models/query", "POST", {}, **headers))
        option = rows["items"][0]
        return ok(
            admin(
                path + "/models",
                "PATCH",
                {
                    "option_id": option["option_id"],
                    "catalog_revision": rows["catalog"]["revision"],
                    "selected": selected,
                },
                **headers,
            )
        )

    assert group["state"] == "off"
    choose(True)
    ok(admin("/admin/demo", "PATCH", {"enabled": True}))
    c = browser(app, "public")
    c.portal = app.state.portal
    v = ok(enter(c, prepare(c, link(admin))))
    p = ok(call(c, v, "GET", "/projects"))
    headers2 = {"X-Harness-Contract": "2", "X-Library-Id": p["library_id"]}

    def send(method, path, body=None, **extras):
        return call(c, v, method, path, body, **headers2, **extras)

    def models():
        caps = ok(send("GET", "/capabilities"))
        assert item.connection_id not in str(caps) and "private-source" not in str(caps)
        return next(x for x in caps["harnesses"] if x["harness_id"] == h)["models"]

    [m] = models()
    if h == "antigravity":
        directory = gateway.connections.directory(owner)
        app.state.portal.call(
            directory.state, h, item.connection_id, "stale", "PROXY_UNAVAILABLE"
        )
        [stale] = models()
        assert stale["catalog_state"] == "stale" and "catalog_error" not in stale
        app.state.portal.call(directory.state, h, item.connection_id, "ready")
    if h == "opencode":
        ok(admin(path, "PATCH", {"enabled": False}))
        assert not models()
        ok(admin(path, "PATCH", {"enabled": True}))
        assert [item["id"] for item in models()] == [m["id"]]
    denied(
        send(
            "POST",
            f"/connection/{h}/models/query",
            {"view": "connection", "connection_id": item.connection_id},
        ),
        403,
        "PERMISSION_DENIED",
    )
    choice = {"model": m["id"], "effort": None, "harness_id": h}
    denied(
        send(
            "PATCH",
            "/settings",
            {
                "harness_preferences": {h: {"hidden_models": [m["id"]]}},
                "confirm_selection": choice,
            },
            version=1,
        ),
        403,
        "PERMISSION_DENIED",
    )
    ok(send("PATCH", "/settings", {"confirm_selection": choice}, version=1))
    tree = ok(
        send(
            "POST",
            "/trees",
            {"title": "T", "project_id": p["projects"][0]["id"], "harness_id": h},
            **{
                "Idempotency-Key": uid(),
                "X-Catalog-Revision": str(p["catalog_revision"]),
            },
        ),
        201,
    )
    started = asyncio.Event()

    async def generate(ctx, secret, turn):
        ctx.authorize()
        check_turn(ctx, turn)
        assert secret == key and ctx.owner == v["user"]["id"]
        turn.delta("answer")
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(gateway.driver, "generate", generate)
    branch = tree["root_branch"]["id"]
    result = ok(
        send(
            "POST",
            f"/branches/{branch}/questions",
            dict(choice, tip_version_id=None, question="hello"),
            **{"Idempotency-Key": uid()},
        ),
        202,
    )

    async def wait():
        await asyncio.wait_for(started.wait(), 3)

    assert c.portal is not None
    c.portal.call(wait)
    run = "/runs/" + result["run_id"]
    assert ok(send("GET", run))["can_cancel"]
    other = browser(app, "public")
    other.portal = c.portal
    visitor = ok(enter(other, prepare(other, link(admin))))
    assert not ok(call(other, visitor, "GET", run))["can_cancel"]
    denied(
        call(other, visitor, "POST", run + "/cancel", {"displayed_seq": 0}, **headers2),
        403,
        "PERMISSION_DENIED",
    )
    choose(False)
    assert not models()

    async def drain():
        await gateway.tasks.drain()

    c.portal.call(drain)
    assert ok(send("GET", run))["status"] == "cancelled"
    assert bootstrap(c)["state"] == "authenticated"
