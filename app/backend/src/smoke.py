"""One real prompt, ephemeral learning data, no prompt or response logging."""

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from api import build
from db import Settings, uid

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Settings(data=Path(tmp))
        assert cfg.provider == "codex"
        origin = f"http://127.0.0.1:{cfg.port}"
        app = build(cfg)
        with TestClient(
            app, base_url=origin + "/api/v1", headers={"origin": origin}
        ) as client:
            caps = client.get("capabilities").raise_for_status().json()
            print(caps["auth_status"], len(caps["models"]))
            assert caps["auth_status"] == "authenticated"
            combo = {"model": "gpt-6-luna", "effort": "low"}
            client.patch(
                "settings", json=dict(**combo, first_use_confirmed=True)
            ).raise_for_status()
            catalog = client.get("projects").raise_for_status().json()
            client.headers.update(
                {
                    "X-Library-Id": catalog["library_id"],
                    "X-Catalog-Revision": str(catalog["catalog_revision"]),
                }
            )
            b = (
                client.post(
                    "trees",
                    json={"title": "Smoke", "project_id": catalog["projects"][0]["id"]},
                    headers={"Idempotency-Key": uid()},
                )
                .raise_for_status()
                .json()["root_branch"]["id"]
            )
            with client.websocket_connect(
                origin.replace("http", "ws") + "/api/v1/ws"
            ) as socket:
                socket.send_json({"type": "subscribe", "branch_ids": [b]})
                assert socket.receive_json()["type"] == "subscribed"
                rid = (
                    client.post(
                        f"branches/{b}/questions",
                        headers={"Idempotency-Key": uid()},
                        json=dict(
                            **combo,
                            tip_version_id=None,
                            question="请只回答数字，1+1 等于几？",
                        ),
                    )
                    .raise_for_status()
                    .json()["run_id"]
                )
                chunks = []
                while True:
                    event = socket.receive_json()
                    if event["type"] == "run.delta":
                        chunks.append(event["delta"])
                    if event["type"] == "run.status" and event["status"] != "running":
                        break
                snap = client.get("runs/" + rid).raise_for_status().json()
                print(
                    snap["status"], len(chunks), snap["error"] and snap["error"]["code"]
                )
                assert (
                    snap["status"] == "completed"
                    and chunks
                    and "".join(chunks) == snap["text"]
                )
                usage = client.get(f"branches/{b}/usage").raise_for_status().json()
                print(
                    "usage",
                    usage["context"]["remaining_percent"],
                    usage["quota"]["five_hour_percent"],
                    usage["quota"]["week_percent"],
                )
                processes = [c.proc for c in app.state.jobs.provider.clients.values()]
        assert all(p.returncode is not None for p in processes)
        print("processes closed")
