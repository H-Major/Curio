"""MU-01 / MU-09. Enumerate every private operation against the network factory."""

import json
import re

import pytest
from account_client import API, LOCAL, PUBLIC, application, browser
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from db import Settings, uid
from route_access import REMOTE_BUSINESS, REMOTE_CONTROL, SYSTEM, WORKSPACE, Audience, validate

READY = API + "/health/ready"


def test_every_route_is_declared_and_denies_anonymous_access(tmp_path):
    app = application(tmp_path)
    validate(app, SYSTEM, exact=True)
    assert not SYSTEM.keys() & WORKSPACE.keys()
    with browser(app) as c:
        c.cookies.set("curio", "obsolete")
        for (method, path), permission in (WORKSPACE | SYSTEM).items():
            if permission.audience in {
                Audience.READY,
                Audience.SHELL,
                Audience.DEMO_ENTRY,
                Audience.SETUP,
                Audience.REFRESH,
            }:
                continue
            url = re.sub(r"\{[^{}]+\}", uid(), path)
            if method == "WS":
                with (
                    pytest.raises(WebSocketDisconnect),
                    c.websocket_connect(
                        "wss://localhost:8000" + url, headers={"origin": LOCAL}
                    ),
                ):
                    pytest.fail("anonymous socket accepted")
                continue
            response = c.request(method, url, headers={"origin": LOCAL})
            assert response.status_code == 401, (method, url, response.text)
            assert "set-cookie" not in response.headers
            assert response.headers["cache-control"] == "no-store"
    assert not (tmp_path / "state/learning.sqlite3").exists()


@pytest.mark.parametrize("method", ["GET", "POST", "WS", "alias", "duplicate"])
def test_unknown_registration_stops_startup(tmp_path, method):
    app = application(tmp_path)
    if method == "WS":
        app.add_api_websocket_route("/extra", lambda: None)
    elif method == "alias":
        app.mount("/files", FastAPI())
    elif method == "duplicate":
        app.add_api_route(READY, lambda: None, methods=["GET"])
    else:
        app.add_api_route("/extra", lambda: None, methods=[method])
    with (
        pytest.raises((TypeError, RuntimeError), match="ndeclared|uplicate"),
        browser(app),
    ):
        pytest.fail("started with unclassified routes")


def test_shell_csp_probe_and_no_unlisted_assets(tmp_path):
    app = application(tmp_path)
    with browser(app) as c:
        ready = c.get(READY)
        assert ready.status_code == 204 and ready.content == b""
        assert "set-cookie" not in ready.headers
        for path in (
            "/",
            "/app",
            "/login",
            "/setup",
            "/register",
            "/recover",
            f"/projects/{uid()}",
            f"/trees/{uid()}/branches/{uid()}",
        ):
            page = c.get(path)
            assert page.status_code == 200
            assert page.content == (tmp_path / "dist/index.html").read_bytes()
            csp = page.headers["content-security-policy"]
            for item in (
                "img-src 'self' data: blob: http: https:;",
                "frame-src 'self' blob:",
                "object-src 'none'",
                "frame-ancestors 'none'",
                "script-src 'self';",
                "base-uri 'none'",
            ):
                assert item in csp
            assert "unsafe-eval" not in csp
            assert page.headers["x-content-type-options"] == "nosniff"
            assert page.headers["referrer-policy"] == "no-referrer"
            assert "set-cookie" not in page.headers
        (tmp_path / "dist/assets/ui.js").write_text("changed after startup")
        assert c.get("/assets/ui.js").content == b"void 0"
        for path in (
            "/docs",
            "/redoc",
            "/openapi.json",
            "/src/main.ts",
            "/@vite/client",
            "/curio-build.json",
            "/index.html",
            "/.env",
            "/assets/new.js",
            "/projects/bad",
            "/__curio/events",
            "/api/v1/auth/session/",
        ):
            assert c.get(path).status_code == 404
        for method in ("HEAD", "OPTIONS", "POST"):
            assert c.request(method, "/", headers={"origin": LOCAL}).status_code == 404


@pytest.mark.parametrize(
    "case", ["version", "mock", "corrupt", "missing", "link", "unlisted", "traversal"]
)
def test_missing_or_untrusted_distribution_blocks_readiness(tmp_path, case):
    app = application(tmp_path)
    receipt = tmp_path / "dist/curio-build.json"
    data = json.loads(receipt.read_bytes())
    file = tmp_path / "dist/assets/ui.js"
    if case == "version":
        data["version"] = "0.0.0"
    elif case == "mock":
        data["mock"] = True
    elif case == "corrupt":
        file.write_bytes(b"changed")
    elif case == "link":
        file.rename(tmp_path / "script")
        file.symlink_to(tmp_path / "script")
    elif case == "unlisted":
        data["assets"][".env"] = "bad"
    elif case == "traversal":
        data["assets"]["assets/../index.html"] = data["assets"]["index.html"]
    receipt.write_text(json.dumps(data))
    if case == "missing":
        receipt.unlink()
    with browser(app) as c:
        assert c.get(READY).status_code == 503
        assert c.get(READY).content == b""
        assert c.get("/").status_code == 503
        assert c.get(API + "/auth/session").status_code == 503


def test_external_navigation_only_opens_public_introduction(tmp_path):
    app = application(tmp_path)
    with browser(app) as local:
        public = browser(app, "public")
        nav = {
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document",
        }
        assert local.get("/", headers=nav).status_code == 403
        assert public.get("/", headers=nav).status_code == 403
        app.state.public_allowed = lambda h: h == "chat.example.org"
        for source in ("cross-site", "same-site"):
            headers = {**nav, "Sec-Fetch-Site": source}
            assert public.get("/", headers=headers).status_code == 200
        for path in ("/app", API + "/auth/session"):
            assert public.get(path, headers=nav).status_code == 403
        for override in (
            {"Sec-Fetch-Dest": "iframe"},
            {"Sec-Fetch-Mode": "cors"},
            {"Origin": "https://other.example"},
        ):
            assert public.get("/", headers={**nav, **override}).status_code == 403
        assert public.post("/", headers={**nav, "Origin": PUBLIC}).status_code == 403


def test_entry_is_socket_bound_and_exact(tmp_path):
    app = application(tmp_path)
    with browser(app) as local:
        assert local.get(READY).status_code == 204
        assert local.get("http://localhost:8000/").status_code == 403
        assert local.get(PUBLIC + "/").status_code == 403
        assert (
            TestClient(app, base_url=LOCAL, client=("127.0.0.1", 1))
            .get("/")
            .status_code
            == 403
        )
        for host in (
            "127.0.0.1:8000",
            "192.168.1.10:8000",
            "localhost",
            "localhost:5173",
            "[::1]:8000",
        ):
            assert (
                local.get(
                    "/", headers={"host": host, "x-forwarded-host": "localhost:8000"}
                ).status_code
                == 403
            )
        for field, value in (
            ("host", "localhost:8000"),
            ("origin", LOCAL),
            ("x-session-id", "x"),
            ("x-csrf-token", "x"),
        ):
            assert (
                local.get("/", headers=[(field, value), (field, value)]).status_code
                == 403
            )
        assert (
            local.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        )
        public = browser(app, "public")
        assert public.get("/").status_code == 403
        app.state.public_allowed = lambda h: h == "chat.example.org"
        spoof = {
            "X-Forwarded-Host": "localhost:8000",
            "X-Curio-Remote": "0",
            "Forwarded": "host=localhost:8000",
        }
        assert public.get(LOCAL + "/", headers=spoof).status_code == 403
        assert public.get("/", headers=spoof).headers["strict-transport-security"]
        assert public.get(READY).status_code == 404
        assert public.get("/setup").status_code == 404
        for suffix in (":444", ".example.org", "."):
            assert public.get(PUBLIC + suffix + "/").status_code == 403
        for client, other in ((local, PUBLIC), (public, LOCAL)):
            for origin in (
                None,
                "null",
                other,
                "http://chat.example.org",
                "https://chat.example.org:8443",
            ):
                headers = {"origin": origin} if origin else {}
                assert (
                    client.post(API + "/auth/login", headers=headers).status_code == 403
                )
                with (
                    pytest.raises(WebSocketDisconnect),
                    client.websocket_connect(API + "/ws", headers=headers),
                ):
                    pytest.fail("cross-site socket accepted")


def test_exported_schema_documents_origin_and_session_proof(tmp_path):
    from schema import http_schema

    exported = http_schema(Settings(data=tmp_path))
    paths = exported["paths"]
    error = exported["components"]["schemas"]["ApiErrorPayload"]
    assert set(error["required"]) == {"code", "message", "retryable"}
    assert error["additionalProperties"] is False
    for (verb, path), rule in (SYSTEM | WORKSPACE).items():
        if verb == "WS":
            continue
        operation = paths[path][verb.lower()]
        assert operation["x-curio-audience"] == rule.audience.value
        assert operation["x-curio-reauth"] is False and not rule.recent
        if rule.audience != Audience.READY:
            statuses = {401, 403, 404, 409, 413, 415, 422, 428, 429, 503}
            if (verb, path) in WORKSPACE:
                statuses.update({410, 507})
            for status in statuses:
                content = operation["responses"][str(status)]["content"]
                payload = content["application/json"]["schema"]
                boundary = {"$ref": "#/components/schemas/ApiErrorPayload"}
                if (verb, path) in REMOTE_CONTROL or (verb, path) in REMOTE_BUSINESS:
                    assert boundary in payload["oneOf"]
                    assert {"code", "request_id"} == set(payload["oneOf"][1]["required"])
                else:
                    assert payload == boundary
        required = {
            p["name"].lower()
            for p in operation["parameters"]
            if p["in"] == "header" and p["required"]
        }
        if path in (API+"/settings", API+"/capabilities"):
            assert "x-harness-contract" in required
            if verb=="PATCH":
                assert "if-match" in required
        if rule.library:
            assert "x-library-id" in required
        if verb != "GET":
            assert {"x-csrf-token", "origin"} <= required
        if rule.audience in {
            Audience.HOST,
            Audience.ADMIN,
            Audience.OWNER,
            Audience.SESSION,
        }:
            assert "x-session-id" in required
            assert operation["security"] == [{"access": []}]
    assert paths[API + "/auth/refresh"]["post"]["security"] == [{"refresh": []}]
    assert paths[API + "/auth/login"]["post"]["security"] == [{"anonymous": []}]
    for path in (
        "/auth/register",
        "/auth/recover",
        "/admin/users",
        "/admin/invitations",
        "/security/sandbox",
    ):
        assert API + path not in paths
    assert "patch" not in paths[API + "/admin/policy"]
