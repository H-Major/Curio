"""Production entry to real account workspaces, using only a temporary app and Fake."""

import asyncio

import pytest
from account_client import LOCAL, application, bootstrap, browser, call, initialize
from starlette.websockets import WebSocketDisconnect

from db import uid
from identity.security import token

WS = "wss://localhost:8000/api/v1/ws"


@pytest.mark.parametrize("https", [False, True])
def test_same_origin_cookie_and_first_frame_precede_data_and_revoke(tmp_path, https):
    app = application(tmp_path, https=https)
    origin = LOCAL if https else "http://localhost:8000"
    socket = WS if https else WS.replace("wss:", "ws:")
    with browser(app, base=origin) as client:
        if https:
            view = initialize(client, token())
        else:
            view = call(client, bootstrap(client), "POST", "/auth/local").raise_for_status().json()
        directory = call(client, view, "GET", "/projects").raise_for_status().json()
        lib = directory["library_id"]
        proof = {
            "type": "auth",
            "library_id": lib,
            "session_id": view["session"]["id"],
            "csrf_token": view["csrf_token"],
        }
        for target, headers in [
            (socket, {}),
            (socket, {"origin": "https://untrusted.example"}),
            (socket + "?ticket=rejected", {"origin": origin}),
            (socket, {"origin": origin, "sec-websocket-protocol": "forbidden"}),
        ]:
            with (
                pytest.raises(WebSocketDisconnect),
                client.websocket_connect(target, headers=headers),
            ):
                pytest.fail("handshake accepted")
        with client.websocket_connect(socket, headers={"origin": origin}) as ws:
            ws.send_json({**proof, "csrf_token": "invalid"})
            assert ws.receive()["code"] == 4403
        with client.websocket_connect(socket, headers={"origin": origin}) as ws:
            ws.send_json(proof)
            assert ws.receive_json() == {
                "type": "auth.ok",
                "branch_viewing": 1,
                "question_queue": 1,
                "library_id": lib,
            }
            ws.send_json({"type": "subscribe", "branch_ids": [uid()]})
            assert ws.receive_json() == {"type": "subscribed", "branch_ids": []}
            assert call(client, view, "POST", "/auth/logout").status_code == 204
            assert ws.receive()["code"] == 4401
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(socket, headers={"origin": origin}),
        ):
            pytest.fail("logged-out socket accepted")


def test_real_workspace_streaming_status_and_paired_restore(tmp_path):
    app = application(tmp_path)
    with browser(app) as client:
        view = initialize(client, token())
        directory = call(client, view, "GET", "/projects").raise_for_status().json()
        lib = directory["library_id"]
        headers = {"x-library-id": lib}
        changed = call(
            client,
            view,
            "PATCH",
            "/settings",
            {"confirm_selection":{"harness_id":"fake","model": "gpt-6-luna", "effort": "low"}},version=1, **{"x-harness-contract":"2"},
            **headers,
        )
        assert changed.status_code == 200, changed.text
        result = call(
            client,
            view,
            "POST",
            "/trees",
            {
                "project_id": directory["projects"][0]["id"],
                "title": "实时",
                "harness_id": "fake",
            },
            **headers,
            **{
                "x-catalog-revision": str(directory["catalog_revision"]),
                "idempotency-key": uid(),
            },
        )
        assert result.status_code == 201, result.text
        branch = result.json()["root_branch"]["id"]
        backup = (
            call(client, view, "POST", "/backups", **headers)
            .raise_for_status()
            .json()["id"]
        )
        with client.websocket_connect(WS, headers={"origin": LOCAL}) as ws:
            ws.send_json(
                {
                    "type": "auth",
                    "library_id": lib,
                    "session_id": view["session"]["id"],
                    "csrf_token": view["csrf_token"],
                }
            )
            assert ws.receive_json() == {
                "type": "auth.ok",
                "branch_viewing": 1,
                "question_queue": 1,
                "library_id": lib,
            }
            ws.send_json({"type": "subscribe", "branch_ids": [uid(), branch]})
            assert ws.receive_json() == {"type": "subscribed", "branch_ids": [branch]}
            submit = call(
                client,
                view,
                "POST",
                f"/branches/{branch}/questions",
                {
                    "question": "test",
                    "harness_id": "fake",
                    "tip_version_id": None,
                    "model": "gpt-6-luna",
                    "effort": "low",
                },
                **headers,
                **{"idempotency-key": uid()},
            )
            assert submit.status_code == 202, submit.text
            run_id = submit.json()["run_id"]
            pieces = []
            cursor = 0
            seq = 0
            while True:
                event = ws.receive_json()
                if (
                    event["type"] == "timeline.batch"
                    and event["execution_id"] == run_id
                ):
                    assert event["from_cursor"] == cursor
                    cursor = event["to_cursor"]
                    for change in event["changes"]:
                        if change["type"] == "text.delta":
                            pieces.append(change["body"]["append"])
                        if change["type"] == "text.closed":
                            assert change["body"]["text"].startswith("".join(pieces))
                            pieces.append(
                                change["body"]["text"][len("".join(pieces)) :]
                            )
                if "run_id" not in event:
                    continue
                assert event["run_id"] == run_id and event["branch_id"] == branch
                assert seq < event["seq"]
                seq = event["seq"]
                assert event["type"] not in ("run.delta", "run.replace")
                if event["type"] == "run.status" and event["status"] not in (
                    "queued",
                    "running",
                ):
                    assert event["status"] == "completed"
                    break
            snapshot = (
                call(client, view, "GET", "/runs/" + run_id, **headers)
                .raise_for_status()
                .json()
            )
            assert pieces and "".join(pieces) == snapshot["text"]
            timeline = (
                call(client, view, "GET", f"/executions/{run_id}/timeline", **headers)
                .raise_for_status()
                .json()
            )
            assert timeline["cursor"] == cursor and timeline["head"]["phase"] == "ended"
            assert timeline["items"][0]["body"]["text"] == snapshot["text"]
            assert not timeline["head"]["ticking"]
            assert snapshot["status"] == "completed"
            assert snapshot["answer_version_id"] == event["completed_version_id"]
            assert snapshot["message_id"] != snapshot["answer_version_id"]

            # Wait for accepted auxiliary work to drain without sleeping.
            async def drain():
                runtime = next(iter(app.state.gateway.tasks.workspaces))
                await asyncio.gather(
                    *runtime.jobs.values(), *runtime.title_tasks.values()
                )
                await app.state.gateway.tasks.drain(runtime)

            assert client.portal
            client.portal.call(drain)
            response = call(
                client,
                view,
                "POST",
                f"/backups/{backup}/restore",
                {"confirm": True},
                **headers,
            )
            assert response.status_code == 200, response.text
            while True:
                frame = ws.receive()
                if frame["type"] == "websocket.close":
                    assert frame["code"] == 4409
                    break
        new = call(client, view, "GET", "/projects").raise_for_status().json()
        assert new["library_id"] != lib


def test_removing_public_site_revokes_only_that_entrance(tmp_path):
    from account_client import PUBLIC, login

    app = application(tmp_path)
    password = token()
    with browser(app) as client:
        view = initialize(client, password)
        host = PUBLIC.removeprefix("https://")
        call(
            client,
            view,
            "PUT",
            "/settings/public-domains",
            {"domains": [host], "previous": []},
        ).raise_for_status()
        revision = (
            call(client, view, "GET", "/admin/network")
            .raise_for_status()
            .json()["revision"]
        )
        call(
            client,
            view,
            "PATCH",
            "/admin/network",
            {"public_access_enabled": True},
            version=revision,
        ).raise_for_status()
        lib = (
            call(client, view, "GET", "/projects")
            .raise_for_status()
            .json()["library_id"]
        )
        remote = browser(app, "public")
        # Two independent cookie jars, one ASGI event loop and lifespan.
        remote.portal = client.portal
        try:
            other = login(remote, "admin@example.org", password)
            with (
                client.websocket_connect(WS, headers={"origin": LOCAL}) as local,
                remote.websocket_connect(
                    "wss://" + host + "/api/v1/ws", headers={"origin": PUBLIC}
                ) as public,
            ):
                for ws, proof in ((local, view), (public, other)):
                    ws.send_json(
                        {
                            "type": "auth",
                            "session_id": proof["session"]["id"],
                            "csrf_token": proof["csrf_token"],
                            "library_id": lib,
                        }
                    )
                    assert ws.receive_json() == {
                        "type": "auth.ok",
                        "branch_viewing": 1,
                        "question_queue": 1,
                        "library_id": lib,
                    }
                call(
                    client,
                    view,
                    "PUT",
                    "/settings/public-domains",
                    {"domains": [], "previous": [host]},
                ).raise_for_status()
                assert public.receive()["code"] == 4403
                local.send_json({"type": "subscribe", "branch_ids": []})
                assert local.receive_json() == {"type": "subscribed", "branch_ids": []}
        finally:
            remote.portal = None
            remote.close()
