"""HP-02/03/05: real account API, transaction boundaries and contract version."""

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
    monkeypatch.setenv("CURIO_VAULT_KEY_FILE", str(tmp_path / "keys"))
    app = application(tmp_path)
    async with app.router.lifespan_context(app), devices(app, 1) as (browser,):
        await initialize(browser)
        yield await Actor(app, browser).open()


async def patch(actor, body, rev, status=200):
    return await actor.request(
        "PATCH", "/settings", body, headers=V2 | {"if-match": f'"{rev}"'}, status=status
    )


async def test_versioned_preferences_and_old_tab(actor, monkeypatch):
    from speech import models

    assert not (await actor.get("/projects"))["voice"]["enabled"]
    monkeypatch.setattr(models, "FILES", ())
    response = await actor.send("GET", "/capabilities", headers=V2)
    assert response.headers["x-harness-contract"] == "2"
    assert "X-Harness-Contract" in response.headers["vary"]
    caps = response.json()
    assert set(caps) == {"harnesses", "queue_prefer_steer"}
    assert caps["queue_prefer_steer"] is True
    assert {x["harness_id"] for x in caps["harnesses"]} == {"fake", *BUILTINS.ids}
    current = await actor.get("/settings", headers=V2)
    assert current["preferences_version"] == 2 and not current["first_use_confirmed"]
    assert current["voice_input"] is None
    assert (await actor.get("/projects"))["voice"]["enabled"]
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
    saved = await patch(actor, {"confirm_selection": CHOICE, "voice_input": False}, rev)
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
    assert saved["voice_input"] is False
    assert not (await actor.get("/projects"))["voice"]["enabled"]
    saved = await patch(actor, {"title_config": summary}, rev + 2)
    assert saved["title_config"] == saved["branch_summary"] == summary
    assert saved["harness_preferences"]["fake"]["hidden_models"] == ["fixed"]
    conflict = await patch(
        actor,
        {
            "search_enabled": False,
            "harness_preferences": {"fake": {"hidden_models": [COMBO["model"]]}},
        },
        rev + 3,
        422,
    )
    assert conflict["code"] == "MODEL_VISIBILITY_CONFLICT"
    assert await actor.get("/settings", headers=V2) == saved
    for method, path in (
        ("GET", "/settings"),
        ("GET", "/capabilities"),
        ("PATCH", "/settings"),
    ):
        headers = dict(actor.headers)
        headers.pop("x-harness-contract", None)
        response = await actor.client.request(
            method, "/api/v1" + path, headers=headers, json={}
        )
        assert (
            response.status_code == 409
            and response.json()["code"] == "CLIENT_REFRESH_REQUIRED"
        )
    assert await actor.get("/settings") == saved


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
    await actor.request("PATCH", f"/branches/{bid}/preferences", selection, headers=V2)
    await actor.request(
        "PATCH", f"/branches/{bid}/preferences", selection, headers=V2, status=409
    )
    assert (
        await actor.request(
            "POST", url, {**question, "model": None}, headers=key, status=409
        )
    )["code"] == "MODEL_CONFIRMATION_REQUIRED"
    before = await actor.get("/settings", headers=V2)
    assert before["last_root_harness_id"] is None
    assert before["last_root_combo"] is None
    assert not before["first_use_confirmed"]
    accepted = await actor.request("POST", url, question, headers=key, status=202)
    repeated = await actor.request("POST", url, question, headers=key, status=202)
    assert accepted["run_id"] == repeated["run_id"]
    await actor.wait_jobs()
    after = await actor.get("/settings", headers=V2)
    assert (
        after["last_root_harness_id"] == "fake"
        and after["first_use_confirmed"]
        and after["settings_revision"] == before["settings_revision"] + 1
    )
    assert len(actor.jobs.providers["fake"].calls) == 1
    assert after["last_root_combo"] == COMBO
    assert after["harness_preferences"]["fake"]["default"] == COMBO

    fixed = {"model": "fixed", "effort": None}
    await actor.request(
        "POST",
        url,
        question | fixed | {"tip_version_id": accepted["answer_version_id"]},
        headers=V2 | {"idempotency-key": uid()},
        status=202,
    )
    await actor.wait_jobs()
    followup = await actor.get("/settings", headers=V2)
    assert followup["harness_preferences"]["fake"]["default"] == fixed
    assert followup["last_root_combo"] == COMBO
    assert followup["settings_revision"] == after["settings_revision"] + 1
    # A delayed replay of the first question must not undo the newer choice.
    await actor.request("POST", url, question, headers=key, status=202)
    assert await actor.get("/settings", headers=V2) == followup

    project = (await actor.get("/projects"))["projects"][0]
    assert project["question_choices"] == {
        "last_harness_id": "fake",
        "by_harness": {"fake": fixed},
    }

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

    # Recover the legacy root record without shadowing the follow-up.
    await actor.jobs.db.call(
        lambda d: d.execute(
            "UPDATE settings SET value_json=json_remove(value_json,'$.last_root_combo') "
            "WHERE key='global'"
        )
    )
    assert await actor.get("/settings", headers=V2) == followup
    second = await open_root()
    assert (second["next_model"], second["next_effort"]) == ("fixed", None)
    await actor.request(
        "POST",
        f"/branches/{second['id']}/questions",
        question | fixed,
        headers=V2 | {"idempotency-key": uid()},
        status=202,
    )
    await actor.wait_jobs()
    latest = await actor.get("/settings", headers=V2)
    assert latest["settings_revision"] == followup["settings_revision"] + 1
    assert latest["last_root_combo"] == fixed
    await actor.patch_settings({"harness_preferences": {"fake": {"default": COMBO}}})
    third = await open_root()
    assert (third["next_model"], third["next_effort"]) == ("fixed", None)
    cleared = await actor.patch_settings(
        {"harness_preferences": {"fake": {"default": None}}}
    )
    assert cleared["last_root_combo"] is None
    assert (await actor.get(f"/branches/{third['id']}"))["next_model"] == "fixed"


async def test_composer_selection_without_question(actor):
    project = (await actor.get("/projects"))["projects"][0]
    before = await actor.get("/settings", headers=V2)
    saved = await patch(
        actor,
        {"composer_choice": dict(CHOICE, project_id=project["id"])},
        before["settings_revision"],
    )
    assert saved["first_use_confirmed"] == before["first_use_confirmed"]
    assert saved["last_root_harness_id"] == "fake"
    assert (await actor.get("/projects"))["projects"][0]["question_choices"] == {
        "last_harness_id": "fake",
        "by_harness": {"fake": COMBO},
    }
