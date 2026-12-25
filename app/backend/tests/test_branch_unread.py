"""Unread branch state, collapsed aggregates, WS broadcast, and demo parity."""

from account_client import browser, call
from test_api import COMBO, Browser
from test_demo import configured, enter, link, ok, prepare

import schema
from db import Settings, uid


def _wait_run(c: Browser, run_id: str, expected=("completed", "failed", "interrupted", "cancelled")):
    for _ in range(200):
        snap = c.get(f"runs/{run_id}")
        if snap["visible_status"] in expected:
            return snap
        import time

        time.sleep(0.01)
    raise AssertionError(f"run {run_id} did not reach {expected}")


def _recv_until(ws, pred, limit=40):
    for _ in range(limit):
        ev = ws.receive_json()
        if pred(ev):
            return ev
    raise AssertionError("did not receive matching websocket event")


def test_unread_lifecycle_ws_aggregates_and_read_guard(tmp_path):
    with Browser(tmp_path) as c:
        c.confirm()
        created = c.post("trees", {"title": "主树"}, status=201)
        tree_id = created["tree"]["id"]
        root_id = created["root_branch"]["id"]

        # Unsubscribed socket must still receive workspace-wide branch.unread broadcasts.
        with c.socket() as ws:
            # 1. Completed answer marks branch unread=completed and increments project count.
            run = c.post(
                f"branches/{root_id}/questions",
                {"question": "第一问", "tip_version_id": None, **COMBO},
            )
            _wait_run(c, run["run_id"], ("completed",))
            ev = _recv_until(
                ws,
                lambda e: e.get("type") == "branch.unread"
                and e.get("branch_id") == root_id
                and e.get("unread") == "completed",
            )
            assert ev["event_version"] == 1
            assert ev["project_unread_completed"] == 1
            assert ev["project_unread_danger"] == 0
            assert ev["tree_unread_descendant_completed"] == 0

            # Verify HTTP summaries & detail carry the persisted unread state.
            proj = next(p for p in c.get("projects")["projects"] if p["id"] == c.pid)
            assert (proj["unread_completed_count"], proj["unread_danger_count"]) == (1, 0)
            trees_res = c.get(f"trees?project_id={c.pid}&flat_limit=6")
            tree_sum = next(t for t in trees_res["trees"] if t["id"] == tree_id)
            assert tree_sum["root"]["unread"] == "completed"
            assert tree_sum["root"]["event_version"] == 1
            detail = c.get(f"branches/{root_id}")
            assert detail["unread"] == "completed"
            assert detail["event_version"] == 1

            # 2. Stale event_version=0 does not clear unread; exact event_version=1 clears it.
            stale = c.post(f"branches/{root_id}/read", {"event_version": 0}, status=200)
            assert stale["unread"] == "completed"
            assert stale["read_version"] == 0

            cleared = c.post(f"branches/{root_id}/read", {"event_version": 1}, status=200)
            assert cleared == {
                "branch_id": root_id,
                "event_version": 1,
                "read_version": 1,
                "unread": None,
            }
            ev_clear = _recv_until(
                ws,
                lambda e: e.get("type") == "branch.unread"
                and e.get("branch_id") == root_id
                and e.get("unread") is None,
            )
            assert ev_clear["project_unread_completed"] == 0

            # 3. Child branch fails -> unread=danger aggregates onto tree & project.
            tip = detail["current_tip_version_id"]
            c.agent.failure = "CODEX_UNREACHABLE"
            tree_rev = c.get(f"trees/{tree_id}")["revision"]
            child_acc = c.post(
                f"branches/{root_id}/children",
                {
                    "revision": tree_rev,
                    "harness_id": "fake",
                    "anchor": {"kind": "answer", "message_version_id": tip},
                    "question": "触发失败",
                    **COMBO,
                },
            )
            # Wait for child branch creation and run failure.
            for _ in range(200):
                req = c.get(f"requests/{child_acc['request_id']}")
                if req["status"] == "ready":
                    break
                import time

                time.sleep(0.01)
            child_run = _wait_run(c, req["run_id"], ("failed",))
            c.agent.failure = None
            child_id = child_run["branch_id"]

            ev_fail = _recv_until(
                ws,
                lambda e: e.get("type") == "branch.unread"
                and e.get("branch_id") == child_id
                and e.get("unread") == "danger",
            )
            assert ev_fail["project_unread_danger"] == 1
            assert ev_fail["tree_unread_descendant_danger"] == 1

            trees_after = c.get(f"trees?project_id={c.pid}&flat_limit=6")
            tree_sum2 = next(t for t in trees_after["trees"] if t["id"] == tree_id)
            assert tree_sum2["unread_descendant_danger"] == 1
            assert tree_sum2["unread_descendant_completed"] == 0
            flat_child = next(
                b for b in trees_after["flat"]["branches"] if b["id"] == child_id
            )
            assert flat_child["unread"] == "danger"
            assert flat_child["event_version"] == 1

            # 4. Cancelled run does not create unread.
            c.agent.delay = 0.2
            run_cancel = c.post(
                f"branches/{root_id}/questions",
                {"question": "将被取消", "tip_version_id": tip, **COMBO},
            )
            c.post(
                f"runs/{run_cancel['run_id']}/cancel",
                {"displayed_seq": 0},
                status=200,
            )
            _wait_run(c, run_cancel["run_id"], ("cancelled",))
            root_after = c.get(f"branches/{root_id}")
            assert root_after["unread"] is None
            assert root_after["event_version"] == 1

            # 5. Deleting an unread child branch updates project & tree aggregates.
            rev = c.get(f"trees/{tree_id}")["revision"]
            res = c.http.delete(
                f"branches/{child_id}", headers={"If-Match": str(rev)}
            )
            assert res.status_code == 204
            ev_del = _recv_until(
                ws,
                lambda e: e.get("type") == "branch.unread"
                and e.get("branch_id") == child_id
                and e.get("project_unread_danger") == 0,
            )
            assert ev_del["tree_unread_descendant_danger"] == 0


def test_demo_user_persists_unread_and_read_in_database(tmp_path, monkeypatch):
    with configured(tmp_path, monkeypatch) as (app, admin, _password):
        ok(admin("/admin/demo", "PATCH", {"enabled": True}))
        key = link(admin)
        guest = browser(app, "public")
        guest.portal = app.state.portal
        try:
            intent = prepare(guest, key)
            view = ok(enter(guest, intent))
            projects_res = ok(call(guest, view, "GET", "/projects"))
            lib = projects_res["library_id"]
            pid = projects_res["projects"][0]["id"]
            handle = app.state.workspaces.registry.slots[view["user"]["id"]].future.result()

            def seed_unread(d):
                import records

                tid = records.create(d, pid, "体验会话", "codex")
                bid = d.value("select id from branches where tree_id=?", tid)
                d.execute(
                    "update branches set event_version=1,unread_kind='completed' where id=?",
                    bid,
                )
                return bid

            branch_id = app.state.portal.call(handle.db.call, seed_unread)
            # Demo user sees persisted unread count and clears it in DB like any regular user.
            p_before = ok(call(guest, view, "GET", "/projects"))["projects"][0]
            assert p_before["unread_completed_count"] == 1
            res = ok(
                call(
                    guest,
                    view,
                    "POST",
                    f"/branches/{branch_id}/read",
                    {"event_version": 1},
                    **{"X-Library-Id": lib},
                )
            )
            assert res == {
                "branch_id": branch_id,
                "event_version": 1,
                "read_version": 1,
                "unread": None,
            }
            p_after = ok(call(guest, view, "GET", "/projects"))["projects"][0]
            assert p_after["unread_completed_count"] == 0
        finally:
            guest.close()


def test_schema_export_includes_unread_contracts(tmp_path):
    openapi = schema.http_schema(Settings(data=tmp_path))
    assert "/api/v1/branches/{id}/read" in openapi["paths"]
    ws_schema = schema.server_events.json_schema()
    assert "WsBranchUnreadEvent" in ws_schema["$defs"]
