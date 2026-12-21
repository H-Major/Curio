"""RM-02/07/08/09. A real pinned TLS upstream with synthetic browser traffic."""

import asyncio
import secrets

import pytest
import uvicorn
from account_client import API, LOCAL, application, browser
from fastapi import FastAPI, Request, Response, WebSocket
from starlette.websockets import WebSocketDisconnect

from api import build
from db import Fault, Settings, uid
from development import upstream_identity
from frontend import DevelopmentFrontend, ProductionFrontend
from listeners import Listener, bind

SITE = "https://curiotree-dev.localhost:8100"
WS = "wss://curiotree-dev.localhost:8100"
HMR = WS + "/__dev/hmr"
CHANNEL = HMR + "?token=aB3456789_-z"
READY = API + "/health/ready"
HEADERS = {
    "Origin": SITE,
    "Cookie": "user=private",
    "X-Session-Id": "private",
    "X-CSRF-Token": "private",
    "Referer": SITE + "/register?key=private",
    "X-Library-Id": "private",
    "X-Curio-Upstream": "private",
    "Authorization": "Bearer private",
    "X-Forwarded-Host": "private",
}


@pytest.fixture
async def upstream(tmp_path, unused_tcp_port):
    app = FastAPI()
    cert, key = upstream_identity()
    secret = secrets.token_hex(32)
    (tmp_path / "cert").write_text(cert)
    (tmp_path / "key").write_text(key)
    (tmp_path / "key").chmod(0o600)
    authority = f"127.0.0.1:{unused_tcp_port}"
    received = []

    def record(request):
        assert request.headers["host"] == authority
        assert request.headers["x-curio-upstream"] == secret
        assert "private" not in str(dict(request.headers))
        if isinstance(request, WebSocket):
            assert request.headers["origin"] == "https://" + authority
        else:
            assert "origin" not in request.headers
        received.append(request.url.path + "?" + request.url.query)

    @app.get("/{path:path}")
    async def module(path: str, request: Request):
        record(request)
        if path == "__dev/index.html":
            return Response(
                b'<script src="/__dev/@vite/client"></script>',
                media_type="text/html",
            )
        if path.endswith("missing.ts"):
            return Response("secret", status_code=404)
        if path.endswith("slow.ts"):
            await asyncio.sleep(0.25)
        if path.endswith("fallback.ts"):
            return Response("secret", media_type="text/html")
        if path.endswith("redirect.ts"):
            return Response(status_code=302, headers={"location": "/__dev/index.html"})
        if path.endswith("cookie.ts"):
            return Response(
                headers={"set-cookie": "private=1"}, media_type="text/javascript"
            )
        if path.endswith("large.ts"):
            return Response(
                headers={"content-length": str(1 << 28)}, media_type="text/javascript"
            )
        if path.endswith("truncated.ts"):
            return Response(
                "short", headers={"content-length": "500"}, media_type="text/javascript"
            )
        return Response(
            "void 0",
            media_type="text/javascript",
            headers={
                "Access-Control-Allow-Origin": "*",
                "Content-Security-Policy": "default-src *",
                "Cache-Control": "public",
            },
        )

    @app.websocket("/__dev/hmr")
    async def hmr(ws: WebSocket):
        record(ws)
        if ws.query_params.get("token") == "invalidtoken":
            await ws.close()
            return
        await ws.accept(subprotocol=ws.headers["sec-websocket-protocol"])
        if ws.headers["sec-websocket-protocol"] == "vite-ping":
            await ws.close()
            return
        try:
            while True:
                await ws.send_json(await ws.receive_json())
        except WebSocketDisconnect:
            return

    server = Listener(
        uvicorn.Config(
            app,
            lifespan="off",
            access_log=False,
            log_level="critical",
            ssl_certfile=str(tmp_path / "cert"),
            ssl_keyfile=str(tmp_path / "key"),
        )
    )
    with bind(unused_tcp_port) as sock:
        waiter = asyncio.create_task(server.serve([sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield (
                DevelopmentFrontend(port=unused_tcp_port, secret=secret, cert=cert),
                received,
            )
        finally:
            server.should_exit = True
            await asyncio.wait_for(waiter, timeout=5)


def test_production_rejects_dev_requests_and_mixed_sources(tmp_path):
    app = application(tmp_path)
    with browser(app) as client:
        assert client.get("/__dev/@vite/client").status_code == 404
        assert client.get("/__dev/hmr").status_code == 404
        assert client.get(SITE + "/").status_code == 403
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                "wss://localhost:8000/__dev/hmr?token=aB3456789_-z",
                subprotocols=["vite-hmr"],
                headers={"Origin": LOCAL},
            ),
        ):
            pytest.fail("Production accepted a Vite connection")
    with pytest.raises(ValueError):
        build(
            settings=Settings(data=tmp_path),
            dist=tmp_path,
            frontend=ProductionFrontend(tmp_path),
        )
    cert, _ = upstream_identity()
    with pytest.raises(ValueError):
        build(
            settings=Settings(data=tmp_path),
            tunnel_configured=True,
            frontend=DevelopmentFrontend(port=8000, secret="a" * 64, cert=cert),
        )


async def test_impersonated_upstream_cannot_receive_secret(
    upstream, unused_tcp_port, tmp_path
):
    _, received = upstream
    cert, _ = upstream_identity()
    provider = DevelopmentFrontend(port=unused_tcp_port, secret="d" * 64, cert=cert)
    app = build(settings=Settings(data=tmp_path / "data"), frontend=provider)
    with pytest.raises(Fault):
        async with app.router.lifespan_context(app):
            pytest.fail("An unrelated server passed the Vite handshake")
    assert not app.state.ready and not provider.ready and provider._transport is None
    assert not received and not (tmp_path / "data/system.sqlite3").exists()


async def test_development_is_same_origin_and_fail_closed(
    upstream, tmp_path, monkeypatch
):
    provider, received = upstream
    app = build(
        settings=Settings(data=tmp_path / "data", port=8100),
        frontend=provider,
        display_setup=lambda _: None,
    )

    def exercise():
        with browser(app, base=SITE) as client:
            assert client.get(READY).status_code == 204
            assert received == ["/__dev/index.html?", "/__dev/@vite/client?"]
            assert (
                client.get(
                    f"/trees/{uid()}/branches/{uid()}?key=private", headers=HEADERS
                ).status_code
                == 200
            )
            assert received[-1] == "/__dev/index.html?"
            path = "/__dev/src/App.vue?vue&type=style&index=0&scoped=01ef&lang.css"
            response = client.get(path, headers=HEADERS.copy())
            assert response.status_code == 200
            assert received[-1] == path
            assert "access-control-allow-origin" not in response.headers
            assert "script-src 'self'" in response.headers["content-security-policy"]
            assert response.headers["cache-control"] == "no-store"
            before = len(received)
            for path in (
                "/api",
                "/api/unknown",
                "/api/v1/missing",
                "/__dev/api/v1/auth/session",
                "/__dev/index.html",
                "/__dev/@fs/etc/passwd",
                "/__dev/__open-in-editor",
                "/__dev/.env",
                "/__dev/src/.env.js",
                "/__dev/src/test.ts?raw",
                "/__dev/src/test.ts?t=12&t=99",
                "/__dev/src/test.ts?token=private",
                "/__curiotree/updates",
                "/__dev/hmr",
            ):
                assert client.get(path).status_code == 404, path
            for path in (
                "/__dev/%73rc/main.ts",
                "/__dev/src/%2e%2e/main.ts",
                "/%61pi/v1/auth/session",
            ):
                assert client.get(path).status_code == 403
            assert client.get(LOCAL + "/").status_code == 403
            assert client.get("/", headers={"Origin": LOCAL}).status_code == 403
            assert (
                client.post("/__dev/src/App.vue", headers=HEADERS.copy()).status_code
                == 404
            )
            assert client.get(API + "/projects").status_code == 401
            assert client.get(API + "/auth/session").json()["state"] == "anonymous"
            assert len(received) == before
            assert client.get("/__dev/src/missing.ts").status_code == 404
            for target in ("fallback", "redirect", "cookie", "large", "truncated"):
                response = client.get(f"/__dev/src/{target}.ts")
                assert response.status_code == 503
                assert "set-cookie" not in response.headers
                assert "secret" not in response.text
                assert received[-1] == f"/__dev/src/{target}.ts?"
            assert client.get("/__dev/src/main.ts").content == b"void 0"
            with monkeypatch.context() as scoped:
                scoped.setattr("frontend._FETCH_TIMEOUT", 0.05)
                assert client.get("/__dev/src/slow.ts").status_code == 503
            before = len(received)
            provider.invalidate()
            assert client.get(READY).status_code == client.get("/").status_code == 503
            assert len(received) == before
            assert (
                client.get(API + "/auth/session").status_code == 200
            )  # still draining

    await asyncio.to_thread(exercise)
    assert not provider.ready and provider._transport is None


async def test_hmr_and_business_socket_have_separate_protocols(upstream, tmp_path):
    provider, received = upstream
    app = build(
        settings=Settings(data=tmp_path / "data", port=8100),
        frontend=provider,
        display_setup=lambda _: None,
    )

    def exercise():
        with browser(app, base=SITE) as client:
            before = len(received)
            for url, protocols, origin in (
                (CHANNEL, ["vite-hmr"], LOCAL),
                (CHANNEL, ["vite-hmr", "other"], SITE),
                (HMR, ["vite-hmr"], SITE),
                (CHANNEL, ["vite-ping"], SITE),
                (CHANNEL + "&token=a", ["vite-hmr"], SITE),
                (WS + API + "/ws", ["vite-ping"], SITE),
                (WS + API + "/ws?token=aB3456789_-z", [], SITE),
            ):
                with (
                    pytest.raises(WebSocketDisconnect),
                    client.websocket_connect(
                        url, headers={"Origin": origin}, subprotocols=protocols
                    ),
                ):
                    pytest.fail("Unexpected socket handshake")
            assert len(received) == before
            with (
                pytest.raises(WebSocketDisconnect),
                client.websocket_connect(
                    HMR + "?token=invalidtoken",
                    headers=HEADERS.copy(),
                    subprotocols=["vite-hmr"],
                ),
            ):
                pytest.fail("Accepted prior to Vite authentication")
            assert received[-1] == "/__dev/hmr?token=invalidtoken"
            with client.websocket_connect(
                HMR, headers=HEADERS.copy(), subprotocols=["vite-ping"]
            ) as ping:
                assert ping.accepted_subprotocol == "vite-ping"
                assert ping.receive()["code"] == 1000
            assert client.get("/__dev/src/App.vue").status_code == 200
            event = {
                "type": "custom",
                "event": "vite:invalidate",
                "data": {
                    "path": "/src/App.vue",
                    "firstInvalidatedBy": "/src/App.vue",
                },
            }
            for invalid in (
                {"type": "custom", "event": "vite:invoke", "data": {}},
                event | {"data": event["data"] | {"path": "/src/unknown.ts"}},
                {"type": "ping", "extra": "x" * 5000},
                b"binary",
            ):
                with client.websocket_connect(
                    CHANNEL, headers=HEADERS.copy(), subprotocols=["vite-hmr"]
                ) as ws:
                    assert ws.accepted_subprotocol == "vite-hmr"
                    ws.send_json({"type": "ping"})
                    assert ws.receive_json() == {"type": "ping"}
                    ws.send_json(event)
                    assert ws.receive_json() == event
                    if isinstance(invalid, bytes):
                        ws.send_bytes(invalid)
                    else:
                        ws.send_json(invalid)
                    assert ws.receive()["code"] == 1008
            with client.websocket_connect(
                CHANNEL, headers=HEADERS.copy(), subprotocols=["vite-hmr"]
            ) as ws:
                assert client.portal
                client.portal.call(provider.invalidate)
                assert ws.receive()["code"] == 1012

    await asyncio.to_thread(exercise)
    assert provider._sockets == 0


@pytest.mark.parametrize("revoke", [False, True])
async def test_shared_instance_preserves_site_binding_and_public_policy(
    upstream, tmp_path, revoke
):
    from account_client import bootstrap, call, initialize, login

    from identity.security import token

    provider, _ = upstream
    email = "admin@example.org"
    password = token()
    codes = []

    def exercise():
        production = application(tmp_path, display_setup=codes.append)
        with browser(production) as local:
            admin = initialize(local, codes[0], password, email)
            catalog = call(local, admin, "GET", "/projects").raise_for_status().json()
            domains = ["chat.example.org"]
            call(
                local,
                admin,
                "PUT",
                "/settings/public-domains",
                {"previous": [], "domains": domains},
            ).raise_for_status()
            policy = (
                call(local, admin, "GET", "/admin/network").raise_for_status().json()
            )
            call(
                local,
                admin,
                "PATCH",
                "/admin/network",
                {"public_access_enabled": True},
                version=policy["revision"],
            ).raise_for_status()
            public = browser(production, "public")
            remote = login(public, email, password)
            local_cookies, public_cookies = dict(local.cookies), dict(public.cookies)
            public.close()

        development = build(
            settings=Settings(data=tmp_path / "state", provider="fake", port=8100),
            frontend=provider,
            display_setup=codes.append,
        )
        with browser(development, base=SITE) as dev:
            assert len(codes) == 1
            for cookie in (local_cookies, public_cookies):
                dev.cookies.update(cookie)
                assert bootstrap(dev)["state"] == "anonymous"
                dev.cookies.clear()
            user = login(dev, email, password)
            assert user["user"] == admin["user"]
            assert user["session"]["id"] != admin["session"]["id"]
            assert (
                call(dev, user, "GET", "/projects").json()["library_id"]
                == catalog["library_id"]
            )
            dev_cookies = dict(dev.cookies)
            if revoke:
                assert call(dev, user, "POST", "/auth/logout-all").status_code == 204

        production = application(tmp_path, display_setup=codes.append)
        with browser(production) as local:
            assert len(codes) == 1
            local.cookies.update(dev_cookies)
            assert bootstrap(local)["state"] == "anonymous"
            local.cookies.clear()
            local.cookies.update(local_cookies)
            public = browser(production, "public")
            public.cookies.update(public_cookies)
            for client, previous in ((local, admin), (public, remote)):
                view = bootstrap(client)
                if revoke:
                    assert view["state"] == "anonymous"
                else:
                    assert view["session"]["id"] == previous["session"]["id"]
            public.close()

    await asyncio.to_thread(exercise)
