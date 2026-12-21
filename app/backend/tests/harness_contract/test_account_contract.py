"""HP-02/03/05: real account API, transaction boundaries and legacy projection."""

import pytest
from account_client import application
from leased_client import COMBO, Actor
from test_identity_races import devices, initialize

from db import uid
from harness_plugins.registry import BUILTINS

V2 = {"x-harness-contract": "2"}
CHOICE = {"harness_id": "fake", **COMBO}


@pytest.fixture
async def actor(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIOTREE_VAULT_KEY_FILE", str(tmp_path / "keys"))
    codes = []
    app = application(tmp_path, display_setup=codes.append)
    async with app.router.lifespan_context(app), devices(app, 1) as (browser,):
        await initialize(browser, codes[0])
        yield await Actor(app, browser).open()


async def patch(actor, body, rev, status=200):
    return await actor.request(
        "PATCH", "/settings", body, headers=V2 | {"if-match": f'"{rev}"'}, status=status
    )


async def test_versioned_preferences_and_old_tab(actor):
    response = await actor.send("GET", "/capabilities", headers=V2)
    assert response.headers["x-harness-contract"] == "2"
    assert "X-Harness-Contract" in response.headers["vary"]
    caps = response.json()
    assert set(caps) == {"harnesses"}
    assert {x["harness_id"] for x in caps["harnesses"]} == {"fake", *BUILTINS.ids}
    current = await actor.get("/settings", headers=V2)
    assert current["preferences_version"] == 2 and not current["first_use_confirmed"]
    assert "model" not in current
    rev = current["settings_revision"]
    assert (await actor.request("PATCH", "/settings", {}, headers=V2, status=428))[
        "code"
    ] == "PRECONDITION_REQUIRED"
    await actor.get("/settings", headers={"x-harness-contract": "3"}, status=422)
    await patch(actor, {"model": "fixed"}, rev, 422)
    await patch(actor, {"first_use_confirmed": True}, rev, 422)
    await patch(actor, {"last_root_combo": COMBO}, rev, 422)
    await patch(actor, {"confirm_selection": dict(CHOICE, effort="unknown")}, rev, 422)
    assert (await actor.get("/settings", headers=V2)) == current
    saved = await patch(actor, {"confirm_selection": CHOICE}, rev)
    assert (
        saved["first_use_confirmed"]
        and saved["harness_preferences"]["fake"]["default"] is None
    )
    assert (await patch(actor, {"search_enabled": False}, rev, 409))[
        "code"
    ] == "REVISION_CONFLICT"
    summary = {"harness_id": "fake", "model": "fixed", "effort": None}
    saved = await patch(
        actor,
        {
            "branch_summary": summary,
            "harness_preferences": {
                "fake": {"default": COMBO, "hidden_models": ["fixed"]}
            },
        },
        rev + 1,
    )
    assert saved["branch_summary"] == summary
    conflict = await patch(
        actor, {"search_enabled": False, "title_config": summary}, rev + 2, 422
    )
    assert conflict["code"] == "MODEL_VISIBILITY_CONFLICT"
    assert await actor.get("/settings", headers=V2) == saved
    old = await actor.get("/settings")
    assert old["model"] == COMBO["model"] and old["hidden_models"] == ["fixed"]
    await actor.request("PATCH", "/settings", {"effort": "high"})
    await actor.request(
        "PATCH", "/settings", {"first_use_confirmed": False}, status=409
    )
    await actor.request(
        "PATCH",
        "/settings",
        {"branch_summary": None, "hidden_models": ["fixed"]},
        status=409,
    )
    last = await actor.get("/settings", headers=V2)
    assert last["harness_preferences"]["fake"]["default"]["effort"] == "high"
    assert last["branch_summary"] == summary and last["settings_revision"] == rev + 3


async def test_unselected_root_and_first_admission(actor):
    body = {
        "project_id": actor.project,
        "title": "新建会话",
        "reuse_blank": True,
        "harness_id": None,
    }
    revision = (await actor.get("/projects"))["catalog_revision"]
    headers = V2 | {"x-catalog-revision": str(revision), "idempotency-key": uid()}
    result = await actor.request("POST", "/trees", body, headers=headers, status=201)
    assert not result["reused"]
    root = result["root_branch"]
    assert root["harness_id"] is None
    bid = root["id"]
    assert (await actor.get(f"/branches/{bid}", headers=V2))["harness_id"] is None
    assert (await actor.get(f"/branches/{bid}/usage", headers=V2))["quota"][
        "pool_id"
    ] == "unbound:pending"
    assert (await actor.request("POST", "/trees", body, headers=headers, status=201))[
        "replayed"
    ]
    old = {k: v for k, v in headers.items() if k not in V2}
    assert (await actor.request("POST", "/trees", body, headers=old, status=409))[
        "code"
    ] == "KEY_CONFLICT"
    headers.update(
        {
            "idempotency-key": uid(),
            "x-catalog-revision": str(result["catalog_revision"]),
        }
    )
    reused = await actor.request(
        "POST", "/trees", dict(body, harness_id="fake"), headers=headers, status=201
    )
    assert reused["reused"] and reused["root_branch"]["harness_id"] is None
    draft = await actor.draft(bid)
    blocked = await actor.request(
        "PUT",
        f"/drafts/{draft}/uploads/{uid()}",
        {"name": "test.txt", "size_bytes": 7},
        headers=V2,
        status=422,
    )
    assert blocked["code"] == "HARNESS_REQUIRED"
    question = {"question": "test", "tip_version_id": None, **CHOICE}
    key = V2 | {"idempotency-key": uid()}
    url = f"/branches/{bid}/questions"
    assert (await actor.request("POST", url, question, headers=key, status=422))[
        "code"
    ] == "HARNESS_REQUIRED"
    selection = dict(
        CHOICE,
        preference_revision=(await actor.get(f"/branches/{bid}"))[
            "preference_revision"
        ],
    )
    assert (
        await actor.request(
            "PATCH", f"/branches/{bid}/preferences", selection, status=409
        )
    )["code"] == "CLIENT_REFRESH_REQUIRED"
    await actor.request("PATCH", f"/branches/{bid}/preferences", selection, headers=V2)
    await actor.request(
        "PATCH", f"/branches/{bid}/preferences", selection, headers=V2, status=409
    )
    assert (await actor.request("POST", url, question, headers=key, status=409))[
        "code"
    ] == "MODEL_CONFIRMATION_REQUIRED"
    before = await actor.get("/settings", headers=V2)
    assert before["last_root_harness_id"] is None
    assert before["last_root_combo"] is None
    await patch(actor, {"confirm_selection": CHOICE}, before["settings_revision"])
    accepted = await actor.request("POST", url, question, headers=key, status=202)
    repeated = await actor.request("POST", url, question, headers=key, status=202)
    assert accepted["run_id"] == repeated["run_id"]
    await actor.wait_jobs()
    after = await actor.get("/settings", headers=V2)
    assert (
        after["last_root_harness_id"] == "fake"
        and after["settings_revision"] == before["settings_revision"] + 2
    )
    assert len(actor.jobs.providers["fake"].calls) == 1
    assert after["last_root_combo"] == COMBO
    assert after["harness_preferences"]["fake"]["default"] is None

    fixed = {"model": "fixed", "effort": None}
    await actor.request(
        "POST",
        url,
        question | fixed | {"tip_version_id": accepted["answer_version_id"]},
        headers=V2 | {"idempotency-key": uid()},
        status=202,
    )
    await actor.wait_jobs()
    assert await actor.get("/settings", headers=V2) == after

    async def open_root():
        current = await actor.get("/projects")
        result = await actor.request(
            "POST",
            "/trees",
            dict(body, harness_id="fake"),
            headers=V2
            | {
                "idempotency-key": uid(),
                "x-catalog-revision": str(current["catalog_revision"]),
            },
            status=201,
        )
        assert not result["reused"]
        return await actor.get(f"/branches/{result['root_branch']['id']}", headers=V2)

    # Simulate an existing account that previously stored only the Harness.
    await actor.jobs.db.call(
        lambda d: d.execute(
            "UPDATE settings SET value_json=json_remove(value_json,'$.last_root_combo') "
            "WHERE key='global'"
        )
    )
    assert await actor.get("/settings", headers=V2) == after
    second = await open_root()
    assert (second["next_model"], second["next_effort"]) == (COMBO["model"], "low")
    await actor.request(
        "POST",
        f"/branches/{second['id']}/questions",
        question | fixed,
        headers=V2 | {"idempotency-key": uid()},
        status=202,
    )
    await actor.wait_jobs()
    latest = await actor.get("/settings", headers=V2)
    assert latest["settings_revision"] == after["settings_revision"] + 1
    assert latest["last_root_combo"] == fixed
    third = await open_root()
    assert (third["next_model"], third["next_effort"]) == ("fixed", None)
