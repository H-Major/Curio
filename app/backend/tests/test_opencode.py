"""AC-21b, OC-01..06. All accounts, limits and responses in this suite are synthetic."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from test_api import WS, Browser, subscribe

from db import Fault, now, uid
from maintenance import preferences
from opencode import runtime
from opencode.client import Client
from opencode.connection import Connection
from opencode.models import GoUsage, catalog, endpoint, price
from opencode.provider import OpenCodeAcpProvider
from opencode.runtime import Runtime, configuration

ROOT = "connection/opencode"
KEY = "test-only-synthetic-secret"
REMOTE = {"X-Curio-Remote": "1"}


@pytest.fixture(autouse=True)
def synthetic_host(monkeypatch):
    # The stub provider exercises authorization independently of the machine
    # running pytest. Real isolation is exercised in test_opencode_native.py.
    from sandbox import policy
    from sandbox.models import Component

    monkeypatch.setattr(
        policy,
        "inspect_host",
        lambda system, _: Component(name=policy.component_name(system), status="ready"),
    )


def raw(provider, model="same", cost=1):
    return {
        "providerID": provider,
        "id": model,
        "name": "同名模型",
        "type": "chat",
        "settings": {"apiKey": KEY},
        "enabled": True,
        "cost": [{"input": cost, "output": cost}],
        "variants": [],
        "capabilities": {"input": ["text"], "output": ["text"], "tools": True},
        "limit": {"input": 64000},
    }


class StubClient:
    alive = True
    channel = "synthetic"

    def __init__(self):
        self.sessions = set()
        self.calls = []
        self.tools = []
        self.failure = False
        self.delay = 0

    async def generate(
        self, sid, model, effort, prompt, delta, usage, authorize, *, activity=None
    ):
        authorize()
        self.calls.append((sid, model, prompt))
        if self.failure:
            raise RuntimeError("429 " + KEY)
        delta("递归")
        await asyncio.sleep(self.delay)
        if prompt.startswith("只输出"):
            delta("主题")
        else:
            delta(" 🌱 答案")
        usage(24, 100)

    async def release(self, sid):
        self.sessions.discard(sid)

    async def close(self):
        self.sessions.clear()


@pytest.fixture
def native(monkeypatch):
    stub = StubClient()

    async def detect(self, path=None):
        self.binary = Path("/test/opencode")
        self.version = "2.5.1"
        return self.binary

    async def connect_key(self, key):
        assert key == KEY

    async def check(self):
        p = self.profile["provider"]
        items = [
            raw(p, self.profile.get("model_id", "same")),
            raw(p, "extra"),
            raw(p, "cheap", 0),
        ]
        if p == "opencode":
            items.extend([raw("opencode-go"), raw("opencode-go", "second")])
            self.usage.update(
                {
                    "go": {
                        "rolling": {"percent": 58},
                        "weekly": {"percent": 33},
                        "monthly": {"percent": 82},
                    }
                }
            )
        self.models = catalog(self.profile, items)
        self.checked_at = now()
        self.last_check = time.monotonic()

    async def open_session(self, tools=frozenset(), reader_socket=None):
        stub.tools.append(tools)
        sid = uid()
        stub.sessions.add(sid)
        return stub, sid

    monkeypatch.setattr(OpenCodeAcpProvider, "detect", detect)
    monkeypatch.setattr(Connection, "check", check)
    monkeypatch.setattr(Connection, "connect_key", connect_key)
    monkeypatch.setattr(Connection, "open", open_session)
    return stub


def caps(ui):
    return next(
        c for c in ui.get("capabilities")["harnesses"] if c["harness_id"] == "opencode"
    )


def add(ui, kind="console", **options):
    res = ui.post(
        ROOT + "/connect",
        {"kind": kind, **({"key": KEY} if kind != "free" else {}), **options},
        200,
    )
    assert KEY not in json.dumps(res)
    profile = res["connections"][-1]
    return [m for m in caps(ui)["models"] if m["connection_id"] == profile["id"]]


def default(ui, model, visible=None):
    pref = {"model": model["id"], "effort": None}
    if visible is not None:
        pref["visible_models"] = visible
    return ui.http.patch("settings", json={"harness_preferences": {"opencode": pref}})


def title(model):
    return {
        "harness_id": "opencode",
        "model": model["id"],
        "effort": None,
        "source": model["source"],
        "connection_id": model["connection_id"],
    }


def tree(ui):
    return ui.post("trees", {"title": "工作主题", "harness_id": "opencode"}, 201)[
        "root_branch"
    ]["id"]


def send(ui, b, msg, code=202, **args):
    return ui.post(
        f"branches/{b}/questions",
        {
            "question": msg,
            "tip_version_id": ui.branch(b)["current_tip_version_id"],
            **args,
        },
        code,
    )


def set_lan(ui, model, enable=True):
    ui.http.patch(
        ROOT + "/connections/" + model["connection_id"], json={"enabled": enable}
    ).raise_for_status()


def test_tool_profiles_separate_config_and_limit_permissions(tmp_path):
    base = Runtime(Path("opencode"), tmp_path)
    paths = set()
    for tools in (
        frozenset(),
        frozenset({runtime.SEARCH}),
        frozenset({runtime.READER}),
        frozenset({runtime.SEARCH, runtime.READER}),
    ):
        paths.add(base.fork(tools, session=True).config_path)
        config = configuration({}, tools)
        agent = config["agents"]["curiotree"]
        assert config["permissions"] == agent["permissions"]
        assert {
            p["action"] for p in agent["permissions"] if p["effect"] == "allow"
        } == tools
        allowed = {
            (p["action"], p["resource"])
            for p in config["policies"]
            if p["effect"] == "allow"
        }
        expected = {("tool.use", f"{tool}:*") for tool in tools}
        if runtime.SEARCH in tools:
            expected.add(("websearch.use", "exa"))
            assert config["websearch"] == {"provider": "exa"}
            assert "Web search is unavailable" not in agent["system"]
        else:
            assert config["websearch"] is False
        if runtime.READER in tools:
            expected.add(("mcp.use", "curiotree"))
            assert runtime.READER in agent["system"]
        assert allowed == expected
    assert len(paths) == 4 and base.config_path not in paths
    with pytest.raises(Fault, match="OPENCODE_ISOLATION"):
        configuration({}, frozenset({runtime.SEARCH, "bash"}))


@pytest.mark.parametrize("rename", [True, False])
async def test_interleaved_tools_follow_call_ids(tmp_path, monkeypatch, rename):
    tools = frozenset({runtime.SEARCH, runtime.READER})
    client = Client(Runtime(Path("opencode"), tmp_path, tools))
    monkeypatch.setattr(client, "select", AsyncMock())
    activities = []

    async def emit(key, status, name=None):
        event = Mock()
        event.model_dump.return_value = {
            "sessionUpdate": "tool_call" if status == "pending" else "tool_call_update",
            "toolCallId": key,
            "status": status,
            "name": name,
        }
        await client.session_update("s", event)

    async def prompt(**kwargs):
        await emit("s1", "pending", runtime.SEARCH)
        await emit("a1", "pending", runtime.READER)
        await emit("s1", "in_progress")
        await emit("a1", "failed")
        assert activities == ["search", "attachment", "search"]
        assert not client.interrupted
        if rename:
            await emit("s1", "completed", runtime.READER)
        else:
            await emit("s1", "failed")
            assert activities[-1] is None
        return SimpleNamespace(stop_reason="end_turn")

    client.conn = SimpleNamespace(prompt=prompt, cancel=AsyncMock())
    with pytest.raises(
        Fault, match="PERMISSION_DENIED" if rename else "SEARCH_UNAVAILABLE"
    ):
        await client.generate(
            "s", "m", None, "text", Mock(), Mock(), Mock(), activity=activities.append
        )
    client.conn.cancel.assert_awaited_once_with(session_id="s")
    assert activities == ["search", "attachment", "search", None]
    assert not client.calls


@pytest.mark.parametrize(
    ("tool", "kind", "name"),
    [
        (None, "tool_call", runtime.SEARCH),
        (runtime.SEARCH, "tool_call", "webfetch"),
        (runtime.SEARCH, "tool_call", runtime.READER),
        (runtime.SEARCH, "tool_call_update", runtime.SEARCH),
        (runtime.READER, "tool_call", runtime.SEARCH),
        (runtime.READER, "tool_call", "bash"),
    ],
)
async def test_native_tool_attempt_interrupts_only_its_session(
    tmp_path, monkeypatch, tool, kind, name
):
    tools = frozenset({tool}) if tool else frozenset()
    client = Client(Runtime(Path("opencode"), tmp_path, tools))
    monkeypatch.setattr(client, "select", AsyncMock())
    cancel = AsyncMock()
    received = []

    async def prompt(**kwargs):
        event = Mock()
        event.model_dump.return_value = {
            "sessionUpdate": kind,
            "name": name,
            "toolCallId": "untrusted",
        }
        await client.session_update("blocked", event)
        assert "blocked" in client.interrupted
        decision = await client.request_permission("blocked")
        assert decision.outcome.outcome == "cancelled"
        event.model_dump.return_value = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "other"},
        }
        for sid in ("blocked", "second", "unknown"):
            await client.session_update(sid, event)
        return SimpleNamespace(stop_reason="end_turn")

    client.conn = SimpleNamespace(prompt=prompt, cancel=cancel)
    client.callbacks["second"] = (received.append, Mock(), None)
    with pytest.raises(Fault, match="PERMISSION_DENIED"):
        await client.generate(
            "blocked", "model", None, "text", received.append, Mock(), Mock()
        )
    cancel.assert_awaited_once_with(session_id="blocked")
    assert received == ["other"]
    assert not client.interrupted and list(client.callbacks) == ["second"]


def test_model_tools_and_version_gate(tmp_path, native):
    with Browser(tmp_path) as ui:
        model, other, *_ = add(ui)
        default(ui, model).raise_for_status()
        service = ui.app.state.jobs.providers["opencode"]
        connection = service.connections[model["connection_id"]]
        connection.models[model["id"]]["supports_tools"] = False
        service.sync()
        assert caps(ui)["search_available"]
        models = {m["id"]: m for m in caps(ui)["models"]}
        assert not models[model["id"]]["search_available"]
        assert not models[model["id"]]["files"]["readable_extensions"]
        assert models[other["id"]]["search_available"]
        b = tree(ui)
        assert (
            ui.wait("runs/" + send(ui, b, "仅文本")["run_id"])["status"] == "completed"
        )
        assert native.tools == [frozenset()]
        assert not ui.branch(b)["turns"][0]["answer_versions"][0]["search_enabled"]
        service.version = "2.5.0"
        service.sync()
        assert not caps(ui)["search_available"] and not caps(ui)["files"]["enabled"]


def test_missing_reader_sandbox_leaves_search_available(tmp_path, native, monkeypatch):
    monkeypatch.setattr("reader_broker._probe_bwrap", lambda _: False)
    with Browser(tmp_path) as ui:
        default(ui, add(ui)[0]).raise_for_status()
        assert not caps(ui)["files"]["enabled"]
        assert caps(ui)["search_available"]
        b = tree(ui)
        draft = ui.post(
            f"branches/{b}/drafts", {"kind": "question", "anchor": None}, 201
        )
        path = f"drafts/{draft['draft_id']}/uploads/{uid()}"
        assert (
            ui.http.put(path, json={"name": "n.txt", "size_bytes": 1}).status_code
            == 415
        )
        assert ui.wait("runs/" + send(ui, b, "联网")["run_id"])["status"] == "completed"
        assert native.tools == [{"websearch"}]


def test_pricing_visibility_and_credentials(tmp_path, native):
    with Browser(tmp_path) as ui:
        assert not ui.get(ROOT)["enabled"] and not caps(ui)["models"]
        (free,) = add(ui, "free")
        assert free["native_id"] == "opencode/cheap" and free["billing"] == "free"
        zen, hidden, _, go, _ = add(ui)
        assert go["native_id"] == "opencode-go/same" and go["id"] != zen["id"]
        assert caps(ui)["files"]["enabled"] == ui.app.state.broker.ready
        assert caps(ui)["search_available"]
        assert KEY not in json.dumps(caps(ui))
        assert not native.calls
        assert (
            ui.post("trees", {"title": "empty", "harness_id": "opencode"}, 503)["code"]
            == "MODEL_UNAVAILABLE"
        )
        settings = default(ui, go).raise_for_status().json()
        assert settings["harness_preferences"]["opencode"]["visible_models"] == {
            go["connection_id"]: [go["id"]]
        }
        assert default(ui, go, {}).status_code == 422
        assert (
            ui.http.patch("settings", json={"title_config": title(hidden)}).status_code
            == 422
        )
        assert (
            ui.http.patch(
                "settings",
                json={
                    "branch_summary": {"harness_id": "opencode", "model": hidden["id"]}
                },
            ).json()["code"]
            == "MODEL_VISIBILITY_CONFLICT"
        )
        assert (
            ui.http.patch(
                "settings", json={"title_config": {**title(go), "source": "zen"}}
            ).status_code
            == 409
        )
        ui.http.patch(
            "settings",
            json={
                "title_config": title(go),
                "branch_summary": {"harness_id": "opencode", "model": go["id"]},
            },
        ).raise_for_status()
        assert (
            ui.http.patch("settings", json={"auxiliary_model": "fixed"}).status_code
            == 422
        )
        assert default(ui, zen, {}).status_code == 422
        b = tree(ui)
        assert (
            send(ui, b, "hidden", 503, model=hidden["id"])["code"]
            == "MODEL_UNAVAILABLE"
        )
        assert ui.get(f"branches/{b}/usage")["quota"]["monthly_percent"] == 18
        assert not native.calls
        assert ui.get(ROOT)["connections"][-1]["nodes"] == 1
    with Browser(tmp_path) as ui:
        assert ui.get("settings")["title_config"] == title(go)
        assert ui.branch(b)["next_model"] == go["id"]
        assert KEY not in json.dumps(ui.get("settings"))
        assert KEY.encode() not in (tmp_path / "learning.sqlite3").read_bytes()
        assert KEY not in (tmp_path / "opencode-home/connections.json").read_text()


@pytest.mark.parametrize("system", ["linux", "wsl2", "windows", "macos"])
def test_unavailable_sandbox_allows_local_install_and_version_check(
    tmp_path, monkeypatch, system
):
    from version_samples import Samples

    from sandbox import policy
    from sandbox.models import Component

    samples=Samples(monkeypatch,tmp_path)
    samples.cache(tmp_path/"opencode-home",samples.initial[1])
    monkeypatch.setattr(policy, "host_platform", lambda: system)
    monkeypatch.setattr(
        policy,
        "inspect_host",
        lambda system, _: Component(
            name=policy.component_name(system),
            status="incompatible",
        ),
    )
    installed = []
    launches = []

    async def version(self, plan, argv, password, *, probe):
        assert argv == ("--version",) and probe
        launches.append(plan.mode)
        return SimpleNamespace(
            communicate=AsyncMock(return_value=(b"2.5.1", b"")),
            returncode=0,
            stdin=None,
        )

    async def verify(sandbox,binary,package):
        installed.append(True)
        target=policy.Target(sandbox,"opencode")
        await target.select(binary)
        assert await Runtime(binary,tmp_path/"verify",target=target).version()==package.version
        return target

    monkeypatch.setattr("opencode.versions.verify_program",verify)
    monkeypatch.setattr("opencode.provider.locate",lambda *args: None)
    monkeypatch.setattr(Runtime, "_launch", version)
    with Browser(tmp_path) as ui:
        assert ui.post(ROOT + "/check", {}, 200)["error"] == "OPENCODE_MISSING"
        result=ui.post(ROOT + "/install",{},200)
        assert result["installation"]["task_id"]
        for _ in range(200):
            result=ui.get(ROOT)
            if not result["installing"]:
                break
            time.sleep(0.01)
        assert result["installation"]["stage"]=="completed"
        assert result["version"]=="2.5.1"
        assert ui.post(ROOT + "/check", {}, 200)["error"] is None
        assert installed == [True] and launches == ["direct", "direct"]
        assert ui.get("security/sandbox")["harnesses"][0]["lan_paused"]
        ui.confirm()
        assert (
            ui.wait("runs/" + send(ui, ui.root(), "主服务不受影响")["run_id"])["status"]
            == "completed"
        )


def test_disable_restart_and_reenable_preserve_custom_selection(tmp_path, native):
    with Browser(tmp_path) as ui:
        options = {
            "base_url": "https://Gateway.example.org:443/v1/",
            "model_id": "custom",
        }
        m = add(ui, "custom", **options)[0]
        default(ui, m).raise_for_status()
        b = tree(ui)
        assert (
            ui.post(
                ROOT + "/connect",
                {
                    "kind": "custom",
                    "base_url": "https://gateway.example.org/v1",
                    "model_id": "different",
                },
                409,
            )["code"]
            == "OPENCODE_CHANGED"
        )
        ui.http.patch(ROOT + "/program", json={"enabled": False}).raise_for_status()
        assert not caps(ui)["models"][0]["available"]
        assert send(ui, b, "暂时停用", 503)["code"] == "OPENCODE_UNAVAILABLE"
    with Browser(tmp_path) as ui:
        assert not ui.get(ROOT)["enabled"]
        assert send(ui, b, "仍未启用", 503)["code"] == "OPENCODE_UNAVAILABLE"
        assert not native.calls
        ui.http.patch(ROOT + "/program", json={"enabled": True}).raise_for_status()
        assert ui.branch(b)["next_model"] == caps(ui)["models"][0]["id"] == m["id"]
        assert ui.wait("runs/" + send(ui, b, "恢复")["run_id"])["status"] == "completed"
        assert len(native.calls) == 1


def test_provider_switch_survives_restart_without_changing_grants(tmp_path, native):
    with Browser(tmp_path) as ui:
        go = add(ui)[3]
        (free,) = add(ui, "free")
        default(ui, go, {free["connection_id"]: [free["id"]]}).raise_for_status()
        set_lan(ui, go)
        b = tree(ui)
        result = send(ui, b, "工作区")
        assert ui.wait("runs/" + result["run_id"])["status"] == "completed"
        path = ROOT + "/connections/" + go["connection_id"] + "/activation"
        off = {"enabled": False}
        assert ui.http.patch(path, json=off, headers=REMOTE).status_code == 403
        state = ui.http.patch(path, json=off).raise_for_status().json()
        account, other = state["connections"]
        assert not account["enabled"] and account["lan_enabled"]
        assert (
            account["quota"] is None and other["enabled"] and not other["lan_enabled"]
        )
        assert ui.get(f"branches/{b}/usage")["quota"]["monthly_percent"] is None
        assert [m["id"] for m in caps(ui)["models"]] == [free["id"]]
        assert send(ui, b, "已停用", 503)["code"] == "OPENCODE_UNAVAILABLE"
        assert ui.branch(b)["next_model"] == go["id"]
        assert len(native.calls) == 1
        other_run = send(ui, b, "继续", model=free["id"])
        assert ui.wait("runs/" + other_run["run_id"])["status"] == "completed"
        assert native.calls[-1][1] == free["native_id"]

    with Browser(tmp_path) as ui:
        ui.post(ROOT + "/check", {}, 200)
        account = ui.get(ROOT)["connections"][0]
        assert not account["enabled"] and account["checked_at"] is None
        assert [m["id"] for m in caps(ui)["models"]] == [free["id"]]
        state = ui.http.patch(path, json={"enabled": True}).raise_for_status().json()
        account = state["connections"][0]
        assert account["id"] == go["connection_id"] and account["checked_at"]
        assert account["enabled"] and account["lan_enabled"]
        assert ui.branch(tree(ui))["next_model"] == go["id"]
        assert len(native.calls) == 2


def test_activation_failure_keeps_old_state_and_no_grants(
    tmp_path, native, monkeypatch
):
    with Browser(tmp_path) as ui:
        (free,) = add(ui, "free")
        path = ROOT + "/connections/" + free["connection_id"]
        with monkeypatch.context() as patch:
            patch.setattr(OpenCodeAcpProvider, "save", Mock(side_effect=OSError(KEY)))
            res = ui.http.patch(path + "/activation", json={"enabled": False})
            assert res.status_code == 503 and KEY not in res.text
            assert ui.get(ROOT)["connections"][0]["enabled"]
            assert caps(ui)["models"][0]["available"]
        ui.http.patch(path + "/activation", json={"enabled": False}).raise_for_status()
        monkeypatch.setattr(Connection, "check", AsyncMock(side_effect=OSError(KEY)))
        res = ui.http.patch(path + "/activation", json={"enabled": True})
        assert res.status_code == 503 and KEY not in res.text
        account = ui.get(ROOT)["connections"][0]
        assert not account["enabled"] and not account["lan_enabled"]
        assert not caps(ui)["models"]
        assert ui.http.delete(path).raise_for_status().json()["connections"] == []


def test_summary_visibility_and_atomic_clear(tmp_path, native):
    with Browser(tmp_path) as ui:
        zen, other, _, go, _ = add(ui)
        config = {"harness_id": "opencode", "model": other["id"]}
        default(ui, go, {go["connection_id"]: [other["id"]]}).raise_for_status()
        ui.http.patch("settings", json={"branch_summary": config}).raise_for_status()
        assert default(ui, zen, {}).json()["code"] == "MODEL_VISIBILITY_CONFLICT"
        assert ui.get("settings")["branch_summary"] == config
        response = ui.http.patch(
            "settings",
            json={
                "harness_preferences": {
                    "opencode": {
                        "model": go["id"],
                        "effort": None,
                        "visible_models": {go["connection_id"]: [go["id"]]},
                    }
                },
                "branch_summary": None,
            },
        )
        assert response.raise_for_status().json()["branch_summary"] is None


def test_legacy_connection_and_hidden_summary_are_not_lost(tmp_path, native):
    with Browser(tmp_path) as ui:
        ui.confirm()
        zen, _, _, go, _ = add(ui)
        default(ui, go).raise_for_status()
        summary = {"harness_id": "opencode", "model": zen["id"]}
        # Simulate settings accepted by the old version, including a hidden
        # summary model that has never been selected for ordinary questions.
        assert ui.http.portal is not None
        ui.http.portal.call(
            ui.app.state.jobs.db.call,
            lambda d: preferences(d, {"branch_summary": summary}),
        )
    path = tmp_path / "opencode-home" / "connections.json"
    manifest = json.loads(path.read_text())
    manifest["connections"][0].pop("enabled")
    path.write_text(json.dumps(manifest))
    with Browser(tmp_path) as ui:
        assert ui.get(ROOT)["connections"][0]["enabled"]
        assert ui.get("settings")["branch_summary"] == summary
        root = ui.root()
        ui.ask(root, "保留历史")
        second = ui.ask(root, "分叉来源")
        ui.app.state.jobs.cfg.budget = 400
        failure = ui.child(second, "不得发给隐藏模型")
        assert failure["error"]["code"] == "SUMMARY_NOT_CONFIGURED"
        assert not native.calls
        default(ui, go, {go["connection_id"]: [go["id"], zen["id"]]}).raise_for_status()
        assert ui.child(second, "重新启用摘要")["status"] == "ready"
        assert [call[1] for call in native.calls] == [zen["native_id"]]


def test_free_selection_cannot_become_paid_at_dispatch(tmp_path, native, monkeypatch):
    with Browser(tmp_path) as ui:
        account = add(ui)
        free = next(m for m in account if m["billing"] == "free")
        default(ui, free).raise_for_status()
        b = tree(ui)
        service = ui.app.state.jobs.resolve("opencode")
        connection = service.connections[free["connection_id"]]
        # Even if the last catalog probe just ran, a paid Console account
        # must not dispatch to a model that is no longer free.
        connection.last_check = time.monotonic()

        async def reprice():
            connection.models = catalog(
                connection.profile, [raw("opencode", "cheap", 1)]
            )

        monkeypatch.setattr(connection, "check", reprice)
        run = ui.wait("runs/" + send(ui, b, "不能自动计费")["run_id"])
        assert run["error"]["code"] == "OPENCODE_CHANGED"
        (paid,) = caps(ui)["models"]
        assert paid["native_id"] == free["native_id"]
        assert paid["billing"] == "paid" and paid["id"] != free["id"]
        assert ui.branch(b)["next_model"] == free["id"]
        assert (
            ui.post("runs/" + run["run_id"] + "/retry", {}, 409)["code"]
            == "OPENCODE_CHANGED"
        )
        assert not native.calls


def test_switch_rebuild_and_retry_identity(tmp_path, native):
    with Browser(tmp_path) as ui:
        zen, _, _, go, _ = add(ui)
        provider = add(ui, "provider", provider="deepseek")[0]
        default(
            ui,
            go,
            {
                go["connection_id"]: [zen["id"]],
                provider["connection_id"]: [provider["id"]],
            },
        ).raise_for_status()
        b = tree(ui)
        for q in ["first", "second"]:
            assert ui.wait("runs/" + send(ui, b, q)["run_id"])["status"] == "completed"
        assert (
            native.calls[0][0] == native.calls[1][0]
            and "first" not in native.calls[1][-1]
        )
        ui.http.patch(
            f"branches/{b}/preferences",
            json={"model": zen["id"], "effort": None, "preference_revision": 1},
        ).raise_for_status()
        assert ui.get(f"branches/{b}/usage")["quota"]["monthly_percent"] is None
        native.failure = True
        r = ui.wait("runs/" + send(ui, b, "switch")["run_id"])
        assert r["error"]["code"] == "OPENCODE_LIMIT" and KEY not in str(r)
        assert (
            native.calls[2][0] != native.calls[1][0] and "first" in native.calls[2][-1]
        )
        assert native.calls[2][1] == "opencode/same"
        assert (
            ui.post(ROOT + "/connect", {"kind": "console", "key": KEY}, 409)["code"]
            == "OPENCODE_CHANGED"
        )
        set_lan(ui, go)
        replacement = add(ui, replace_id=go["connection_id"])[0]
        assert not replacement["lan_enabled"] and replacement["id"] != zen["id"]
        native.failure = False
        assert (
            ui.post("runs/" + r["run_id"] + "/retry", {}, 409)["code"]
            == "OPENCODE_CHANGED"
        )
        assert len(native.calls) == 3
        assert ui.branch(b)["next_model"] == zen["id"]
        assert ui.get(ROOT)["connections"][0]["provider"] == "deepseek"


def test_unshared_usage_filtered_on_http_and_live_revocation(tmp_path, native):
    with Browser(tmp_path) as ui:
        go = add(ui)[3]
        default(ui, go).raise_for_status()
        b = tree(ui)
        path = f"branches/{b}/usage"
        local = ui.get(path)["quota"]
        assert local["monthly_percent"] == 18
        assert (
            ui.http.get(path, headers=REMOTE).json()["quota"]["monthly_percent"] is None
        )
        assert (
            ui.http.get(ROOT, headers=REMOTE).json()["connections"][0]["quota"] is None
        )
        set_lan(ui, go)
        assert (
            ui.http.get(path, headers=REMOTE).json()["quota"]["monthly_percent"] == 18
        )
        with ui.http.websocket_connect(WS, headers=REMOTE) as ws:
            subscribe(ws, b)
            set_lan(ui, go, False)
            ws.send_json({"type": "subscribe", "branch_ids": [b]})
            # An update already sent before revocation may arrive first.
            for _ in range(4):
                event = ws.receive_json()
                assert event["type"] != "subscribed", "missing revocation update"
                if (
                    event["type"] == "usage.updated"
                    and event["quota"]["monthly_percent"] is None
                ):
                    break
            else:
                pytest.fail("No filtered quota arrived after revocation")
            q = event["quota"]
            assert (
                q["monthly_percent"]
                is q["week_percent"]
                is q["five_hour_percent"]
                is None
            )
            assert not q["expires_at"] and not q["resets_at"]
            assert q["pool_id"] == local["pool_id"] and q["seq"] >= local["seq"]
        assert ui.get(path)["quota"]["monthly_percent"] == 18


def test_lan_authority_after_queue(tmp_path, native):
    with Browser(tmp_path) as ui:
        go = add(ui)[3]
        free = add(ui, "free")[0]
        default(ui, go, {free["connection_id"]: [free["id"]]}).raise_for_status()
        b = tree(ui)
        origin = ui.http.headers.pop("origin")
        assert ui.get(ROOT)["local"]
        assert ui.http.post(ROOT + "/check").status_code == 403
        ui.http.headers["origin"] = origin
        ui.http.headers.update(REMOTE)
        assert not ui.get(ROOT)["local"]
        oc = next(
            c
            for c in ui.get("capabilities")["harnesses"]
            if c["harness_id"] == "opencode"
        )
        assert not any(m["available"] for m in oc["models"])
        assert default(ui, go).status_code == 403
        for method, path, body in [
            ("POST", "/install", {}),
            ("POST", "/check", {}),
            ("POST", "/login", {"kind": "console"}),
            ("PATCH", "/program", {"enabled": False}),
            ("POST", "/connect", {"kind": "free"}),
            ("PATCH", "/connections/" + go["connection_id"], {"enabled": True}),
            ("DELETE", "/connections/" + go["connection_id"], {}),
        ]:
            assert ui.http.request(method, ROOT + path, json=body).status_code == 403
        assert send(ui, b, "no", 403)["code"] == "PERMISSION_DENIED"
        del ui.http.headers["X-Curio-Remote"]
        set_lan(ui, go)
        jobs = ui.app.state.jobs
        jobs.limits["opencode"] = asyncio.Semaphore(0)
        ui.http.headers.update(REMOTE)
        assert (
            send(ui, b, "other", 403, model=free["id"])["code"] == "PERMISSION_DENIED"
        )
        r = send(ui, b, "queued")
        del ui.http.headers["X-Curio-Remote"]
        assert (
            ui.http.patch(
                ROOT + "/connections/" + go["connection_id"] + "/activation",
                json={"enabled": False},
            ).json()["code"]
            == "OPENCODE_BUSY"
        )
        assert (
            ui.http.delete(ROOT + "/connections/" + go["connection_id"]).status_code
            == 409
        )
        set_lan(ui, go, False)
        assert ui.http.portal is not None
        ui.http.portal.call(jobs.limits["opencode"].release)
        assert ui.wait("runs/" + r["run_id"])["error"]["code"] == "PERMISSION_DENIED"
        ui.http.headers.update(REMOTE)
        assert (
            ui.post("runs/" + r["run_id"] + "/retry", {}, 403)["code"]
            == "PERMISSION_DENIED"
        )
        assert not native.calls


@pytest.mark.parametrize("paused", [False, True])
def test_protected_summary_and_optional_title(tmp_path, native, paused):
    with Browser(tmp_path) as ui:
        ui.confirm()
        go = add(ui)[3]
        other = add(ui, "provider", provider="google")[0]
        default(ui, go, {other["connection_id"]: [other["id"]]}).raise_for_status()
        root = ui.root()
        r1 = ui.ask(root, "第一步")
        r2 = ui.ask(root, "第二步")
        ui.http.patch(
            "settings",
            json={
                "title_config": title(go),
                "branch_summary": {"harness_id": "opencode", "model": other["id"]},
            },
        ).raise_for_status()
        if paused:
            set_lan(ui, go)
            set_lan(ui, other)
            ui.http.patch("security/sandbox", json={"mode": "off"}).raise_for_status()
        ui.http.headers.update(REMOTE)
        direct = ui.child(r2, "可直接提问")
        assert ui.wait("runs/" + direct["run_id"])["status"] == "completed"
        assert not native.calls and "第一步" in ui.agent.calls[-1][-1]
        ui.app.state.jobs.cfg.budget = 400
        failed = ui.child(r2, "需要摘要")
        assert (
            failed["status"] == "failed"
            and failed["error"]["code"] == "PERMISSION_DENIED"
        )
        ready = ui.child(r1, "标题无权", title="")
        assert ui.wait("runs/" + ready["run_id"])["status"] == "completed"
        assert not native.calls
        del ui.http.headers["X-Curio-Remote"]
        ui.child(r2, "需要标题", title="")
        for _ in range(100):
            if len(native.calls) >= 2:
                break
            time.sleep(0.02)
        assert [x[1] for x in native.calls] == [other["native_id"], go["native_id"]]
        assert native.tools == [frozenset(), frozenset()]  # neither gets tools
        assert "第一步" in native.calls[0][2] and "第二步" not in native.calls[0][2]
        assert "需要标题" in native.calls[1][2] and "第一步" not in native.calls[1][2]


def test_go_missing_expired_and_zero(monkeypatch):
    usage = GoUsage()
    clock = [1000]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    usage.update(
        {
            "budgets": [{"limit": 10, "spent": 2, "resetsAt": 1005000}],
            "go": {
                "rolling": {"percent": 100, "resetsAt": 1005000},
                "weekly": {"percent": -2},
                "monthly": {"percent": 80.2, "resetsAt": 1010000},
            },
        }
    )
    q = usage.snapshot("opencode:1:go")
    assert usage.current_budgets()[0]["spent"] == 2
    assert q["five_hour_percent"] == 0 and q["week_percent"] is None
    assert q["monthly_percent"] == pytest.approx(19.8)
    assert usage.snapshot("opencode:1:zen")["monthly_percent"] is None
    clock[0] += 6
    q2 = usage.snapshot("opencode:1:go")
    assert usage.current_budgets() == []
    assert q2["five_hour_percent"] is None and q2["seq"] > q["seq"]


def test_strict_custom_endpoint_and_price():
    for bad in (
        "http://remote.com",
        "https://example.org?secret",
        "file:///local",
        "https://user:pass@host",
        "https://host/{file:abc}",
        "https://host\\evil",
    ):
        with pytest.raises(Fault):
            endpoint(bad)
    assert endpoint("http://localhost:1234/api/") == "http://localhost:1234/api"
    assert endpoint("https://EXAMPLE.org:443/V1/") == "https://example.org/V1"
    assert endpoint("http://[::1]:80/v1") == "http://[::1]/v1"
    assert price([{"input": 0}]) == "unknown"
    assert price([{"input": 0, "output": 0, "cache": {"read": 1}}]) == "paid"
    config = configuration({})
    assert config["agents"]["title"]["disabled"]
    assert all(x["effect"] == "deny" for x in config["permissions"])


def test_backup_restores_old_selection_but_not_credentials_or_grants(tmp_path, native):
    with Browser(tmp_path) as ui:
        old = add(ui)[3]
        default(ui, old).raise_for_status()
        set_lan(ui, old)
        b = tree(ui)
        first = send(ui, b, "已保存的对话记录")
        assert ui.wait("runs/" + first["run_id"])["status"] == "completed"
        old_dir = tmp_path / "opencode-home" / "profiles" / old["connection_id"]
        (old_dir / "simulated-native-file").write_text(KEY)
        backup = ui.post("backups", status=200)["id"]
        files = [f for f in (tmp_path / "backups").rglob("*") if f.is_file()]
        assert files and not any(KEY.encode() in f.read_bytes() for f in files)
        export = ui.get(f"projects/{ui.pid}/export")
        assert KEY not in str(export) and "simulated-native-file" not in str(export)
        changed = add(ui, replace_id=old["connection_id"])[3]
        assert not old_dir.exists()
        default(ui, changed).raise_for_status()
        ui.post(f"backups/{backup}/restore", {"confirm": True}, 200)
        assert ui.branch(b)["next_model"] == old["id"]
        assert (
            ui.get("settings")["harness_preferences"]["opencode"]["model"] == old["id"]
        )
        active = ui.get(ROOT)["connections"]
        assert len(active) == 1 and active[0]["id"] == changed["connection_id"]
        assert not active[0]["lan_enabled"]
        assert send(ui, b, "重试", 409)["code"] == "OPENCODE_CHANGED"
        assert len(native.calls) == 1
        assert not old_dir.exists()


def test_device_login_cancellation_and_success(tmp_path, native, monkeypatch):
    from opencode import routes

    class Device:
        def __init__(self, runtime):
            self.runtime = runtime

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def ready(self, provider):
            assert provider == "opencode"

        async def request(self, path, data=None):
            if data:
                assert data == {"methodID": "device"}
                return {
                    "mode": "auto",
                    "url": "https://opencode.ai/authorize",
                    "attemptID": "con_abc123",
                    "instructions": "Enter code: DEMO-TEST",
                }
            assert path.endswith("/con_abc123")
            return {"status": "complete"}

    monkeypatch.setattr(routes, "Manager", Device)
    with Browser(tmp_path) as ui:
        for cancel in (True, False):
            assert (
                ui.post(ROOT + "/login", {"kind": "console"}, 200)["login"]["state"]
                == "pending"
            )
            for _ in range(60):
                if ui.get(ROOT)["login"].get("code"):
                    break
                time.sleep(0.02)
            assert ui.get(ROOT)["login"]["code"] == "DEMO-TEST"
            assert "DEMO-TEST" not in str(ui.http.get(ROOT, headers=REMOTE).json())
            assert ui.http.delete(ROOT + "/login", headers=REMOTE).status_code == 403
            if cancel:
                assert (
                    ui.http.delete(ROOT + "/login").json()["login"]["state"] == "idle"
                )
                assert not ui.get(ROOT)["connections"]
                assert not list((tmp_path / "opencode-home" / "profiles").iterdir())
        result = ui.get(ROOT)
        for _ in range(120):
            result = ui.get(ROOT)
            if result["login"]["state"] != "pending":
                break
            time.sleep(0.02)
        assert result["login"]["state"] == "complete"
        assert "DEMO-TEST" not in str(result)
        assert result["connections"][0]["method"] == "oauth"
        assert not result["connections"][0]["lan_enabled"]
        assert not native.calls


def test_management_faults_do_not_grant_or_expose_credentials(
    tmp_path, native, monkeypatch
):
    with Browser(tmp_path) as ui:
        m = add(ui)[3]
        for patch in [{"alias": KEY}, {"key": KEY + "\nsecond-line"}, {"script": KEY}]:
            response = ui.http.post(
                ROOT + "/connect",
                json={"kind": "provider", "provider": "deepseek", "key": KEY, **patch},
            )
            assert response.status_code == 422 and KEY not in response.text

        def denied(self):
            raise OSError(KEY)

        monkeypatch.setattr(OpenCodeAcpProvider, "save", denied)
        result = ui.http.patch(
            ROOT + "/connections/" + m["connection_id"], json={"enabled": True}
        )
        assert result.status_code == 503 and KEY not in result.text
        assert not ui.get(ROOT)["connections"][0]["lan_enabled"]
        assert not native.calls


@pytest.fixture
def local_oc(tmp_path, monkeypatch):
    folder = tmp_path / "user" / "opencode"
    folder.mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(folder.parent))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(folder.parent))
    for name in ("OPENCODE_CONFIG_DIR", "OPENCODE_DB", "OPENCODE_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    return folder


def test_import_local_choice_identity_and_privacy(tmp_path, native, local_oc):
    import sqlite3
    from contextlib import closing

    legacy = local_oc / "auth.json"
    legacy.write_text(json.dumps({"openai": {"type": "api", "key": "old"}}))
    db = local_oc / "opencode.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "create table credential(id, integration_id, label, active, time_updated, value)"
        )
        conn.executemany(
            "insert into credential values(?,?,?,?,?,?)",
            [
                (
                    "personal-identifier",
                    "deepseek",
                    KEY,
                    1,
                    1,
                    json.dumps({"type": "key", "key": KEY}),
                ),
                (
                    "other",
                    "deepseek",
                    "another",
                    0,
                    1,
                    json.dumps({"type": "key", "key": "unselected"}),
                ),
                (
                    "ext",
                    "azure",
                    "private",
                    1,
                    1,
                    json.dumps({"type": "external", "metadata": {"token": KEY}}),
                ),
            ],
        )
        conn.commit()
    original = db.read_bytes()
    with Browser(tmp_path / "app") as ui:
        assert ui.post(ROOT + "/local-providers", {}, 200)[0]["provider"] == "azure"
        rows = ui.post(ROOT + "/local-providers", {}, 200)
        assert len(rows) == 3
        unsupported, first, second = rows
        assert unsupported["status"] == "unsupported"
        assert first["active"] and not second["active"] and first["id"] != second["id"]
        assert (first["account"], second["account"]) == (1, 2)
        for private in (KEY, "personal-identifier", "unselected", "another", "openai"):
            assert private not in json.dumps(rows)
        selected = {"id": first["id"]}
        for url in ("/local-providers", "/import"):
            res = ui.http.post(ROOT + url, json=selected, headers=REMOTE)
            assert res.status_code == 403
        ui.post(ROOT + "/import", {"id": unsupported["id"]}, 409)
        ui.post(ROOT + "/import", {"id": "0" * 64}, 409)
        ui.post(ROOT + "/import", {**selected, "base_url": "https://example.org"}, 422)
        assert not ui.get(ROOT)["connections"]
        state = ui.post(ROOT + "/import", selected, 200)
        [c] = state["connections"]
        assert c["enabled"] and not c["lan_enabled"] and c["provider"] == "deepseek"
        assert KEY not in json.dumps([state, caps(ui), ui.get("settings")])
        manifest = tmp_path / "app" / "opencode-home" / "connections.json"
        assert KEY not in manifest.read_text()
        assert not native.calls
        assert ui.post(ROOT + "/local-providers", {}, 200)[1]["status"] == "configured"
        ui.post(ROOT + "/import", selected, 409)
        ui.http.delete(ROOT + "/connections/" + c["id"]).raise_for_status()
        assert db.read_bytes() == original
        assert ui.post(ROOT + "/local-providers", {}, 200)[1]["status"] == "available"
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("update credential set time_updated=2")
            conn.commit()
        assert (
            ui.post(ROOT + "/import", selected, 409)["code"] == "OPENCODE_LOCAL_CHANGED"
        )


def test_import_custom_config_and_legacy(tmp_path, native, local_oc):
    auth = local_oc / "auth.json"
    auth.write_text(json.dumps({"opencode-go": {"type": "api", "key": KEY}}))
    config = local_oc / "opencode.jsonc"
    custom = {
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": "https://example.org/api", "apiKey": KEY},
        "models": {
            "same": {},
            "extra": {},
            "disabled": {"disabled": True},
            "other-host": {"settings": {"baseURL": "https://other.example"}},
        },
    }
    config.write_text(
        '{\n// global\n"provider":' + json.dumps({"gateway": custom}) + ",\n}"
    )
    with Browser(tmp_path / "app") as ui:
        console, gateway = ui.post(ROOT + "/local-providers", {}, 200)
        assert console["kind"] == "console"
        assert gateway["models"] == 2 and gateway["destination"] == "example.org"
        assert KEY not in json.dumps([console, gateway])
        selected = {"id": gateway["id"]}
        ui.post(ROOT + "/import", selected, 200)
        assert {m["native_id"] for m in caps(ui)["models"]} == {
            "ct-custom/same",
            "ct-custom/extra",
        }
        assert ui.post(ROOT + "/local-providers", {}, 200)[1]["status"] == "configured"
        state = ui.post(ROOT + "/import", {"id": console["id"]}, 200)
        assert [c["kind"] for c in state["connections"]] == ["custom", "console"]
        assert KEY not in json.dumps(state) and not native.calls


def levels(model):
    return [e["value"] for e in model["efforts"]]


def test_effort_import_and_independent_overrides(tmp_path, native, local_oc):
    spec = {
        "npm": "@ai-sdk/openai-compatible",
        "options": {"baseURL": "https://example.org/api", "apiKey": KEY},
        "models": {
            "same": {
                "settings": {"reasoningEffort": "medium"},
                "variants": {
                    "quick": {"reasoningEffort": "low", "headers": {"test": KEY}},
                    "slow": {"body": {"reasoning_effort": "high", "other": KEY}},
                    "unsafe name": {},
                    "removed": {"disabled": True},
                },
            },
            "extra": {},
        },
    }
    config = local_oc / "opencode.jsonc"
    config.write_text("// user config\n" + json.dumps({"provider": {"gateway": spec}}))
    app = tmp_path / "app"
    with Browser(app) as ui:
        [source] = ui.post(ROOT + "/local-providers", {}, 200)
        ui.post(ROOT + "/import", {"id": source["id"]}, 200)
        first, second = caps(ui)["models"]
        assert first["effort_source"] == "imported"
        assert levels(first) == ["default", "quick", "slow"]
        assert second["effort_source"] == "fallback"
        assert levels(second) == ["default", "low", "medium", "high", "xhigh", "max"]
        path = ROOT + "/connections/" + first["connection_id"] + "/efforts"
        patch = {"model": first["id"], "efforts": ["default", "quick", "minimal"]}
        assert ui.http.patch(path, json=patch, headers=REMOTE).status_code == 403
        for invalid in (
            [],
            ["low"],
            ["default", "default"],
            ["default", "a/b"],
            ["default", "a" * 65],
        ):
            assert (
                ui.http.patch(path, json=dict(patch, efforts=invalid)).status_code
                == 422
            )
        assert (
            ui.http.patch(ROOT + "/connections/other/efforts", json=patch).status_code
            == 409
        )
        default(ui, first).raise_for_status()
        ui.http.patch(path, json=patch).raise_for_status()
        assert levels(caps(ui)["models"][1]) == levels(second)
        assert not native.calls
    manifest = (app / "opencode-home" / "connections.json").read_text()
    assert KEY not in manifest
    profile = json.loads(manifest)["connections"][0]
    assert profile["imported_efforts"]["ct-custom/same"] == {
        "body": {"reasoning_effort": "medium"},
        "variants": {
            "quick": {"body": {"reasoning_effort": "low"}},
            "slow": {"body": {"reasoning_effort": "high"}},
        },
    }
    config.unlink()
    with Browser(app) as ui:
        current = caps(ui)["models"][0]
        assert (
            current["effort_source"] == "manual" and levels(current) == patch["efforts"]
        )
        assert current["original_efforts"] == levels(first)
        b = tree(ui)
        assert (
            send(ui, b, "档位已移除", 422, model=first["id"], effort="slow")["code"]
            == "UNSUPPORTED_EFFORT"
        )
        assert (
            ui.wait("runs/" + send(ui, b, "沿用旧设置")["run_id"])["status"]
            == "completed"
        )
        ui.http.patch(path, json=dict(patch, efforts=None)).raise_for_status()
        assert levels(caps(ui)["models"][0]) == levels(first)


def test_effort_native_catalog_and_imported_capabilities(tmp_path, native, local_oc):
    variants = {
        "same": {"capabilities": {"reasoning": {"effort": ["low", "high", "low"]}}},
        "extra": {
            "variants": {
                "detail": {"thinking": {"type": "enabled", "budgetTokens": 8192}}
            }
        },
    }
    entry = {"settings": {"apiKey": KEY}, "models": variants}
    (local_oc / "opencode.json").write_text(
        json.dumps({"providers": {"deepseek": entry}})
    )
    with Browser(tmp_path / "app") as ui:
        [source] = ui.post(ROOT + "/local-providers", {}, 200)
        ui.post(ROOT + "/import", {"id": source["id"]}, 200)
        first, second, _ = caps(ui)["models"]
        assert levels(first) == ["default", "low", "high"]
        assert levels(second) == ["default", "detail"]
    profile = {
        "id": "test",
        "provider": "deepseek",
        "kind": "provider",
        "alias": "test",
        "lan_enabled": False,
    }
    models = catalog(
        profile, [dict(raw("deepseek"), variants=[{"id": "auto"}, {"id": "auto"}])]
    )
    [item] = models.values()
    assert item["effort_source"] == "native" and levels(item) == ["default", "auto"]
    profile["effort_overrides"] = {"deepseek/same": ["default", "auto", "high"]}
    cfg = configuration(profile, models=models)
    assert cfg["providers"]["deepseek"]["models"]["same"]["variants"] == [
        {"id": "high", "settings": {"reasoningEffort": "high"}}
    ]


def test_effort_guards_and_rollback(tmp_path, native, monkeypatch):
    with Browser(tmp_path) as ui:
        m = add(ui)[0]
        default(ui, m).raise_for_status()
        path = ROOT + "/connections/" + m["connection_id"] + "/efforts"
        body = {"model": m["id"], "efforts": ["default"]}
        for use in (
            {"title_config": dict(title(m), effort="high")},
            {
                "title_config": None,
                "branch_summary": {
                    "harness_id": "opencode",
                    "model": m["id"],
                    "effort": "low",
                },
            },
            {
                "branch_summary": None,
                "harness_preferences": {
                    "opencode": {
                        "model": m["id"],
                        "effort": "medium",
                        "visible_models": {m["connection_id"]: [m["id"]]},
                    }
                },
            },
        ):
            ui.http.patch("settings", json=use).raise_for_status()
            assert (
                ui.http.patch(path, json=body).json()["code"]
                == "OPENCODE_EFFORT_IN_USE"
            )
        default(ui, m, {m["connection_id"]: [m["id"]]}).raise_for_status()
        with monkeypatch.context() as ctx:
            ctx.setattr(ui.app.state.jobs, "using_model", lambda check: check(m["id"]))
            assert ui.http.patch(path, json=body).json()["code"] == "OPENCODE_BUSY"
        monkeypatch.setattr(OpenCodeAcpProvider, "save", Mock(side_effect=OSError(KEY)))
        response = ui.http.patch(path, json=body)
        assert response.status_code == 503 and KEY not in response.text
        assert levels(caps(ui)["models"][0]) == levels(m)


def test_import_untrusted_or_stale_source(tmp_path, native, local_oc, monkeypatch):
    with Browser(tmp_path / "app") as ui:
        assert not ui.post(ROOT + "/local-providers", {}, 200)
        config = local_oc / "opencode.json"
        config.write_text("{" + KEY)
        problem = ui.post(ROOT + "/local-providers", {}, 422)
        assert problem["code"] == "OPENCODE_LOCAL_READ" and KEY not in str(problem)
        config.write_text(
            json.dumps(
                {
                    "providers": {
                        "bad": {
                            "package": "untrusted-plugin",
                            "settings": {
                                "baseURL": "https://example.org",
                                "apiKey": KEY,
                            },
                        },
                        "env": {"settings": {"apiKey": "{env:NOT_A_PROVIDER_KEY}"}},
                        "leak": {
                            "package": "@opencode/ai/providers/openai-compatible",
                            "settings": {
                                "baseURL": "https://example.org/?secret=" + KEY
                            },
                        },
                    }
                }
            )
        )
        rows = ui.post(ROOT + "/local-providers", {}, 200)
        assert len(rows) == 3 and all(x["status"] == "unsupported" for x in rows)
        assert KEY not in str(rows)
        for row in rows:
            ui.post(ROOT + "/import", {"id": row["id"]}, 409)
        config.unlink()
        auth = local_oc / "auth.json"
        auth.write_text(json.dumps({"openai": {"type": "api", "key": KEY}}))
        [entry] = ui.post(ROOT + "/local-providers", {}, 200)
        auth.write_text("{}")
        ui.post(ROOT + "/import", {"id": entry["id"]}, 409)
        auth.write_text(json.dumps({"openai": {"type": "api", "key": KEY}}))
        monkeypatch.setattr(
            Connection, "check", AsyncMock(side_effect=RuntimeError(KEY))
        )
        problem = ui.post(ROOT + "/import", {"id": entry["id"]}, 503)
        assert KEY not in str(problem) and not ui.get(ROOT)["connections"]
        assert not list((tmp_path / "app" / "opencode-home" / "profiles").glob("*"))
        assert not native.calls


def test_import_oauth_is_scoped(tmp_path, native, local_oc, monkeypatch):
    copy = AsyncMock()
    monkeypatch.setattr(Connection, "import_oauth", copy)
    auth = local_oc / "auth.json"

    def write(server, provider="opencode"):
        value = {
            "type": "oauth",
            "access": KEY,
            "refresh": KEY,
            "expires": 123,
            "metadata": {"server": server, "orgID": "org", "untrusted": KEY},
        }
        auth.write_text(json.dumps({provider: value}))

    with Browser(tmp_path / "app") as ui:
        write("https://example.org")
        [row] = ui.post(ROOT + "/local-providers", {}, 200)
        ui.post(ROOT + "/import", {"id": row["id"]}, 422)
        copy.assert_not_awaited()
        write("https://opencode.ai/console")
        [row] = ui.post(ROOT + "/local-providers", {}, 200)
        result = ui.post(ROOT + "/import", {"id": row["id"]}, 200)
        assert result["connections"][0]["method"] == "oauth"
        assert KEY not in json.dumps([row, result])
        assert copy.await_args is not None
        assert copy.await_args.args[0]["metadata"] == {"orgID": "org"}
        # Third-party OAuth must never poll the Console workspace or verify
        # its account against the unrelated "opencode" integration.
        write(None, "openai")
        [row] = ui.post(ROOT + "/local-providers", {}, 200)
        ui.post(ROOT + "/import", {"id": row["id"]}, 200)
        service = ui.app.state.jobs.resolve("opencode")
        assert {
            c.profile["provider"]: c.poll_usage for c in service.connections.values()
        } == {"opencode": True, "openai": False}
