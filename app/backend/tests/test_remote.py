"""AC-51 transport, host authority and opt-in two-instance integration."""

import asyncio
import json
import os
import socket
import subprocess
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import pytest
from leased_client import accounts, isolated_owners

from db import uid
from remote.agent import version
from remote.projection import manifest
from remote.wire import Frame, Kind, Version

PROTOCOL = Path(__file__).resolve().parents[2] / "remote/protocol"


@pytest.mark.parametrize("color", [{"icon_color": None}, {}])
def test_remote_chat_candidate_without_project_color(color):
    from contracts import SessionCandidate
    from db import now
    from session_messaging.network import Peer
    from session_messaging.store import display_label

    peer = Peer(None, None, None, None)
    peer.remote, peer.machine, peer.name = uid(), uid(), "工作站"
    chat = {
        "address": uid(),
        "tree_id": uid(),
        "project_id": "chats",
        "project": "聊天",
        "name": "普通聊天",
        "device": "本机",
        "updated_at": now(),
        **color,
    }
    remote = peer.qualify(chat)
    assert SessionCandidate.model_validate(remote).icon_color is None
    # Older receivers require the field even for standalone chats.
    assert remote["icon_color"] is None
    assert display_label(remote)["remote_device"] == peer.name
    assert "remote_device" not in display_label(chat)


async def test_session_delivery_omits_model_metadata_for_older_peers(monkeypatch):
    from session_messaging.network import Peer

    peer = Peer(None, None, None, None)
    model = {"native_id": "gpt-6-luna"}
    party = {"name": "会话", "model": model, "directory_name": "market-map"}
    msg = {"source": party, "target": party, "references": [party]}
    packets = []

    async def write(packet):
        packets.append(packet["message"])
        peer.requests[packet["request"]].set_result("accepted")

    monkeypatch.setattr(peer, "write", write)
    await peer.request(operation="deliver", message=msg)
    peer.model_metadata = True
    await peer.request(operation="deliver", message=msg)
    peer.directory_names = True
    await peer.request(operation="deliver", message=msg)
    legacy = {"name": "会话"}
    with_model = dict(legacy, model=model)
    assert packets == [
        {"source": legacy, "target": legacy, "references": [legacy]},
        {"source": with_model, "target": with_model, "references": [with_model]},
        msg,
    ]
    assert msg["source"]["model"] == model


async def exercise_session_channel(a, b, branch, sender):
    from session_messaging import store
    from workspaces.tasks import Grant

    async with asyncio.timeout(6):
        while not a.jobs.network.peers or not b.jobs.network.peers:
            await asyncio.sleep(0.05)
    remote = a.library + ":" + branch
    assert remote in {r["address"] for r in await b.get("/branches")}
    run = await b.request(
        "POST",
        f"/branches/{sender}/questions",
        {
            "harness_id": "fake",
            "references": [remote],
            "question": "联系对方",
            "tip_version_id": None,
            **b.combo,
        },
        headers={"idempotency-key": uid()},
        status=202,
    )
    await b.wait_jobs()

    async def deliver(origin, dest, source, target, rid, content):
        network = origin.jobs.network
        actor = next(iter(network.peers)).actor
        reference = (await origin.get(f"/branches/{source}/references"))[0]
        grant = Grant(
            actor.user_id,
            origin.library,
            actor.role,
            actor.site.entry,
            actor.task_epoch,
            actor.access_epoch,
        )
        msg = await origin.jobs.db.call(
            store.send,
            source,
            rid,
            grant,
            {"to": reference["reference"], "content": content},
            network,
        )
        origin.jobs.mail.wake()
        async with asyncio.timeout(8):
            while True:
                state = await origin.jobs.db.read(
                    lambda d: d.get("session_mail", msg["id"])["state"]
                )
                result = await dest.jobs.db.read(
                    lambda d: d.value(
                        "SELECT r.id FROM session_mail m JOIN runs r ON r.question_version_id=m.question_id WHERE m.branch_id=? AND m.state='started'",
                        target,
                    )
                )
                if state == "sent" and result:
                    return result
                await asyncio.sleep(0.05)

    peer = next(iter(b.jobs.network.peers))
    assert await peer.needed()
    saved = peer.request
    attempts = []

    async def lose_confirmation(**params):
        result = await saved(**params)
        if params["operation"] == "deliver":
            attempts.append(params["message"]["id"])
            if len(attempts) == 1:
                raise TimeoutError
        return result

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(peer, "request", lose_confirmation)
        reply = await deliver(b, a, sender, branch, run["run_id"], "ping")
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert (
        await a.jobs.db.read(
            lambda d: d.value(
                "SELECT count(*) FROM session_mail WHERE branch_id=? AND state='started'",
                branch,
            )
        )
        == 1
    )
    await a.wait_jobs()
    answer = await deliver(a, b, branch, sender, reply, "pong")
    await b.wait_jobs()

    def revoked(d):
        ref = store.held(d, sender, b.jobs.network)[0]["reference"]
        grant = Grant(b.id, b.library, "admin", "local", peer.actor.task_epoch, 0)
        msg = store.send(
            d,
            sender,
            answer,
            grant,
            {"to": ref, "content": "cancel before delivery"},
            b.jobs.network,
        )
        d.execute("DELETE FROM session_refs WHERE id=?", ref)
        return msg["id"]

    key = await b.jobs.db.call(revoked)
    b.jobs.mail.wake()
    async with asyncio.timeout(6):
        while not await b.jobs.db.read(
            lambda d: d.value(
                "SELECT 1 FROM session_mail WHERE state='started' AND branch_id=? AND json_extract(envelope,'$.failure')=1",
                sender,
            )
        ):
            await asyncio.sleep(0.05)
    assert (
        await b.jobs.db.read(lambda d: d.get("session_mail", key)["state"]) == "failed"
    )
    assert (
        await a.jobs.db.read(
            lambda d: d.value("SELECT decision FROM session_receipts WHERE id=?", key)
        )
        == "rejected"
    )
    await b.wait_jobs()


async def test_remote_contract():
    assert manifest() == (PROTOCOL / "projection.json").read_bytes()
    assert b"/speech/" not in manifest()
    for sample in json.loads((PROTOCOL / "frames.json").read_bytes()):
        reader = asyncio.StreamReader()
        reader.feed_data(bytes.fromhex(sample["hex"]))
        reader.feed_eof()
        frame = await Frame.read(reader)
        assert frame.pack().hex() == sample["hex"]
        assert (
            frame.type == Kind(sample["type"])
            and frame.payload.hex() == sample["payload"]
        )
        assert frame.seq == sample["seq"] and frame.link_id == sample["link_id"]
        assert (
            frame.flags == sample["flags"]
            and frame.stream_id == sample["stream_id"]
            and frame.path_epoch == sample["path_epoch"]
        )
    for case in json.loads((PROTOCOL / "versions.json").read_bytes()):
        if case["valid"]:
            Version.model_validate(case["value"])
        else:
            with pytest.raises(ValueError):
                Version.model_validate(case["value"])


async def test_disabled(tmp_path):
    async with accounts(tmp_path) as (owner,):
        state = await owner.get("/remote/state")
        assert not state["enabled"] and owner.app.state.remote.agent is None
        assert state["platform"] == owner.app.state.remote.machine()["platform"]
        patch = {"if-match": f'"{state["revision"]}"'}
        await owner.request(
            "PATCH",
            "/remote/state",
            {"origin": "https://localhost/bad"},
            headers=patch,
            status=422,
        )
        state = await owner.request(
            "PATCH",
            "/remote/state",
            {"origin": "https://EXAMPLE.invalid:443/"},
            headers=patch,
        )
        assert state["origin"] == "https://example.invalid"
        assert owner.app.state.remote.agent is None
        await owner.request(
            "PATCH", "/remote/state", {"enabled": True}, headers=patch, status=409
        )
        assert owner.app.state.remote.agent is None


async def test_obsolete_relay_material_is_cleared(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with accounts(tmp_path / "host") as (device,):
        origin = "https://example.invalid"
        await configure(device, origin=origin)
        manager = device.app.state.remote
        for old in (
            {"account": {"login_id": uid()}, "material": {"pass": uid()}},
            {"pending": {"invite_code": uid()}},
        ):
            await manager.commit(manager.config, old)
            await manager.start()
            state, private = manager.storage.load()
            assert not private and not state.secret_ref
            assert state.origin == origin and not state.allow_inbound
            assert not manager.account and manager.agent is None


@asynccontextmanager
async def relay(root, network=None):
    root.mkdir(mode=0o700)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    endpoint = f"11.0.0.1:{port}" if network else f"127.0.0.1:{port}"
    origin = "https://" + endpoint
    binary = os.environ["CURIO_TEST_RELAY"]
    args = ["--config", str(root / "site.toml")]
    result = await asyncio.to_thread(
        subprocess.check_output,
        [
            binary,
            "init",
            *args,
            "--origin",
            origin,
            "--auth-mode",
            "none",
            "--listen",
            endpoint,
        ],
    )
    if network == "nat":
        config = root / "site.toml"
        config.write_text(
            config.read_text().replace(
                "stun = []",
                'stun = ["stun:11.0.0.1:3478"]\nstun_listen = "11.0.0.1:3478"',
            )
        )
    async with serve(root, port, "11.0.0.1" if network else "127.0.0.1"):
        yield {"origin": origin, "pin": json.loads(result)["fingerprint"]}


@asynccontextmanager
async def serve(root, port, address="127.0.0.1"):
    server = await asyncio.create_subprocess_exec(
        os.environ["CURIO_TEST_RELAY"], "serve", "--config", str(root / "site.toml")
    )
    try:
        async with asyncio.timeout(8):
            while server.returncode is None:
                try:
                    _, writer = await asyncio.open_connection(address, port)
                    writer.close()
                    await writer.wait_closed()
                    break
                except OSError:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("site failed to start")
        yield
    finally:
        if server.returncode is None:
            server.terminate()
        await server.wait()


LOGIN = {"username": "Test_User", "password": "test password 你好"}


async def authenticate(device, path="/remote/login", body=LOGIN):
    state = await device.get("/remote/state")
    return await device.request(
        "POST", path, body, headers={"if-match": f'"{state["revision"]}"'}
    )


async def register(device):
    assert (await device.get("/remote/meta"))["password_login"]
    state = await authenticate(
        device, "/remote/enroll", LOGIN | {"enrollment_id": uid()}
    )
    assert not state.get("account") and not state["allow_inbound"]
    state = await authenticate(device)
    assert state["account"]["username"].lower() == LOGIN["username"].lower()
    assert LOGIN["password"] not in json.dumps(
        device.app.state.remote.private, ensure_ascii=False
    )
    return state


async def configure(device, **kwargs):
    state = await device.get("/remote/state")
    return await device.request(
        "PATCH", "/remote/state", kwargs, headers={"if-match": f'"{state["revision"]}"'}
    )


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_RELAY"), reason="requires isolated Go binaries"
)
async def test_browser_code(tmp_path, monkeypatch):
    import ssl
    import time
    from datetime import datetime

    import httpx

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with relay(tmp_path / "site") as target, accounts(tmp_path / "host") as (a,):
        await configure(a, **target, enabled=True, policy={"lan": False, "p2p": False})
        state = await register(a)
        origin = target["origin"]
        path = "/remote/browser-code"
        body = {"origin": origin, "login_id": state["account"]["login_id"]}
        await a.request("POST", path, body | {"login_id": uid()}, status=409)
        await a.request("POST", path, body | {"target_machine_id": uid()}, status=409)
        response = await a.send("POST", path, body)
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        result = response.json()
        assert set(result) == {"code", "expires_at"}
        assert (
            58
            < datetime.fromisoformat(result["expires_at"]).timestamp() - time.time()
            <= 60
        )
        tls = ssl.create_default_context(cafile=tmp_path / "site/data/https.pem")
        async with httpx.AsyncClient(
            verify=tls, headers={"origin": origin}, trust_env=False
        ) as client:
            url = origin + "/relay/v1/sessions"
            data = {
                "kind": "browser_code",
                "client": "web",
                "credential": result["code"],
            }
            logged_in = await client.post(url, json=data)
            assert logged_in.status_code == 201
            assert logged_in.json()["target_machine_id"] == state["machine_id"]
            assert (
                logged_in.json()["relay_account_id"]
                == state["account"]["relay_account_id"]
            )
            assert len(logged_in.cookies) == 1
            assert not next(iter(logged_in.cookies.jar)).discard
            client.cookies.clear()
            assert (await client.post(url, json=data)).status_code == 410
        await configure(a, policy={"relay": False})
        await a.request("POST", path, body, status=403)
        await configure(a, policy={"relay": True}, allow_inbound=False)
        await a.request("POST", path, body, status=403)


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_RELAY"), reason="requires isolated Go binaries"
)
async def test_pause_resume_logout(tmp_path, monkeypatch):
    import ssl

    import httpx

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with relay(tmp_path / "site") as target, accounts(tmp_path / "host") as (a,):
        manager = a.app.state.remote
        await configure(a, **target, enabled=True, policy={"lan": False})
        first = await register(a)
        assert first["enabled"] and first["allow_inbound"]
        token = manager.private["material"]["token"]
        tls = ssl.create_default_context(cafile=tmp_path / "site/data/https.pem")
        async with httpx.AsyncClient(
            verify=tls,
            base_url=target["origin"] + "/relay/v1/",
            trust_env=False,
        ) as client:

            async def check_session(bearer, expected):
                response = await client.get(
                    "session", headers={"authorization": f"Bearer {bearer}"}
                )
                assert response.status_code == expected

            paused = await configure(a, enabled=False)
            assert not paused["allow_inbound"] and paused["status"] == "disabled"
            assert manager.agent is None
            await a.get("/remote/meta", status=403)
            assert manager.agent is None
            await check_session(token, 200)
            # Reload from the encrypted store as on startup.
            manager.private = {}
            await manager.start()
            assert manager.agent is None and not manager.config.enabled
            assert manager.account["username"] == LOGIN["username"]
            resumed = await configure(a, enabled=True)
            assert resumed["account"]["login_id"] == first["account"]["login_id"]
            assert resumed["machine_id"] == first["machine_id"]
            assert not resumed["allow_inbound"]
            assert (await a.get("/remote/sessions"))["items"]

            await configure(a, enabled=False)
            await a.request("DELETE", "/remote/session", status=204)
            assert not manager.storage.load()[1]
            assert manager.agent is None and manager.status == "disabled"
            await check_session(token, 401)

            await configure(a, enabled=True)
            await authenticate(a)
            token = manager.private["material"]["token"]
            await configure(a, enabled=False)
            changed = await configure(a, origin="https://example.invalid")
            assert "account" not in changed and manager.agent is None
            await check_session(token, 401)


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_RELAY"), reason="requires isolated Go binaries"
)
async def test_link(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with (
        relay(tmp_path / "site") as target,
        isolated_owners(tmp_path / "local", monkeypatch) as (a, _other, b),
    ):
        for device in (a, b):
            probe = await device.request("POST", "/remote/probe", target)
            assert probe["meta"]["health"] == "ready"
            await configure(
                device, **target, enabled=True, policy={"lan": False, "p2p": False}
            )
        astate = await register(a)
        assert "token" not in astate["account"]
        bstate = await authenticate(b)
        assert bstate["enabled"] and bstate["allow_inbound"]
        async with asyncio.timeout(10):
            while not (
                (await b.get("/remote/machines"))["items"]
                and (await a.get("/remote/machines"))["items"]
            ):
                await asyncio.sleep(0.15)
        vid = uid()
        link = await b.request(
            "POST",
            "/remote/links",
            {"view_id": vid, "machine_id": astate["machine_id"], "version": version()},
            status=202,
        )
        path = "/remote/links/" + link["link_id"]
        view = {"x-curio-view": vid}
        async with asyncio.timeout(10):
            while True:
                state = await b.get(path, headers=view)
                if state["state"] == "ready":
                    break
                await asyncio.sleep(0.2)
        assert state["mode"] == "relay"
        info = await b.get(path + "/workspace", headers=view)
        assert info["library_id"] == a.library
        assert "host.manage" not in info["permissions"]
        await b.get(path + "/workspace", headers={"x-curio-view": uid()}, status=410)
        route = path + "/api/v1"
        headers = {"x-library-id": a.library, **view}
        projects = await b.get(route + "/projects", headers=headers)
        assert projects["projects"][0]["id"] == a.project
        await b.get(route + "/projects", headers=view, status=409)
        await b.get(route + "/admin/network", headers=headers, status=404)
        _, project_branch = await a.tree()
        chat = await a.request(
            "POST",
            "/trees",
            {
                "project_id": "chats",
                "title": "新建对话",
                "reuse_blank": True,
                "harness_id": "fake",
            },
            headers={
                "idempotency-key": uid(),
                "x-catalog-revision": str((await a.get("/projects"))["catalog_revision"]),
            },
            status=201,
        )
        branch = chat["root_branch"]["id"]
        payload = {
            "question": "on the relay",
            "tip_version_id": None,
            "harness_id": "fake",
            **a.combo,
        }
        key = uid()
        sent = await b.request(
            "POST",
            route + f"/branches/{branch}/questions",
            payload,
            headers=headers | {"idempotency-key": key},
            status=202,
        )
        await a.wait_jobs()
        run = await b.get(route + "/runs/" + sent["run_id"], headers=headers)
        assert run["status"] == "completed"
        sync = await b.get(
            route + f"/branches/{branch}/sync?mode=tail", headers=headers
        )
        assert sync["library_id"] == a.library
        _, local = await b.tree()
        devices = {
            "peers": [
                {"machine": astate["machine_id"], "library": a.library},
                {"machine": bstate["machine_id"], "library": b.library},
            ]
        }
        rows = await b.request("POST", "/branches", devices)
        colors = {r["address"]: r["icon_color"] for r in rows}
        assert colors[local]
        assert (
            colors[a.library + ":" + project_branch]
            == projects["projects"][0]["icon_color"]
        )
        assert colors[a.library + ":" + branch] is None
        projected = await b.request("POST", route + "/branches", devices, headers=headers)
        assert {branch, project_branch, b.library + ":" + local} <= {
            r["address"] for r in projected
        }
        await exercise_session_channel(a, b, branch, local)
        updated = await b.request(
            "PATCH",
            path + "/host",
            {"name": "renamed"},
            headers=view | {"if-match": f'"{info["management_revision"]}"'},
        )
        assert updated["machine"]["name"] == "renamed"
        await b.request("DELETE", path, headers=view, status=204)
        # A separate host-to-host channel can survive the browser connection.
        candidates = await b.request(
            "POST",
            "/branches",
            {"peers": [{"machine": astate["machine_id"], "library": a.library}]},
        )
        assert any(t["address"] == a.library + ":" + branch for t in candidates)
        await configure(a, allow_inbound=False)
        assert not a.app.state.remote.inbound
        assert (await a.get("/projects"))["library_id"] == a.library


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_RELAY"), reason="requires isolated Go binaries"
)
async def test_portal(tmp_path, monkeypatch):
    """Use real TLS, web login, projected writes and a business WebSocket."""
    import ssl

    import httpx
    import websockets
    from websockets.typing import Origin

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with relay(tmp_path / "site") as target, accounts(tmp_path / "host") as (a,):
        # Keep the synthetic answer active for multiple timeline flushes.
        a.jobs.providers["fake"].delay = a.jobs.cfg.flush_interval
        await configure(a, **target, enabled=True, policy={"lan": False})
        await register(a)
        state = await configure(a, allow_inbound=True)
        origin = target["origin"]
        tls = ssl.create_default_context(cafile=tmp_path / "site/data/https.pem")
        async with httpx.AsyncClient(
            verify=tls,
            base_url=origin + "/relay/v1/",
            headers={"origin": origin},
            trust_env=False,
        ) as client:
            login = (
                (
                    await client.post(
                        "sessions",
                        json=LOGIN | {"client": "web"},
                    )
                )
                .raise_for_status()
                .json()
            )
            view = uid()
            client.headers.update(
                {
                    "x-session-id": login["login_id"],
                    "x-csrf-token": login["csrf_token"],
                    "x-curio-view": view,
                }
            )
            async with asyncio.timeout(10):
                while (
                    not (await client.get("machines"))
                    .raise_for_status()
                    .json()["items"]
                ):
                    await asyncio.sleep(0.1)
            request = {
                "view_id": view,
                "machine_id": state["machine_id"],
                "version": version(),
            }
            await configure(a, policy={"relay": False})
            async with asyncio.timeout(4):
                while (await client.get("machines")).json()["items"][0]["policy"][
                    "relay"
                ]:
                    await asyncio.sleep(0.05)
            assert (await client.post("links", json=request)).status_code == 404
            await configure(a, policy={"relay": True})
            async with asyncio.timeout(4):
                while not (await client.get("machines")).json()["items"][0]["policy"][
                    "relay"
                ]:
                    await asyncio.sleep(0.05)
            link = (await client.post("links", json=request)).raise_for_status().json()
            path = "links/" + link["link_id"]
            async with asyncio.timeout(10):
                while (await client.get(path)).raise_for_status().json()[
                    "state"
                ] != "ready":
                    await asyncio.sleep(0.1)
            info = (await client.get(path + "/workspace")).raise_for_status().json()
            assert info["library_id"] == a.library and "token" not in info
            client.headers.update(
                {"x-library-id": a.library, "x-harness-contract": "2"}
            )
            path += "/api/v1"
            projects = (await client.get(path + "/projects")).raise_for_status().json()
            tree = (
                (
                    await client.post(
                        path + "/trees",
                        json={
                            "project_id": projects["projects"][0]["id"],
                            "title": "Test",
                            "harness_id": "fake",
                        },
                        headers={
                            "x-catalog-revision": str(projects["catalog_revision"]),
                            "idempotency-key": uid(),
                        },
                    )
                )
                .raise_for_status()
                .json()
            )
            branch = tree["root_branch"]["id"]
            url = origin.replace("https:", "wss:") + "/relay/v1/" + path + "/ws"
            cookie = "; ".join(k + "=" + v for k, v in client.cookies.items())
            async with (
                asyncio.timeout(16),
                websockets.connect(
                    url,
                    ssl=tls,
                    origin=Origin(origin),
                    proxy=None,
                    additional_headers={"cookie": cookie},
                ) as ws,
            ):
                await ws.send(
                    json.dumps(
                        {
                            "type": "auth",
                            "session_id": login["login_id"],
                            "csrf_token": login["csrf_token"],
                            "library_id": a.library,
                            "view_id": view,
                            "machine_activity": 1,
                        }
                    )
                )
                assert json.loads(await ws.recv())["type"] == "auth.ok"
                await ws.send(json.dumps({"type": "subscribe", "branch_ids": [branch]}))
                while json.loads(await ws.recv())["type"] != "subscribed":
                    pass
                key = uid()
                question = path + "/branches/" + branch
                sent = (
                    (
                        await client.post(
                            question + "/questions",
                            json={
                                "question": "hello",
                                "tip_version_id": None,
                                "harness_id": "fake",
                                **a.combo,
                            },
                            headers={"idempotency-key": key},
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                receipt = (
                    (
                        await client.post(
                            question + "/receipt",
                            json={"operation": "questions"},
                            headers={"idempotency-key": key},
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert (
                    receipt["status"] == "accepted"
                    and receipt["receipt"]["run_id"] == sent["run_id"]
                )
                pieces = []
                while True:
                    e = json.loads(await ws.recv())
                    if (
                        e["type"] == "timeline.batch"
                        and e["execution_id"] == sent["run_id"]
                    ):
                        for change in e["changes"]:
                            if change["type"] == "text.delta":
                                pieces.append(change["body"]["append"])
                            if change["type"] == "text.closed":
                                assert change["body"]["text"].startswith(
                                    "".join(pieces)
                                )
                                pieces.append(
                                    change["body"]["text"][len("".join(pieces)) :]
                                )
                    elif (
                        e.get("run_id") == sent["run_id"]
                        and e["type"] == "run.status"
                        and e["status"] == "completed"
                    ):
                        break
                run = (
                    (await client.get(path + "/runs/" + sent["run_id"]))
                    .raise_for_status()
                    .json()
                )
                assert len(pieces) > 1 and "".join(pieces) == run["text"]
                assert (
                    e["completed_version_id"]
                    == run["answer_version_id"]
                    != run["message_id"]
                )
            await a.wait_jobs()
            draft = await a.draft(branch)
            data = b"hello stream\n" * 8000
            upload = await a.reserve(draft, len(data))
            result = await client.put(
                path + upload + "/content",
                content=data,
                headers={"content-type": "application/octet-stream"},
            )
            attachment = result.raise_for_status().json()["attachment"]["attachment_id"]
            content = (
                await client.get(
                    f"{question}/attachments/{attachment}/content?draft_id={draft}"
                )
            ).raise_for_status()
            assert content.content == data

            if os.name == "posix":
                monkeypatch.delenv("CURIO_DEVELOPMENT_USER", raising=False)
                root = tmp_path / "workspace"
                root.mkdir()
                (root / "note.txt").write_text("local fixture", encoding="utf-8")
                catalog = (
                    (await client.get(path + "/projects")).raise_for_status().json()
                )
                created = (
                    (
                        await client.post(
                            path + "/projects",
                            json={
                                "title": "relay development",
                                "working_directory": str(root),
                            },
                            headers={
                                "idempotency-key": uid(),
                                "x-catalog-revision": str(catalog["catalog_revision"]),
                            },
                        )
                    )
                    .raise_for_status()
                    .json()["project"]
                )
                directory = {
                    "project_id": created["id"],
                    "development_id": created["development"]["id"],
                }
                read = (
                    (
                        await client.post(
                            path + "/development/files",
                            json=dict(directory, action="read", path="note.txt"),
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                assert read["text"] == "local fixture"
                terminals = path + "/development/terminals"
                job = (
                    (
                        await client.post(
                            terminals,
                            json=dict(
                                directory,
                                action="start",
                                key=uid(),
                                command="printf relay-terminal",
                            ),
                        )
                    )
                    .raise_for_status()
                    .json()
                )
                endpoint = terminals + "/" + job["id"] + "/io"
                cursor = 0
                output = ""
                async with asyncio.timeout(8):
                    while True:
                        result = await client.post(
                            endpoint,
                            json={"action": "read", "wait": True, "cursor": cursor},
                        )
                        page = result.raise_for_status().json()
                        assert page["cursor"] >= cursor
                        cursor = page["cursor"]
                        output += page["data"]
                        if page["done"]:
                            break
                assert output.strip() == "relay-terminal"


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_LAN"),
    reason="requires multicast and two isolated native nodes",
)
async def test_offline_lan(tmp_path, monkeypatch):
    import ssl

    import httpx

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with isolated_owners(tmp_path / "local", monkeypatch) as (a, _, b):
        async with relay(tmp_path / "site") as target:
            for device in (a, b):
                await configure(device, **target, enabled=True)
            await register(a)
            await authenticate(b)
            async with asyncio.timeout(8):
                for d in (a, b):
                    while not d.app.state.remote.private.get("material", {}).get(
                        "direct_leaf"
                    ):
                        await asyncio.sleep(0.1)
            revoked = b.app.state.remote.account["login_id"]
            for d in (a, b):
                await d.app.state.remote.detach()
        # Both proxies restart with no access to the site and no previous peer.
        for d in (a, b):
            manager = d.app.state.remote
            manager.config, manager.private = manager.storage.load()
            await manager.ensure()
        astate = await configure(a, allow_inbound=True)
        async with asyncio.timeout(14):
            while not (await b.get("/remote/machines"))["items"]:
                await asyncio.sleep(0.3)
        vid = uid()
        link = await b.request(
            "POST",
            "/remote/links",
            {"view_id": vid, "machine_id": astate["machine_id"], "version": version()},
            status=202,
        )
        path = "/remote/links/" + link["link_id"]
        view = {"x-curio-view": vid}
        async with asyncio.timeout(9):
            while True:
                state = await b.get(path, headers=view)
                if state["state"] == "ready":
                    break
                await asyncio.sleep(0.2)
        assert state["mode"] == "lan"
        projects = await b.get(
            path + "/api/v1/projects", headers=view | {"x-library-id": a.library}
        )
        assert projects["projects"][0]["id"] == a.project
        # Revoke an old login while both nodes are still off the control channel.
        site = tmp_path / "site"
        tls = ssl.create_default_context(cafile=site / "data/https.pem")
        origin = target["origin"]
        async with (
            serve(site, int(origin.rsplit(":", 1)[1])),
            httpx.AsyncClient(
                verify=tls,
                base_url=origin + "/relay/v1/",
                headers={"origin": origin},
                trust_env=False,
            ) as web,
        ):
            login = (
                (
                    await web.post(
                        "sessions",
                        json=LOGIN | {"client": "web"},
                    )
                )
                .raise_for_status()
                .json()
            )
            web.headers.update(
                {"x-session-id": login["login_id"], "x-csrf-token": login["csrf_token"]}
            )
            (await web.delete("sessions/" + revoked)).raise_for_status()
            manager = a.app.state.remote
            async with asyncio.timeout(40):
                while (
                    not manager.revoked(revoked)
                    or manager.inbound
                    or b.app.state.remote.account
                ):
                    await asyncio.sleep(0.1)
            old = manager.agent
            old.process.kill()
            async with asyncio.timeout(10):
                while (
                    not manager.agent
                    or manager.agent is old
                    or manager.status != "online"
                ):
                    await asyncio.sleep(0.1)
            assert manager.revoked(revoked)
            _, private = manager.storage.load()
            assert revoked in {i["login_id"] for i in private["revocations"]["items"]}
            assert manager.account["login_id"] == astate["account"]["login_id"]


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_LONG_UPLOAD"), reason="opt-in 300 second RC-09"
)
async def test_long_upload(tmp_path, monkeypatch):
    """Real IPC/WSS transfer at an account-wide 32 KiB/s, including stale scans."""
    import time

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with (
        relay(tmp_path / "site") as target,
        isolated_owners(tmp_path / "local", monkeypatch) as (a, _, b),
    ):
        for device in (a, b):
            await configure(
                device, **target, enabled=True, policy={"lan": False, "p2p": False}
            )
        await register(a)
        await authenticate(b)
        state = await configure(a, allow_inbound=True)
        async with asyncio.timeout(10):
            while not (await b.get("/remote/machines"))["items"]:
                await asyncio.sleep(0.15)
        vid = uid()
        link = await b.request(
            "POST",
            "/remote/links",
            {"view_id": vid, "machine_id": state["machine_id"], "version": version()},
            status=202,
        )
        path = "/remote/links/" + link["link_id"]
        headers = {"x-curio-view": vid, "x-library-id": a.library}
        async with asyncio.timeout(10):
            while (await b.get(path, headers=headers))["state"] != "ready":
                await asyncio.sleep(0.2)
        path += "/api/v1"
        _, branch = await a.tree()
        draft = await a.draft(branch)
        big = b"A" * (10 * 1024**2)
        small = b"B" * (96 * 1024)

        async def upload(data, name):
            slot = await a.reserve(draft, len(data), name=name)
            response = await b.send(
                "PUT",
                path + slot + "/content",
                content=data,
                headers=headers | {"content-type": "application/octet-stream"},
            )
            assert response.status_code == 200, response.status_code
            item = response.json()["attachment"]["attachment_id"]
            local = await a.send(
                "GET", f"/branches/{branch}/attachments/{item}/content?draft_id={draft}"
            )
            assert local.content == data

        await asyncio.to_thread(
            subprocess.check_output,
            [
                os.environ["CURIO_TEST_RELAY"],
                "account",
                "plan",
                "--config",
                str(tmp_path / "site/site.toml"),
                "--id",
                state["account"]["relay_account_id"],
                "--monthly-bytes",
                "65536",
                "--overage-bytes-per-second",
                "32768",
            ],
        )
        started = time.monotonic()
        async with asyncio.timeout(480), asyncio.TaskGroup() as group:
            first = group.create_task(upload(big, "big.txt"))
            await asyncio.sleep(3)
            second = group.create_task(upload(small, "small.txt"))
            size = 0
            while not first.done():
                async with asyncio.timeout(10):
                    current = await b.get(
                        path + f"/branches/{branch}/sync?mode=tail", headers=headers
                    )
                    assert current["library_id"] == a.library
                await asyncio.sleep(10)
                if not first.done():
                    now = max(
                        p.stat().st_size for p in a.workspace.store.active_temporaries()
                    )
                    assert now > size
                    size = now
                    print(
                        f"progress {time.monotonic() - started:.1f}s {size} bytes, second={second.done()}",
                        flush=True,
                    )
            assert second.done() and time.monotonic() - started > 300


@pytest.mark.skipif(
    not os.getenv("CURIO_TEST_LAN"),
    reason="requires two Go nodes, a relay and an active private interface",
)
async def test_path_resume(tmp_path, monkeypatch):
    """One real grant and mailbox across relay → direct → relay."""
    network = os.getenv("CURIO_TEST_NETWORK")
    direct = "p2p" if network else "lan"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "keys"))
    async with (
        AsyncExitStack() as stack,
        isolated_owners(tmp_path / "local", monkeypatch) as (a, _, b),
    ):
        target = await stack.enter_async_context(relay(tmp_path / "site", network))
        admin = None
        if network:
            import secrets
            import ssl

            import httpx

            monkeypatch.syspath_prepend(str(PROTOCOL.parent / "tests"))
            from relay_queue import claim_key

            origin = target["origin"]
            admin = await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=origin + "/admin/api/",
                    verify=ssl.create_default_context(
                        cafile=tmp_path / "site/data/https.pem"
                    ),
                    headers={"Origin": origin},
                    trust_env=False,
                )
            )
            claim = claim_key(
                os.environ["CURIO_TEST_RELAY"],
                ["--config", str(tmp_path / "site/site.toml")],
            )
            response = await admin.post(
                "register",
                json={
                    "Key": claim,
                    "Name": "fixture",
                    "Password": secrets.token_urlsafe(24),
                },
            )
            admin.headers["X-Curio-Admin"] = response.raise_for_status().json()["token"]

        async def check_admin_path(expected):
            if not admin:
                return
            async with asyncio.timeout(4):
                while True:
                    response = await admin.post("snapshot", json={"Section": "live"})
                    rows = response.raise_for_status().json()["live"]
                    paths = [r for r in rows if r["Kind"] in {"lan", "p2p", "active"}]
                    if [r["Kind"] for r in paths] == [expected]:
                        devices = {r["ID"] for r in rows if r["Kind"] == "node"}
                        assert {paths[0]["Source"], paths[0]["Target"]} == devices
                        assert paths[0]["Username"].lower() == LOGIN["username"].lower()
                        return
                    await asyncio.sleep(0.15)

        for i, device in enumerate((a, b), 1):
            if network:
                monkeypatch.setenv("CURIO_LINK_PATH", f"/run/link{i}")
            await configure(
                device,
                **target,
                enabled=True,
                policy={
                    "lan": network == "ipv6" and i == 2,
                    "p2p": network != "ipv6" or i == 1,
                },
            )
        host = await register(a)
        await authenticate(b)
        async with asyncio.timeout(8):
            while not (await b.get("/remote/machines"))["items"]:
                await asyncio.sleep(0.1)

        def usage():
            return json.loads(
                subprocess.check_output(
                    [
                        os.environ["CURIO_TEST_RELAY"],
                        "account",
                        "usage",
                        "--config",
                        str(tmp_path / "site/site.toml"),
                        "--id",
                        host["account"]["relay_account_id"],
                    ]
                )
            )

        vid = uid()
        view = {"x-curio-view": vid}
        headers = view | {"x-library-id": a.library}

        async def open_link():
            link = await b.request(
                "POST",
                "/remote/links",
                {
                    "view_id": vid,
                    "machine_id": host["machine_id"],
                    "version": version(),
                },
                status=202,
            )
            return link["link_id"]

        async def wait(epoch, mode, release=False):
            async with asyncio.timeout(12):
                while True:
                    data = await b.get(path, headers=view)
                    if (
                        data["state"] == "ready"
                        and data.get("path_epoch") == epoch
                        and data["mode"] == mode
                        and (not release or data.get("relay_release") == "confirmed")
                    ):
                        return data
                    await asyncio.sleep(0.1)

        link = await open_link()
        path = "/remote/links/" + link
        await wait(1, "relay")
        await check_admin_path("active")
        await b.get(path + "/workspace", headers=view)
        grant = a.app.state.remote.inbound[link]
        out = b.app.state.remote.outbound[link]
        async with asyncio.timeout(3):
            while not out.messaging:
                await asyncio.sleep(0.05)
        channel = out.messaging
        _, branch = await a.tree()
        draft = await a.draft(branch)
        payload = b"curio-path-resume" * 32768
        slot = await a.reserve(draft, len(payload), name="p2p.txt")
        started, finish = asyncio.Event(), asyncio.Event()

        async def body():
            yield payload[:32768]
            started.set()
            await finish.wait()
            yield payload[32768:]

        upload = asyncio.create_task(
            b.send(
                "PUT",
                path + "/api/v1" + slot + "/content",
                content=body(),
                headers=headers
                | {
                    "content-type": "application/octet-stream",
                    "content-length": str(len(payload)),
                },
            )
        )
        await asyncio.wait_for(started.wait(), 5)
        if network == "nat":
            assert (await b.request("POST", "/remote/probe", target))[
                "stun_status"
            ] == "available"
            await asyncio.to_thread(Path("/run/curio-udp").write_text, "ready\n")
        else:
            await configure(a, policy={"lan": not network})
            await configure(b, policy={"lan": not network, "p2p": True})
            await b.request(
                "POST", path + "/actions", {"action": "probe"}, headers=view, status=202
            )
        state = await wait(2, direct, True)
        await check_admin_path(direct)
        assert state["direct_stats"]["first_direct"] == 0
        start = usage()
        assert start["active"] == start["waiting"] == 0 and start["used_bytes"] > 0
        finish.set()
        response = await asyncio.wait_for(upload, 8)
        assert response.status_code == 200
        item = response.json()["attachment"]["attachment_id"]
        download = await b.send(
            "GET",
            path
            + f"/api/v1/branches/{branch}/attachments/{item}/content?draft_id={draft}",
            headers=headers,
        )
        assert download.content == payload
        async with asyncio.timeout(4):
            while True:
                stats = (await b.get(path, headers=view))["direct_stats"]
                if stats.get("peer_tx_bytes", 0) >= len(payload):
                    break
                await asyncio.sleep(0.05)
        assert stats["tx_bytes"] >= len(payload) - 32768
        for _ in range(4):
            projects = await b.get(path + "/api/v1/projects", headers=headers)
            assert projects["projects"][0]["id"] == a.project
        assert usage()["used_bytes"] == start["used_bytes"]
        assert grant.epoch == 2 and out.messaging is channel

        await configure(b, policy={"lan": False, "p2p": False})
        await wait(3, "relay")
        await check_admin_path("active")
        assert a.app.state.remote.inbound[link] is grant and grant.epoch == 3
        assert out.messaging is channel
        await b.get(path + "/api/v1/projects", headers=headers)
        assert usage()["used_bytes"] > start["used_bytes"]
        await b.request("DELETE", path, headers=view, status=204)

        if network == "ipv6":
            await configure(a, policy={"relay": False})
            async with asyncio.timeout(4):
                while (await b.get("/remote/machines"))["items"][0]["policy"]["relay"]:
                    await asyncio.sleep(0.05)
        await configure(
            b, policy={"lan": not network, "p2p": True, "relay": network == "ipv6"}
        )
        start = usage()
        link = await open_link()
        path = "/remote/links/" + link
        assert (await wait(1, direct))["direct_stats"]["first_direct"] == 1
        await b.get(path + "/workspace", headers=view)
        await b.get(path + "/api/v1/projects", headers=headers)
        end = usage()
        assert end["active"] == end["waiting"] == 0
        assert end["used_bytes"] == start["used_bytes"]
        await stack.aclose()
        async with asyncio.timeout(4):
            while (await b.get("/remote/machines"))["signal_ready"]:
                await asyncio.sleep(0.05)
        await b.get(path + "/api/v1/projects", headers=headers)
        await configure(a, allow_inbound=False)
        assert not a.app.state.remote.inbound
