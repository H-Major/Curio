"""FastAPI, real scheduling and durable local settings with synthetic native identities."""

import asyncio
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_api import Browser

from antigravity_cli import login, programs, provider, runtime
from antigravity_cli.profiles import CHANGED, Quota, account_id
from codex_programs.paths import fingerprint
from db import require
from sandbox import policy
from sandbox.models import Component

H = "antigravity"
BASE = "connection/" + H
REMOTE = {"X-Curio-Remote": "1"}
KEY = "synthetic-only-key"


@pytest.fixture
def machine(tmp_path, monkeypatch):
    binary = tmp_path / "测试 空格" / programs.EXE
    binary.parent.mkdir()
    binary.write_bytes(b"test")
    binary.chmod(0o700)
    machine = SimpleNamespace(
        binary=binary,
        email="first@example.test",
        inspections=[],
        prompts=[],
        count=8,
        revision=1,
        status="ready",
        hold=False,
        failure=None,
        bodies=[],
    )
    monkeypatch.setattr(policy, "host_platform", lambda: "linux")
    monkeypatch.setattr(
        policy,
        "inspect_host",
        lambda *_: Component(name="Bubblewrap", status=machine.status),
    )
    monkeypatch.setattr(programs, "entries", lambda: [binary])

    async def probe(path, owner, catalog, source, managed=None):
        require(path == binary, "ANTIGRAVITY_VERSION", 422)
        return programs.Candidate(path, "1.6.0", fingerprint(path), source, managed)

    monkeypatch.setattr(programs, "probe", probe)

    async def identity(target, home, expected=None):
        email = machine.email if home == Path.home() else "second@example.test"
        machine.inspections.append(email)
        require(email, "ANTIGRAVITY_AUTH", 409)
        require(not expected or expected == account_id(email), CHANGED, 409)
        return email, None

    monkeypatch.setattr(provider, "check_google", identity)
    monkeypatch.setattr(login, "check_google", identity)

    async def output(self, *args):
        assert args == ("usage", "--json")
        return b'{"command":{"data":{"groups":[]}}}'

    monkeypatch.setattr(runtime.Runtime, "output", output)

    class Client:
        closed = False

        @property
        def alive(self):
            return not self.closed and self.runtime.valid()

        def __init__(self, rt, _version):
            self.runtime = rt
            self.runtime.plan = rt.target.plan
            self.credential = rt.api_key or (
                "host" if rt.google == Path.home() else "private"
            )
            assert bool(rt.api_key) != bool(rt.google)

        async def open(self, token=None):
            if self.credential == "invalid":
                raise ValueError("401 invalid.api.key: hidden")
            assert bool(token) == bool(self.runtime.socket)

        async def models(self):
            return [
                {
                    "native_id": "gemini-" + str(i),
                    "label": "Model " + str(i),
                    "supports_effort": not i,
                    "efforts": []
                    if i
                    else [
                        {"value": "low", "label": "低"},
                        {"value": "high", "label": "高"},
                    ],
                    "context_window": 32768,
                }
                for i in range(machine.count)
            ]

        async def generate(
            self, native, effort, prompt, delta, usage, approve, authorize, activity
        ):
            authorize()
            machine.bodies.append(prompt)
            machine.prompts.append(
                (
                    self.credential,
                    native,
                    effort,
                    self.runtime.search,
                    bool(self.runtime.socket),
                )
            )
            delta("中文")
            while machine.hold:
                await asyncio.sleep(0.01)
            if machine.failure:
                require(False, machine.failure, 503)
            await asyncio.sleep(0.01)
            delta("回答")
            usage(220, 32768)

        async def close(self):
            self.closed = True

    monkeypatch.setattr(provider, "Client", Client)
    return machine


def pick(ui):
    state = ui.get(BASE)
    assert not state["program"] and not state["connections"]
    choice = state["candidates"][0]
    res = ui.http.patch(
        BASE + "/program", json={"candidate_id": choice["candidate_id"]}
    )
    assert res.status_code == 200, res.text
    assert res.json()["program"] == choice


def models(ui, remote=False):
    response = ui.http.get("capabilities", headers=REMOTE if remote else {})
    return next(
        c["models"] for c in response.json()["harnesses"] if c["harness_id"] == H
    )


def google(ui):
    preview = ui.post(BASE + "/login/preview", {}, 200)["candidate"]
    assert preview["account"] == "f***t@example.test"
    state = ui.post(
        BASE + "/login/reuse", {"token": preview["token"], "alias": "个人"}, 200
    )
    assert "example.test" not in json.dumps(state)
    return state["connections"][-1]


def api_key(ui, key=KEY, **kw):
    state = ui.post(BASE + "/connections", {"key": key, "alias": "个人", **kw}, 200)
    assert key not in json.dumps(state)
    return state["connections"][-1]


def combo(model, effort="low"):
    return {
        "model": model["id"],
        "effort": effort if model["supports_effort"] else None,
    }


def pref(ui, model, hidden=(), **kw):
    return ui.http.patch(
        "settings",
        json={
            "harness_preferences": {H: {**combo(model), "hidden_models": list(hidden)}},
            **kw,
        },
    )


def send(ui, b, m, remote=False):
    return ui.http.post(
        f"branches/{b}/questions",
        json={
            "question": "测试",
            "tip_version_id": ui.branch(b)["current_tip_version_id"],
            **combo(m),
        },
        headers={"Idempotency-Key": os.urandom(16).hex(), **(REMOTE if remote else {})},
    )


def bind(ui, b, m):
    res = ui.http.patch(
        f"branches/{b}/preferences",
        json={"harness_id": H, "preference_revision": 1, **combo(m)},
    )
    assert res.status_code == 200, res.text


def wait(ui, r):
    assert r.status_code == 202, r.text
    result = ui.wait("runs/" + r.json()["run_id"])
    assert result["status"] == "completed", result


def test_detection_and_explicit_confirmation(tmp_path, machine):
    with Browser(tmp_path) as ui:
        pick(ui)
        assert not models(ui) and not machine.inspections
        assert (
            ui.http.patch(BASE + "/program", json={"path": "relative"}).status_code
            == 422
        )
        assert (
            ui.http.patch(
                BASE + "/program", json={"path": str(tmp_path / "missing")}
            ).status_code
            == 422
        )
        assert ui.get(BASE)["program"]
        preview = ui.post(BASE + "/login/preview", {}, 200)["candidate"]
        assert not models(ui)
        machine.email = "other@example.test"
        body = {"token": preview["token"], "alias": "临时"}
        assert ui.post(BASE + "/login/reuse", body, 409)["code"] == CHANGED
        machine.email = "first@example.test"
        assert ui.post(BASE + "/login/reuse", body, 409)["code"] == CHANGED
        google(ui)
        assert not machine.prompts
        machine.email = "other@example.test"
        state = ui.post(BASE + "/check", {}, 200)
        assert state["connections"][0]["error"] == CHANGED
        assert not models(ui)[0]["available"] and not models(ui, True)
        assert not machine.prompts


def test_discovery_is_not_permission_and_changed_candidates_fail(tmp_path, machine):
    with Browser(tmp_path) as ui:
        candidate = ui.get(BASE)["candidates"][0]
        machine.binary.write_bytes(b"replacement")
        res = ui.http.patch(
            BASE + "/program", json={"candidate_id": candidate["candidate_id"]}
        )
        assert res.status_code == 409 and not machine.inspections
        res = ui.http.patch(BASE + "/program", json={"path": str(machine.binary)})
        assert res.status_code == 200 and res.json()["program"]["source"] == "manual"
        assert not machine.inspections
        machine.binary.write_bytes(b"updated outside CurioTree")
        assert ui.get(BASE)["error"] == "PROGRAM_CHANGED"
        state = ui.http.patch(BASE + "/program", json={"path": ""}).json()
        assert not state["program"] and state["candidates"]
        assert ui.http.post(BASE + "/login/preview", json={}).status_code == 409


def test_models_background_roles_hidden_and_new(tmp_path, machine):
    with Browser(tmp_path) as ui:
        pick(ui)
        google(ui)
        all_models = models(ui)
        assert len(all_models) == 8
        assert not any(
            m["search_available"] or m["files"]["readable_extensions"]
            for m in all_models
        )
        first, title, summary = all_models[:3]
        roles = {
            "title_config": {"harness_id": H, **combo(title)},
            "branch_summary": {"harness_id": H, **combo(summary)},
        }
        pref(ui, first, **roles).raise_for_status()
        for m in first, title, summary:
            assert (
                pref(ui, first, [m["id"]]).json()["code"] == "MODEL_VISIBILITY_CONFLICT"
            )
        hidden = [m["id"] for m in all_models[-2:]]
        pref(ui, first, hidden).raise_for_status()
        machine.count = 9
        ui.post(BASE + "/check", {}, 200)
        assert len([m for m in models(ui) if m["id"] not in hidden]) == 7
        assert ui.get("settings")["harness_preferences"][H]["hidden_models"] == hidden
        assert not machine.prompts
        api_key(ui)
        catalog = models(ui)
        assert catalog[0]["connection_label"] != catalog[9]["connection_label"]
        assert catalog[0]["native_id"] == catalog[9]["native_id"]
        assert catalog[0]["id"] != catalog[9]["id"]
        assert catalog[9]["billing"] == "paid"
        assert KEY not in json.dumps(catalog)
        pref(
            ui, first, hidden, title_config=None, branch_summary=None
        ).raise_for_status()
        assert ui.get("settings")["title_config"] is None


def test_only_antigravity_first_turn_switch_restart_and_replace(
    tmp_path, machine, monkeypatch
):
    monkeypatch.setenv("GEMINI_API_KEY", "unconfirmed")
    with Browser(tmp_path) as ui:
        pick(ui)
        google(ui)
        c = api_key(ui)
        a, k = models(ui)[::8]
        b = ui.root()
        assert not ui.get("settings")["first_use_confirmed"]
        bind(ui, b, a)
        wait(ui, send(ui, b, a))
        wait(ui, send(ui, b, k))
        assert [p[0] for p in machine.prompts] == ["host", KEY]
        assert not any(p[3] or p[4] for p in machine.prompts)
        assert KEY not in json.dumps(ui.branch(b))
        assert KEY not in json.dumps(ui.get("settings"))
        assert KEY not in ui.http.get(BASE).text
        result = ui.http.post(
            BASE + "/connections",
            json={"alias": "坏", "key": "invalid", "replace_id": c["id"]},
        )
        assert result.status_code == 409 and "invalid" not in result.text
    with Browser(tmp_path) as ui:
        assert [m["id"] for m in models(ui)[::8]] == [a["id"], k["id"]]
        wait(ui, send(ui, b, k))
        other = api_key(ui, "other-test-only", replace_id=c["id"])
        assert other["id"] != c["id"]
        assert send(ui, b, k).status_code == 409
        assert [p[0] for p in machine.prompts] == ["host", KEY, KEY]
    if os.name != "nt":
        assert (
            next((tmp_path / "antigravity-home").rglob("connections.json"))
            .stat()
            .st_mode
            & 0o077
            == 0
        )


def test_remote_management_and_lan_all_enabled(tmp_path, machine):
    with Browser(tmp_path) as ui:
        ui.http.headers.update(REMOTE)
        pick(ui)
        ui.post(BASE + "/check", {}, 200)
        google(ui)
        api_key(ui)
        assert KEY not in str(ui.get(BASE))
        pref(ui, models(ui)[0]).raise_for_status()
        assert not machine.prompts
        del ui.http.headers["X-Curio-Remote"]
        assert (
            ui.get("settings")["harness_preferences"][H]["model"] == models(ui)[0]["id"]
        )
        assert len(models(ui, True)) == 16
        a, k = models(ui, True)[::8]
        b = ui.root()
        bind(ui, b, a)
        wait(ui, send(ui, b, a, True))
        wait(ui, send(ui, b, k, True))
        assert [p[0] for p in machine.prompts] == ["host", KEY]
        api_key(ui, "new-key-test")
        assert len(models(ui, True)) == 24
        ui.http.patch(
            BASE + "/connections/" + a["connection_id"],
            json={"enabled": False},
            headers=REMOTE,
        ).raise_for_status()
        assert len(models(ui, True)) == 16
        ui.http.patch("security/sandbox", json={"mode": "off"}).raise_for_status()
        assert not models(ui, True)
        paused = ui.http.get(BASE, headers=REMOTE).raise_for_status().json()
        assert paused["lan_paused"] and paused["paused_models"][0]["id"] == k["id"]
        assert KEY not in str(paused)
        assert ui.http.post(BASE + "/check", headers=REMOTE).status_code == 403
        ui.http.patch(
            "settings", headers=REMOTE, json={"harness_preferences": {H: combo(k)}}
        ).raise_for_status()
        assert not models(ui, True)
        assert send(ui, b, k, True).status_code == 403
        wait(ui, send(ui, b, k))
        assert len(machine.prompts) == 3
        ui.http.patch("settings", json={"lan_access_enabled": False}).raise_for_status()
        assert ui.http.get("capabilities", headers=REMOTE).status_code == 403


def test_secrets_never_in_body_or_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://invalid.test")
    env = runtime.environment()
    assert not any(
        k in env
        for k in (
            "GEMINI_API_KEY",
            "GOOGLE_GEMINI_BASE_URL",
            "GOOGLE_APPLICATION_CREDENTIALS",
        )
    )
    assert runtime.policy(True, False)["useG1Credits"] is False
    assert runtime.policy(False, False)["modelProvider"] != "gemini"
    with Browser(tmp_path) as ui:
        response = ui.http.post(
            BASE + "/connections", json={"key": KEY, "alias": "x", "enterprise": "no"}
        )
        assert response.status_code == 422 and KEY not in response.text
        assert ui.http.get(BASE + "?key=not-accepted").status_code == 422


def test_quotas_distinct_unknown_and_expiry():
    q = Quota()
    q.update(
        b'{"command":{"data":{"groups":[{"name":"Gemini Models","buckets":[{"name":"Weekly Limit Remaining","remaining_fraction":0.73}]}]}}}'
    )
    assert q.snapshot(H + ":a:gemini")["week_percent"] == 73
    assert q.snapshot(H + ":a:other")["week_percent"] is None
    assert q.snapshot(H + ":b:key")["week_percent"] is None
    q.updated -= 200
    assert q.snapshot(H + ":a:gemini")["week_percent"] is None


def private_login(ui, monkeypatch):
    """Exercise the actual OAuth state machine without external login or codes."""

    class Process:
        def __init__(self):
            self.stdout = asyncio.StreamReader()
            self.stdout.feed_data(
                b"https://accounts.google.com/o/oauth2/v2/auth?state=example\n"
            )
            self.stdout.feed_eof()
            self.returncode = None

        async def communicate(self, data):
            self.returncode = 0 if data == b"valid-test-code\n" else 1

    class Runtime:
        def __init__(self, target, *, login):
            self.login = login

        async def start(self, *args):
            assert args == ("login", "--no-browser")
            self.login.mkdir(parents=True)
            self.proc = Process()
            return self.proc

        def confirm(self):
            assert self.login.exists()

        async def close(self):
            pass

    monkeypatch.setattr(login, "Runtime", Runtime)
    uri = BASE + "/login"
    state = ui.post(uri + "/start", {"alias": "备用"}, 200)
    assert state["login"]["state"] == "pending"
    first = state["login"]["login_id"]
    root = ui.app.state.antigravity_versions.service.root / "logins"
    ui.http.delete(uri).raise_for_status()
    assert not (root / first).exists()
    second = ui.post(uri + "/start", {"alias": "备用"}, 200)["login"]["login_id"]
    ui.post(uri + "/complete", {"login_id": first, "code": "valid-test-code"}, 409)
    assert ui.get(BASE)["login"]["login_id"] == second
    bad = ui.post(
        uri + "/complete", {"login_id": second, "code": "rejected-test-code"}, 409
    )
    assert "rejected-test-code" not in str(bad) and not (root / second).exists()
    third = ui.post(uri + "/start", {"alias": "备用"}, 200)["login"]["login_id"]
    state = ui.post(
        uri + "/complete", {"login_id": third, "code": "valid-test-code"}, 200
    )
    assert "valid-test-code" not in str(state)
    assert [c["method"] for c in state["connections"]] == ["host", "private"]
    assert state["login"]["state"] == "idle" and not state["login"]["url"]
    return root / third


def test_three_profiles_concurrent_disable_and_restart(tmp_path, machine, monkeypatch):
    with Browser(tmp_path) as ui:
        pick(ui)
        first = google(ui)
        saved = private_login(ui, monkeypatch)
        assert saved.exists()
        api_key(ui)
        a, b, k = models(ui)[::8]
        branches = [ui.root() for _ in range(3)]
        for branch, m in zip(branches, (a, b, k), strict=True):
            bind(ui, branch, m)
        machine.hold = True
        try:
            x = send(ui, branches[0], a)
            y = send(ui, branches[1], b)
            for _ in range(200):
                if len(machine.prompts) >= 2:
                    break
                time.sleep(0.01)
            assert {p[0] for p in machine.prompts} == {"host", "private"}
            endpoint = BASE + "/connections/" + first["id"]
            assert ui.http.delete(endpoint).status_code == 409
            ui.http.patch(endpoint, json={"enabled": False}).raise_for_status()
            assert len(models(ui, True)) == 16
            assert send(ui, branches[2], a).status_code in (403, 409, 422)
        finally:
            machine.hold = False
        wait(ui, x)
        wait(ui, y)
        wait(ui, send(ui, branches[2], k))
        assert machine.prompts[-1][0] == KEY
    with Browser(tmp_path) as ui:
        assert len(models(ui)) == 16
        machine.email = "other@example.test"
        state = (
            ui.http.patch(endpoint, json={"enabled": True}).raise_for_status().json()
        )
        assert state["connections"][0]["error"] == CHANGED
        assert len(models(ui, True)) == 16
        wait(ui, send(ui, branches[1], b))
        assert machine.prompts[-1][0] == "private"
        ui.http.delete(BASE + "/connections/" + b["connection_id"]).raise_for_status()
        assert not saved.exists() and len(models(ui, True)) == 8


def test_cannot_expose_key_in_another_label(tmp_path, machine):
    with Browser(tmp_path) as ui:
        pick(ui)
        a = google(ui)
        api_key(ui)
        res = ui.http.patch(
            BASE + "/connections/" + a["id"], json={"alias": "说明" + KEY}
        )
        assert res.status_code == 422 and KEY not in res.text
        assert KEY not in ui.http.get(BASE).text
        assert KEY not in ui.http.get("capabilities", headers=REMOTE).text


def test_stream_cancel_rebuild_retry_and_one_off_regeneration(tmp_path, machine):
    with Browser(tmp_path) as ui:
        pick(ui)
        google(ui)
        api_key(ui)
        a, k = models(ui)[::8]
        b = ui.root()
        bind(ui, b, a)
        first = send(ui, b, a)
        wait(ui, first)
        machine.hold = True
        try:
            result = ui.post(
                f"branches/{b}/questions",
                {
                    "tip_version_id": first.json()["answer_version_id"],
                    "question": "应被丢弃",
                    **combo(a),
                },
            )
            url = "runs/" + result["run_id"]
            snap = ui.get(url)
            for _ in range(150):
                if snap["text"]:
                    break
                time.sleep(0.01)
                snap = ui.get(url)
            assert snap["status"] == "running" and snap["text"] == "中文"
            assert snap["message_id"] == result["question_message_id"]
            assert snap["answer_version_id"] == result["answer_version_id"]
            ui.post(url + "/cancel", {"displayed_seq": 0}, 200)
            assert ui.wait(url)["status"] == "cancelled"
        finally:
            machine.hold = False
        machine.failure = "SEARCH_UNAVAILABLE"
        failed = send(ui, b, a)
        run = "runs/" + failed.json()["run_id"]
        info = ui.wait(run)
        assert info["error"]["code"] == "SEARCH_UNAVAILABLE"
        assert "应被丢弃" not in machine.bodies[-1]
        machine.failure = None
        retry = ui.post(run + "/retry")
        assert ui.wait("runs/" + retry["run_id"])["status"] == "completed"
        assert [p[0] for p in machine.prompts] == ["host"] * 4
        regen = ui.regen({**failed.json(), **retry}, **combo(k))
        assert ui.wait("runs/" + regen["run_id"])["status"] == "completed"
        assert machine.prompts[-1][0] == KEY
        assert ui.branch(b)["next_model"] == a["id"]


def test_cross_harness_branch_independent_title_and_summary(tmp_path, machine):
    from test_answer_anchors import answer

    with Browser(tmp_path) as ui:
        ui.confirm()
        pick(ui)
        google(ui)
        api_key(ui)
        a, k = models(ui)[::8]
        roles = {
            "title_config": {"harness_id": H, **combo(a, "high")},
            "branch_summary": {"harness_id": H, **combo(k, "low")},
        }
        pref(ui, a, **roles).raise_for_status()
        parent = ui.root()
        ui.ask(parent, "早期历史" * 800)
        source = ui.ask(parent, "原文")

        def fork(title):
            req = ui.post(
                f"branches/{parent}/children",
                {
                    "anchor": answer(source),
                    "revision": ui.branch(parent)["revision"],
                    "title": title,
                    "question": "子首问",
                    "harness_id": H,
                    **combo(a),
                },
            )
            result = ui.wait("requests/" + req["request_id"])
            assert result["status"] == "ready", result
            run = ui.wait("runs/" + result["run_id"])
            assert run["status"] == "completed"
            assert ui.branch(run["branch_id"])["harness_id"] == H
            return run

        fork("无需辅助")
        assert len(machine.prompts) == 1 and "早期历史" in machine.bodies[0]
        ui.app.state.jobs.cfg.budget = 2000
        branch = fork("")
        for _ in range(100):
            if len(machine.prompts) >= 4:
                break
            time.sleep(0.01)
        assert any(
            p[:3] == ("host", "gemini-0", "high") and "节点标题" in b
            for p, b in zip(machine.prompts, machine.bodies, strict=True)
        )
        assert any(
            p[:3] == (KEY, "gemini-0", "low") and "早期历史" in b
            for p, b in zip(machine.prompts, machine.bodies, strict=True)
        )
        assert all(not p[3] and not p[4] for p in machine.prompts)
        assert ui.branch(parent)["harness_id"] == "fake"
        assert "早期历史" not in ui.branch(branch["branch_id"])["title"]


def test_replacing_disabled_key_does_not_enable_or_share_it(tmp_path, machine):
    with Browser(tmp_path) as ui:
        pick(ui)
        a = api_key(ui)
        ui.http.patch(
            BASE + "/connections/" + a["id"], json={"enabled": False}
        ).raise_for_status()
        b = api_key(ui, "test-only-replacement", replace_id=a["id"])
        assert b["id"] != a["id"] and not b["enabled"]
        assert not models(ui) and not models(ui, True)
        ui.http.patch(
            BASE + "/connections/" + b["id"], json={"enabled": True}
        ).raise_for_status()
        assert models(ui, True)[0]["connection_id"] == b["id"]
        assert not machine.prompts


def test_rejected_storage_write_keeps_existing_profile_and_does_not_leak(
    tmp_path, machine, monkeypatch
):
    from antigravity_cli import profiles

    with Browser(tmp_path) as ui:
        pick(ui)
        saved = api_key(ui)
        model = models(ui)[0]

        def no_space(*_):
            raise OSError("disk full: " + KEY)

        monkeypatch.setattr(profiles, "write_private", no_space)
        r = ui.http.post(
            BASE + "/connections",
            json={
                "alias": "other",
                "key": "proposed-example",
                "replace_id": saved["id"],
            },
        )
        assert r.status_code == 503 and r.json()["code"] == "ANTIGRAVITY_STORAGE"
        assert KEY not in r.text and "proposed-example" not in r.text
        assert models(ui)[0]["id"] == model["id"]
        assert ui.get(BASE)["connections"] == [saved]
