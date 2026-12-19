"""Offline management, capability and authorization checks. All identities are synthetic."""

import asyncio
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import yaml
from test_api import Browser

from db import Fault
from dsh_cli import imports, login, programs, provider, routes
from dsh_cli.client import Client, Stream
from dsh_cli.profiles import OFFICIAL, Route
from dsh_cli.runtime import READ, SEARCH
from dsh_cli.verification import evidence
from sandbox import policy
from sandbox.models import Component

BASE = "connection/dsh"
KEY = "synthetic-long-value-0011"
REMOTE = {"X-Curio-Remote": "1"}


@pytest.fixture
def machine(tmp_path, monkeypatch):
    binary = tmp_path / "dummy"
    binary.write_bytes(b"example")
    binary.chmod(0o700)
    home = tmp_path / "external"
    home.mkdir()
    machine = SimpleNamespace(
        binary=binary,
        home=home,
        status="ready",
        reads=0,
        inspections=[],
        prompts=[],
        account="fixture",
    )
    monkeypatch.setenv("DSH_HOME", str(home))
    monkeypatch.setattr(policy, "host_platform", lambda: "linux")
    monkeypatch.setattr(
        policy,
        "inspect_host",
        lambda *_: Component(name="Bubblewrap", status=machine.status),
    )
    monkeypatch.setattr(programs, "entries", lambda: [binary])

    def layout(path, managed=None):
        if path != binary:
            raise FileNotFoundError
        return programs.Candidate(
            path,
            None,
            path,
            "cli",
            (path,),
            (path,),
            programs.stamp((path,)),
            "0.3.0-rc.3",
        )

    async def probe(path, *args):
        if path != binary:
            raise Fault("DSH_VERSION", 422)
        return layout(path)

    monkeypatch.setattr(programs, "layout", layout)
    monkeypatch.setattr(programs, "probe", probe)
    collect = imports.collect

    def counted():
        machine.reads += 1
        return collect()

    monkeypatch.setattr(imports, "collect", counted)

    async def identify(s, credential=None, show_url=None):
        if show_url:
            show_url("https://platform.deepseek.com/dsh/authorize")
            await asyncio.sleep(0.02)
        return imports.Item(
            "dsh",
            "account",
            Route(kind="account"),
            credential or grant(),
            identity=s.settings.stamp(machine.account),
            masked="t***t",
        )

    monkeypatch.setattr(login, "identify", identify)
    monkeypatch.setattr(routes, "identify", identify)

    class FakeClient:
        alive = True

        def __init__(self, runtime):
            self.runtime = runtime
            runtime.plan = runtime.target.plan
            self.completed = set()

        async def open(self):
            machine.inspections.append(self.runtime.credential)

        async def models(self):
            return {
                "example": {
                    "native_id": "example",
                    "label": "示例",
                    "context_window": 8192,
                    "efforts": [],
                    "supports_effort": False,
                }
            }

        async def close(self):
            self.alive = False

        async def generate(
            self,
            native,
            effort,
            prompt,
            delta,
            usage,
            approve,
            authorize,
            activity,
            replace=None,
        ):
            authorize()
            machine.prompts.append(
                (
                    self.runtime.credential,
                    self.runtime.reader,
                    self.runtime.search,
                    prompt,
                )
            )
            delta("OK")

    monkeypatch.setattr(provider, "Client", FakeClient)
    return machine


def grant():
    return {
        "kind": "grant",
        "payload": {
            "version": 1,
            "issuer": "https://platform.deepseek.com",
            "token": "synthetic-grant",
        },
    }


def configured(ui):
    page = ui.get(BASE)
    if page["program"]:
        return page
    result = ui.http.patch(
        BASE + "/program", json={"candidate_id": page["candidates"][0]["candidate_id"]}
    )
    assert result.is_success, result.text
    return result.json()


def models(ui, remote=False):
    response = ui.http.get("capabilities", headers=REMOTE if remote else {})
    return next(
        c["models"] for c in response.json()["harnesses"] if c["harness_id"] == "dsh"
    )


def config(home, key=KEY, protocol="openai-completions"):
    (home / ".credentials.yaml").write_text(
        yaml.safe_dump({"version": 1, "refs": {"LOCAL_TEST": key}})
    )
    profile = home / "profiles" / "alpha"
    profile.mkdir(parents=True, exist_ok=True)
    (profile / "cordis.patch.yml").write_text(
        yaml.safe_dump(
            [
                {
                    "insert": [
                        {"name": "ignore-plugin", "config": {"exec": "not executed"}}
                    ]
                },
                {
                    "id": "llm-pi-ai",
                    "config": {
                        "providers": {
                            "example": {
                                "api": protocol,
                                "apiKeyEnv": "LOCAL_TEST",
                                "baseURL": "http://localhost:10000",
                                "models": [{"id": "example"}],
                            },
                            "unsupported": {"api": "other"},
                        }
                    },
                },
            ]
        )
    )


@pytest.mark.parametrize("protocol", ["openai-completions", "anthropic-messages"])
def test_import_rechecks_and_never_copies_secrets(tmp_path, machine, protocol):
    config(machine.home, protocol=protocol)

    def preview():
        data = ui.post(BASE + "/imports/preview", {}, 200)
        assert KEY not in str(data)
        a, b = data["items"]
        assert b["unavailable_reason"] and not b["candidate_id"]
        return {"alias": "示例", "candidate_id": a["candidate_id"]}

    path = BASE + "/imports/confirm"
    with Browser(tmp_path) as ui:
        ui.http.headers.update(REMOTE)
        assert KEY not in str(ui.get(BASE))
        ui.post(BASE + "/check", {}, 200)
        configured(ui)
        assert machine.reads == 0 and not machine.prompts
        first = preview()
        config(machine.home, KEY + "x", protocol)
        assert "DSH_IMPORT_CHANGED" in str(ui.post(path, first, 409))
        again = preview()
        page = ui.post(path, again, 200)
        assert page["connections"][0]["origin"] == "host"
        assert machine.inspections[-1] == KEY + "x"
        ui.post(path, again, 409)
        assert "DSH_DUPLICATE" in str(ui.post(path, preview(), 409))
        del ui.http.headers["X-Curio-Remote"]
        assert models(ui)[0]["id"] == models(ui, True)[0]["id"]
        assert not list((tmp_path / "dsh-home").rglob("secrets/*.json"))
        assert (
            KEY
            not in next((tmp_path / "dsh-home").rglob("connections.json")).read_text()
        )
        config(machine.home, KEY + "y", protocol)
        page = ui.post(BASE + "/check", {}, 200)
        assert page["connections"][0]["error"] == "DSH_RECONFIRM"
        assert not models(ui)[0]["available"] and not models(ui, True)
        assert not machine.prompts


def test_ownership_and_model_visibility(tmp_path, machine):
    with Browser(tmp_path) as ui:
        page = configured(ui)
        original = page["program"]
        assert (
            ui.http.patch(
                BASE + "/program", json={"path": str(tmp_path / "missing")}
            ).status_code
            == 422
        )
        assert ui.get(BASE)["program"] == original
        data = {"kind": "api_key", "alias": "工作", "key": KEY}
        page = ui.post(BASE + "/connections", data, 200)
        item = page["connections"][0]
        assert not item["verified"] and item["auth_status"] == "unknown"
        assert not machine.reads and not machine.prompts
        assert KEY not in str(page) and KEY not in str(ui.get("capabilities"))
        assert len(list((tmp_path / "dsh-home").rglob("secrets/*.json"))) == 1
        path = BASE + "/connections/" + item["id"]
        model = models(ui)[0]["id"]
        assert ui.http.patch(path, json={"alias": "改名"}).is_success
        assert models(ui)[0]["id"] == model
        assert ui.http.patch(path, json={"enabled": False}).is_success
        assert not models(ui)
        assert ui.http.patch(path, json={"enabled": True}).is_success
        assert models(ui)[0]["id"] == model
        ui.http.headers.update(REMOTE)
        defaults = {"model": model, "effort": None}
        saved = ui.http.patch(
            "settings", json={"harness_preferences": {"dsh": defaults}}
        ).raise_for_status()
        assert saved.json()["harness_preferences"]["dsh"]["model"] == model
        test = {"model": model, "confirmed": False, "read": False, "search": False}
        ui.post(BASE + "/models/verify", test, 422)
        assert not machine.prompts
        result = ui.post(BASE + "/models/verify", {**test, "confirmed": True}, 200)
        assert result["text"] and not result["read_search"]
        assert machine.prompts == [(KEY, None, False, "请只回复 OK。")]
        assert ui.http.delete(path).is_success
        assert not list((tmp_path / "dsh-home").rglob("secrets/*.json"))


def test_account_requires_explicit_identity_confirmation(tmp_path, machine):
    with Browser(tmp_path) as ui:
        configured(ui)
        for cancel in [True, False]:
            state = ui.post(BASE + "/login/start", {"alias": "测试"}, 200)
            token = {"login_id": state["login"]["login_id"]}
            assert not models(ui)
            if cancel:
                assert ui.http.request("DELETE", BASE + "/login", json=token).is_success
                ui.post(BASE + "/login/complete", token, 409)
                continue
            for _ in range(100):
                if ui.get(BASE)["login"]["state"] == "ready":
                    break
                time.sleep(0.005)
            page = ui.post(BASE + "/login/complete", token, 200)
            assert "synthetic-grant" not in str(page)
            assert page["connections"][0]["auth_status"] == "authenticated"
        assert not machine.prompts


def test_host_account_change_and_program_swap(tmp_path, machine):
    (machine.home / ".credentials.yaml").write_text(
        yaml.safe_dump({"version": 1, "records": {OFFICIAL: grant()}})
    )
    with Browser(tmp_path) as ui:
        configured(ui)
        item = ui.post(BASE + "/imports/preview", {}, 200)["items"][0]
        machine.account = "another"
        assert "DSH_IMPORT_CHANGED" in str(
            ui.post(
                BASE + "/imports/confirm",
                {"alias": "测试", "candidate_id": item["candidate_id"]},
                409,
            )
        )
        machine.binary.write_bytes(b"new")
        assert ui.get(BASE)["error"] == "PROGRAM_CHANGED"
        assert not machine.prompts


@pytest.mark.parametrize(
    "url",
    [
        "http://example.net",
        "https://a:b@example.net",
        "https://example.net?key=test",
        "https://example.net/v1/messages",
        "http://169.254.169.254",
        "http://127.0.0.1/../other",
    ],
)
def test_invalid_endpoints(url):
    with pytest.raises(ValueError):
        Route.model_validate(
            {
                "kind": "custom",
                "base_url": url,
                "protocol": "openai_chat",
                "models": [{"id": "demo"}],
            }
        )


@pytest.mark.parametrize("bad", ["a: 1\na: 2", "a: &a 1\nb: *a", "a: !unsafe text"])
def test_static_yaml(tmp_path, bad):
    p = tmp_path / "config"
    p.write_text(bad)
    with pytest.raises((ValueError, yaml.YAMLError)):
        imports.read(p)


def test_stream_corrections_and_tool_evidence():
    events = []
    stream = Stream(events.append, lambda text: events.append(("replace", text)))
    for key in ["first", "second"]:
        stream.event({"event": "start", "id": key})
        fragment = {"event": "delta", "id": key, "index": 1, "text": key}
        stream.event(fragment)
        stream.event(fragment)
        stream.event({"event": "end", "id": key, "committed": key == "second"})
    stream.committed = "answer"
    stream.finish()
    assert events == ["first", ("replace", ""), "second", ("replace", "answer")]
    text = "marker 2023-10-02 [文件](#ct-file/id?line_start=1&line_end=2) 2024-10-07 [来源](https://www.python.org/downloads/release/python-3130/)"
    assert not evidence("test", set(), text, "id", "marker").read
    check = evidence("test", {READ, SEARCH}, text, "id", "marker")
    assert check.read and check.search


@pytest.mark.parametrize(
    ("tool", "permitted"), [("bash", False), (SEARCH, False), (READ, True)]
)
async def test_grants_match_a_single_call(tool, permitted):
    sent = []
    client = Client(SimpleNamespace(reader=True, search=True))
    client.calls = {"1": (tool, {"attachment_id": "id"})}
    client.allowed = {}
    client.applied = set()
    client.callbacks = (None, AsyncMock(return_value=False), lambda: None, None)
    client.sid = "test"
    client.send = lambda **payload: sent.append(payload)
    msg = {
        "id": 4,
        "params": {
            "sessionId": "test",
            "toolCall": {"toolCallId": "1"},
            "options": [
                {"kind": "allow_once", "optionId": "ok"},
                {"kind": "reject_once", "optionId": "no"},
            ],
        },
    }
    await client.permission(msg)
    await client.permission(msg)
    assert [p["result"]["outcome"]["optionId"] for p in sent] == [
        "ok" if permitted else "no",
        "no",
    ]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux desktop fixture")
def test_desktop_and_wrapper_share_fingerprint(tmp_path):
    root = tmp_path / "DeepSeek Harness"
    wrapper = root / "resources/runtime/cli/bin/dsh"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text(
        "ELECTRON_RUN_AS_NODE=1 app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
    )
    (root / "resources/app.asar").write_bytes(b"dummy")
    binary = root / "deepseek-harness"
    binary.write_bytes(b"dummy")
    binary.chmod(0o700)
    first = programs.layout(root)
    assert first.electron and first.current and programs.layout(wrapper) == first
    wrapper.write_text("unrecognized")
    assert not first.current
    with pytest.raises(ValueError):
        programs.layout(root)


def test_toolless_auxiliary_selection_and_remote_denial(tmp_path, machine):
    machine.status = "missing"
    with Browser(tmp_path) as ui:
        configured(ui)
        data = {
            "kind": "custom",
            "alias": "自建",
            "protocol": "openai_chat",
            "base_url": "http://localhost:8111/v1",
            "models": [{"id": "example"}],
        }
        page = ui.post(BASE + "/connections", data, 200)
        assert page["lan_paused"] and not models(ui, True)
        model = models(ui)[0]["id"]
        selection = {"harness_id": "dsh", "model": model, "effort": None}
        response = ui.http.patch(
            "settings", json={"title_config": selection, "branch_summary": selection}
        )
        assert response.is_success, response.text
        hidden = {
            "harness_preferences": {
                "dsh": {"model": None, "effort": None, "hidden_models": [model]}
            }
        }
        paused = ui.http.get(BASE, headers=REMOTE).raise_for_status().json()
        assert [item["id"] for item in paused["paused_models"]] == [model]
        assert ui.http.post(BASE + "/check", headers=REMOTE).status_code == 403
        verify = {"model": model, "confirmed": True, "read": False, "search": False}
        assert (
            ui.http.post(
                BASE + "/models/verify", json=verify, headers=REMOTE
            ).status_code
            == 403
        )
        res = ui.http.patch("settings", json=hidden, headers=REMOTE)
        assert res.status_code == 422 and "MODEL_VISIBILITY_CONFLICT" in res.text
        assert ui.http.patch(
            "settings",
            headers=REMOTE,
            json={**hidden, "title_config": None, "branch_summary": None},
        ).is_success
        assert not machine.prompts


def test_import_previews_expire_and_invalid_body_is_private(
    tmp_path, machine, monkeypatch
):
    config(machine.home)
    with Browser(tmp_path) as ui:
        configured(ui)
        item = ui.post(BASE + "/imports/preview", {}, 200)["items"][0]
        monkeypatch.setattr(
            routes, "time", SimpleNamespace(time=lambda: item["expires_at"] + 1)
        )
        ui.post(
            BASE + "/imports/confirm",
            {"alias": "A", "candidate_id": item["candidate_id"]},
            409,
        )
        res = ui.post(
            BASE + "/connections",
            {"alias": " X ", "kind": "api_key", "key": KEY, "arbitrary": KEY},
            422,
        )
        assert KEY not in str(res) and not machine.inspections
