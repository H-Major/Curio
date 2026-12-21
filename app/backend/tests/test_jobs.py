import asyncio
from types import SimpleNamespace

import pytest

from codex import Client, quota
from commands import recover
from db import Fault
from maintenance import preferences
from records import create
import test_task_authority

account_pair = test_task_authority.pair


@pytest.fixture
def actor(account_pair):
    return account_pair[0]


async def test_jobs(actor):
    db, jobs, fake = actor.db, actor.jobs, actor.provider
    fake.delay = 0.04

    def root(d, title):
        tid = create(d, d.value("select id from projects"), title, "fake")
        return d.value("select id from branches where tree_id=?", tid)

    a, b = [await db.call(root, t) for t in "AB"]
    data = {
        "harness_id": "fake",
        "question": "Q",
        "tip_version_id": None,
        "model": "gpt-6-luna",
        "effort": "low",
    }

    async def submit(i, key):
        with actor.request():
            return await actor.submit("questions", i, data, key)

    r = await submit(a, "1")
    assert r == await submit(a, "1")
    with pytest.raises(Fault, match="BRANCH_BUSY"):
        await submit(a, "2")
    with pytest.raises(Fault, match="KEY_CONFLICT"):
        await submit(b, "1")
    second = await submit(b, "2")
    with actor.request():
        assert (await jobs.cancel(second["run_id"], 0))["status"] == "cancelled"
    await jobs.jobs[r["run_id"]]
    assert len(fake.calls) == 1
    with actor.request():
        late = await jobs.cancel(r["run_id"], 0)
    assert late["visible_status"] == "cancelled" and late["status"] == "completed"
    with actor.request():
        again = await actor.submit("retry", r["run_id"], {}, "3")
    assert again["answer_version_id"] != r["answer_version_id"]
    await jobs.stop()
    await db.call(recover)
    assert (await db.call(lambda d: d.get("runs", again["run_id"])))[
        "status"
    ] == "interrupted"


async def test_capability_boundary():
    assert quota(
        {
            "pools": [
                {
                    "poolId": "codex",
                    "state": "available",
                    "meters": [
                        {"window": "P7D", "usedPercent": 17},
                        {"window": "PT5H", "usedPercent": 1},
                    ],
                }
            ]
        }
    ) == ("codex", 99, 83)
    client = Client(True, None)
    for kind in ["edit", "execute", "read", "delete", "move", "mcp"]:
        result = await client.request_permission(
            [SimpleNamespace(kind="allow_once")], "x", SimpleNamespace(kind=kind)
        )
        assert result.outcome.outcome == "cancelled"


def test_isolated_configuration(tmp_path, monkeypatch):
    import json

    from codex import FEATURES, environment

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HTTPS_PROXY", "local-proxy")
    global_home = tmp_path / ".codex"
    global_home.mkdir()
    (global_home / "config.toml").write_text("unrelated")
    (global_home / "auth.json").write_text("{}")
    app_auth = tmp_path / "app-auth"
    app_auth.write_text("app")
    for enabled in (True, False):
        home = tmp_path / str(enabled)
        env = environment(home, enabled, "codex", app_auth)
        assert (home / "auth.json").read_text() == "app"
        assert env["HTTPS_PROXY"] == "local-proxy" and len(FEATURES) == 10
        cfg = json.loads(env["CODEX_CONFIG"])
        assert cfg["features"] == dict.fromkeys(FEATURES, False)
        assert cfg["web_search"] == ("live" if enabled else "disabled")
        assert "unrelated" not in (home / "config.toml").read_text()
        assert not (home / "auth.json").stat().st_mode & 0o222
        assert (global_home / "config.toml").read_text() == "unrelated"


async def test_queue_freeze_and_running_cancel(actor):
    db, jobs, provider = actor.db, actor.jobs, actor.provider
    provider.delay = 0.04

    def root(d, title):
        tid = create(d, d.value("select id from projects"), title, "fake")
        return d.value("select id from branches where tree_id=?", tid)

    a, b = [await db.call(root, t) for t in "AB"]

    async def submit(i):
        with actor.request():
            return (
                await actor.submit(
                    "questions",
                    i,
                    {
                        "harness_id": "fake",
                        "question": "Q",
                        "tip_version_id": None,
                        "model": "gpt-6-luna",
                        "effort": "low",
                    },
                    i,
                )
            )["run_id"]

    one, two = await submit(a), await submit(b)
    # Wait for the actual first chunk, including on a busy release-test runner.
    async with asyncio.timeout(3):
        while not jobs.runs[one]["partial_text"]:
            await asyncio.sleep(0.005)
    assert jobs.runs[two]["status"] == "queued" and jobs.runs[one]["partial_text"]
    await db.call(
        preferences,
        {
            "harness_preferences": {
                "fake": {
                    "default": {"model": "fixed", "effort": None},
                    "hidden_models": [],
                }
            },
            "search_enabled": False,
        },
    )
    with actor.request():
        await jobs.cancel(one, 1)
    await jobs.jobs[two]
    assert (
        provider.calls[-1][1:3] == ("gpt-6-luna", "low")
        and provider.sessions[provider.calls[-1][0]]
    )
    assert (await db.call(lambda d: d.get("runs", one)))["status"] == "cancelled"
    await jobs.stop()


async def test_quota_refresh_coalesces_and_preserves_valid_meters(verified_programs):
    from unittest.mock import AsyncMock

    from codex import CodexAcpProvider

    provider = CodexAcpProvider()
    provider.selection = verified_programs
    events = []
    provider.on_quota = lambda pool, h, w: events.append((pool, h, w))
    meters = [
        {"window": "PT5H", "usedPercent": 100},
        {"window": "P7D", "usedPercent": 53},
    ]
    data = {"pools": [{"poolId": "codex", "state": "available", "meters": meters}]}
    request = AsyncMock(return_value=data)
    provider.clients[True] = SimpleNamespace(
        proc=SimpleNamespace(returncode=None),
        conn=SimpleNamespace(_conn=SimpleNamespace(send_request=request)),
        close=AsyncMock(),
    )
    await asyncio.gather(*(provider.refresh() for _ in range(8)))
    assert request.await_count == 1
    assert events[-1] == ("codex", 0, 47)
    provider.next_refresh = 0
    request.side_effect = TimeoutError
    await provider.refresh()
    assert events[-1] == ("codex", 0, 47)
    meters.pop()
    meters[0]["usedPercent"] = 20
    provider.publish_quota(data)
    assert events[-1] == ("codex", 80, 47)
    provider.meters["P7D"] = (47, 0)
    provider.broadcast_quota()
    assert events[-1] == ("codex", 80, None)
    await provider.close()
    assert events[-1] == ("codex", None, None)


async def test_quota_windows_follow_status_not_plan_or_reading():
    from codex import CodexAcpProvider
    from contracts import QuotaUsage
    from sessions import Sessions

    provider = CodexAcpProvider()
    sessions = Sessions(provider, lambda _: None)
    week = {"window": "P7D", "usedPercent": 10}
    hours = {"window": "PT5H", "usedPercent": 100}
    pool = {"poolId": "codex", "state": "available", "meters": [week]}
    data = {"pools": [pool]}
    provider.publish_quota(data, complete=True)
    quota = QuotaUsage.model_validate(sessions.quota)
    assert quota.supported_usage_fields and not quota.supported_usage_fields.five_hour
    assert quota.week_percent == 90
    assert not provider.caps["supported_usage_fields"]["five_hour"]
    pool["state"] = "unavailable"
    provider.publish_quota(data, complete=True)
    assert not provider.caps["supported_usage_fields"]["five_hour"]
    pool.update(state="exhausted", meters=[hours])
    provider.publish_quota(data)
    assert sessions.quota["five_hour_percent"] == 0
    assert sessions.quota["week_percent"] == 90
    assert sessions.quota["supported_usage_fields"]["five_hour"]
    pool.update(state="available", meters=[week, {"window": "PT5H"}])
    provider.publish_quota(data, complete=True)
    provider.meters["PT5H"] = (0, 0)
    provider.broadcast_quota()
    assert sessions.quota["five_hour_percent"] is None
    assert sessions.quota["supported_usage_fields"]["five_hour"]
    pool["meters"] = [week]
    provider.publish_quota(data, complete=True)
    assert not sessions.quota["supported_usage_fields"]["five_hour"]
    await provider.close()
    assert provider.quota_windows is None
