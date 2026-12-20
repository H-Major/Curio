from ipaddress import IPv4Address

import catalog_client
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from workspace_client import build

import public_domains
from db import Settings

LOCAL = "http://127.0.0.1:5173"
LAN = "http://192.168.1.10:5173"
DOMAIN = "chat.example.org"
PUBLIC = f"https://{DOMAIN}"
PATH = "/api/v1/settings/public-domains"
SETTINGS = "/api/v1/settings"


def browser(data):
    cfg = Settings(data=data, lan_addresses=[IPv4Address("192.168.1.10")])
    return TestClient(build(cfg), base_url=LOCAL, headers={"origin": LOCAL})


def update(client, previous, domains):
    return client.put(PATH, json={"previous": previous, "domains": domains})


def test_local_management_validation_persistence_and_conflicts(tmp_path, monkeypatch):
    path = tmp_path / "public-domains.json"
    with browser(tmp_path) as client:
        assert client.get(PATH).status_code == 403
        client.get(SETTINGS).raise_for_status()
        assert client.get(PATH).json() == {"domains": []}
        assert client.patch(SETTINGS, json={"domains": [DOMAIN]}).status_code == 422
        for invalid in [
            "*",
            "*.example.org",
            ".example.org",
            "foo.localhost",
            "localhost",
            "example.org.",
            "example..org",
            "-bad.org",
            "a_b.org",
            "127.0.0.1",
            "127.1",
            "0x7f.0x1",
            "[::1]",
            PUBLIC,
            DOMAIN + ":443",
            DOMAIN + "/",
            "name@" + DOMAIN,
            "a" * 64 + ".org",
            "x\n.org",
            "例子.org",
            "",
        ]:
            assert update(client, [], [invalid]).status_code == 422
        assert update(client, [], [DOMAIN, DOMAIN.upper()]).status_code == 422
        assert update(client, [], [f"a{i}.org" for i in range(33)]).status_code == 422
        assert not path.exists()
        assert update(client, [], [" Chat.Example.ORG "]).json() == {
            "domains": [DOMAIN]
        }
        assert DOMAIN not in client.get(SETTINGS).text
        assert DOMAIN not in client.get("/api/v1/capabilities").text
        assert update(client, [], []).status_code == 409
        assert (
            client.put(
                PATH,
                json={"previous": [DOMAIN], "domains": []},
                headers={"x-curio-remote": "1"},
            ).status_code
            == 403
        )
        del client.headers["origin"]
        assert update(client, [DOMAIN], []).status_code == 403

    with browser(tmp_path) as client:
        client.get(SETTINGS).raise_for_status()
        assert client.get(PATH).json() == {"domains": [DOMAIN]}

        def fail(*args):
            raise OSError("private error")

        monkeypatch.setattr(public_domains, "write_private", fail)
        assert update(client, [DOMAIN], []).status_code == 503
        assert client.get(PATH).json() == {"domains": [DOMAIN]}
        assert (
            client.get(PUBLIC + SETTINGS, headers={"origin": PUBLIC}).status_code == 200
        )


def test_public_http_has_remote_permissions_and_exact_origin(tmp_path):
    with browser(tmp_path) as client:
        client.get(SETTINGS).raise_for_status()
        update(client, [], [DOMAIN, "other.example.org"]).raise_for_status()
        remote = TestClient(
            client.app, base_url=PUBLIC, headers={"x-curio-remote": "0"}
        )
        assert remote.get(PATH).status_code == 403
        result = remote.get(SETTINGS).raise_for_status()
        assert "Secure" in result.headers["set-cookie"]
        assert remote.get(PATH).status_code == 403
        assert remote.get("/api/v1/security/sandbox").status_code == 403
        assert client.get(PATH, headers={"x-curio-remote": "1"}).status_code == 403
        assert client.get(SETTINGS, headers={"origin": PUBLIC}).status_code == 403
        for origin in (
            LOCAL,
            LAN,
            "http://" + DOMAIN,
            "https://other.example.org",
            "null",
        ):
            assert remote.get(SETTINGS, headers={"origin": origin}).status_code == 403
        for host in ("sub." + DOMAIN, DOMAIN + ".other.org", DOMAIN + ":8000"):
            assert remote.get(SETTINGS, headers={"host": host}).status_code == 403
        assert (
            remote.get(SETTINGS, headers={"sec-fetch-site": "cross-site"}).status_code
            == 403
        )
        patch = {"response_verbosity": "concise"}
        assert remote.patch(SETTINGS, json=patch).status_code == 403
        remote.headers["origin"] = PUBLIC
        remote.patch(SETTINGS, json=patch).raise_for_status()
        assert update(remote, [DOMAIN, "other.example.org"], []).status_code == 403
        disable = {"lan_access_enabled": False}
        assert remote.patch(SETTINGS, json=disable).status_code == 403
        client.patch(SETTINGS, json=disable).raise_for_status()
        assert remote.get(SETTINGS).status_code == 403
        assert client.get(PATH).status_code == 200


@pytest.mark.parametrize("harness", ["antigravity", "dsh"])
def test_workspace_harness_management_requires_session_and_write_origin(
    tmp_path, harness
):
    base = f"/api/v1/connection/{harness}"
    source = {"download_source": "official"}
    pref = {"model": None, "effort": None, "hidden_models": []}
    patch = {"harness_preferences": {harness: pref}}
    with browser(tmp_path) as client:
        client.get(SETTINGS).raise_for_status()
        update(client, [], [DOMAIN]).raise_for_status()
        for host, origin in [(LOCAL, LAN), (PUBLIC, PUBLIC)]:
            remote = TestClient(
                client.app, base_url=host, headers={"x-curio-remote": "1"}
            )
            assert remote.get(base).status_code == 403
            remote.get(SETTINGS).raise_for_status()
            assert remote.get(base).headers["Cache-Control"] == "no-store"
            remote.get(base + "/versions").raise_for_status()
            for path, data in [(base + "/download-source", source), (SETTINGS, patch)]:
                assert remote.patch(path, json=data).status_code == 403
                assert (
                    remote.patch(
                        path, json=data, headers={"origin": "null"}
                    ).status_code
                    == 403
                )
            for path in (
                "/install",
                "/login/start",
                "/versions/update",
                "/models/verify",
            ):
                assert remote.post(base + path, json={}).status_code == 403
            remote.headers["origin"] = origin
            remote.patch(base + "/download-source", json=source).raise_for_status()
            remote.patch(SETTINGS, json=patch).raise_for_status()
            mixed = {"harness_preferences": {harness: pref, "opencode": pref}}
            assert remote.patch(SETTINGS, json=mixed).status_code == 403
            assert (
                remote.patch(
                    SETTINGS, json={**patch, "lan_access_enabled": False}
                ).status_code
                == 403
            )
            assert remote.get("/api/v1/connection/opencode/versions").status_code == 403
            assert remote.get("/api/v1/security/sandbox").status_code == 403
        update(client, [DOMAIN], []).raise_for_status()
        assert remote.get(base).status_code == 403
        client.patch(SETTINGS, json={"lan_access_enabled": False}).raise_for_status()
        assert client.get(base, headers={"x-curio-remote": "1"}).status_code == 403
        client.get(base).raise_for_status()


def test_revocation_only_closes_removed_hosts(tmp_path):
    with browser(tmp_path) as client:
        client.get(SETTINGS).raise_for_status()
        update(client, [], [DOMAIN]).raise_for_status()
        ws = "ws://127.0.0.1:5173/api/v1/ws"
        headers = {"host": DOMAIN, "origin": PUBLIC}
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(ws, headers={"host": DOMAIN}),
        ):
            pass
        with (
            client.websocket_connect(ws, headers=headers) as public,
            client.websocket_connect(
                ws, headers={"origin": LAN, "x-curio-remote": "1"}
            ) as lan,
        ):
            subscribe = {"type": "subscribe", "branch_ids": []}
            public.send_json(subscribe)
            assert public.receive_json()["type"] == "subscribed"
            update(client, [DOMAIN], ["new.example.org"]).raise_for_status()
            with pytest.raises(WebSocketDisconnect):
                public.receive_json()
            lan.send_json(subscribe)
            assert lan.receive_json()["type"] == "subscribed"
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(ws, headers=headers),
        ):
            pass
        assert client.get(SETTINGS, headers=headers).status_code == 403
        update(client, ["new.example.org"], []).raise_for_status()
        assert client.get(PATH).json() == {"domains": []}


def test_sync_marker_cannot_cross_or_survive_revoked_origins(tmp_path):
    with browser(tmp_path) as client:
        client.get(SETTINGS).raise_for_status()
        update(client, [], [DOMAIN]).raise_for_status()
        local = TestClient(client.app, base_url=LOCAL + "/api/v1", headers={"origin": LOCAL})
        b = catalog_client.create(local, "example")["tree"]["root_branch_id"]
        remote = TestClient(client.app, base_url=PUBLIC + "/api/v1", headers={"origin": PUBLIC})
        catalog_client.workspace(remote)
        path = f"branches/{b}/sync"
        token = remote.get(path).raise_for_status().json()["token"]
        headers = {"X-Branch-Base": token}
        assert local.get(path, headers=headers).json()["kind"] == "reset"
        assert remote.get(path, headers=headers).json()["kind"] == "same"
        update(client, [DOMAIN], []).raise_for_status()
        assert remote.get(path, headers=headers).status_code == 403
        update(client, [], [DOMAIN]).raise_for_status()
        assert remote.get(path, headers=headers).json()["kind"] == "reset"


def test_corrupt_file_fails_closed_and_can_be_replaced(tmp_path):
    (tmp_path / "public-domains.json").write_text('{"domains":[".example.org"]}')
    with browser(tmp_path) as client:
        client.get(SETTINGS).raise_for_status()
        assert client.get(PATH).json() == {"domains": []}
        assert (
            client.get(PUBLIC + SETTINGS, headers={"origin": PUBLIC}).status_code == 403
        )
        update(client, [], [DOMAIN]).raise_for_status()
