"""HP-01, HP-02, HP-05 through HP-08 and HP-12 with a controlled upstream."""

import asyncio
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from leased_client import COMBO, accounts
from personal_driver import enable_driver

from context import BranchHistory
from db import Fault, uid
from harness_plugins.preferences import merge, migrate_settings
from harness_plugins.registry import BUILTINS, Registry
from personal_credentials import Model, Profile
from route_access import Audience, plugin_permissions
from workspaces.provider import selection

V2 = {"x-harness-contract": "2"}


def test_hp01_registration_and_actions(harness_spec):
    spec = harness_spec
    directory = Registry([spec])
    assert directory.require(spec.id) is spec
    actions = plugin_permissions(directory)
    path = "/api/v1/connection/" + spec.id
    for action in [
        "install",
        "install/cancel",
        "versions/check",
        "versions/update",
        "versions/rollback",
    ]:
        policy = actions["POST", path + "/" + action]
        assert not policy.recent and policy.audience == Audience.ADMIN
    assert (("POST", path + "/models/verify") in actions) == spec.features.verify_tools
    assert ("PATCH", path + "/program") in actions
    assert spec.driver() and callable(spec.driver().generate)
    for invalid in [
        [spec, spec],
        [replace(spec, id="fake")],
        [replace(spec, id="endpoints")],
        [replace(spec, features=replace(spec.features, methods=("unknown",)))],
        [replace(spec, id="../id")],
        [replace(spec, contract_version=3)],
        [
            replace(
                spec, release=replace(spec.release, format=spec.release.format % 3 + 1)
            )
        ],
        [replace(spec, program=replace(spec.program, binary_name="../bin"))],
        [replace(spec, program=replace(spec.program, components=()))],
    ]:
        with pytest.raises(ValueError):
            Registry(invalid)


def test_hp02_reject_partial_preferences(harness_spec):
    h = harness_spec.id
    values = migrate_settings({})
    assert values["harness_preferences"] == {}

    jobs = SimpleNamespace(providers={h: object()})

    with pytest.raises(Fault):
        merge(
            jobs,
            values,
            {"response_verbosity": "concise", "harness_preferences": {"unknown": {}}},
        )
    assert values == migrate_settings({})


async def exercise(path, patch, h):
    keys = path / "private"
    keys.mkdir(mode=0o700)
    patch.setenv("CURIO_VAULT_KEY_FILE", str(keys / "keys.json"))
    async with accounts(path, members=0) as (actor,):
        gateway = actor.app.state.gateway
        driver = enable_driver(actor.app)
        patch.setattr(gateway.driver, "supports", driver.supports)
        patch.setattr(gateway.programs, "get", driver.programs.get)
        vault = gateway.tasks.vault(actor.jobs)
        state = vault.list(h)
        if not state.enabled:
            vault.set_enabled(h, True, expected_revision=state.revision)
        models = [
            Model(
                id=f"demo-{i}",
                source="go",
                billing="paid",
                program_fingerprint=driver.programs[h].fingerprint,
            )
            for i in range(10)
        ]
        item = vault.create(
            h,
            Profile(
                alias="demo",
                kind="free",
                provider="demo",
                purpose="anonymous",
                models=models,
            ),
            None,
            expected_revision=vault.list(h).revision,
        )
        ids = [selection(h, actor.id, item, m) for m in models]
        response = await actor.get("/capabilities", headers=V2)
        caps = next(row for row in response["harnesses"] if row["harness_id"] == h)
        assert caps["available"] and caps["default_model"] is None
        assert {m["id"] for m in caps["models"]} == set(ids)
        base = await actor.get("/settings", headers=V2)
        default = {"model": ids[0], "effort": None}
        summary = {"harness_id": h, "model": ids[1], "effort": None}
        updated = await actor.request(
            "PATCH",
            "/settings",
            {
                "harness_preferences": {
                    h: {"default": default, "hidden_models": [ids[1]]}
                },
                "branch_summary": summary,
            },
            headers=V2 | {"if-match": f'"{base["settings_revision"]}"'},
        )
        assert updated["branch_summary"] == summary and updated["first_use_confirmed"]
        assert (
            updated["harness_preferences"]["fake"]
            == base["harness_preferences"]["fake"]
        )
        started = asyncio.Event()
        resume = asyncio.Event()
        turns = []

        async def generate(ctx, secret, turn):
            ctx.authorize()
            turns.append(turn)
            turn.delta("first")
            started.set()
            await resume.wait()
            turn.delta("second")

        patch.setattr(gateway.driver, "generate", generate)
        rev = (await actor.get("/projects"))["catalog_revision"]
        created = await actor.request(
            "POST",
            "/trees",
            {
                "project_id": actor.project,
                "title": "新建会话",
                "reuse_blank": True,
                "harness_id": h,
            },
            status=201,
            headers=V2 | {"x-catalog-revision": str(rev), "idempotency-key": uid()},
        )
        b = created["root_branch"]["id"]
        req = f"/branches/{b}/questions"
        body = {"harness_id": h, "question": "test", "tip_version_id": None, **default}
        headers = V2 | {"idempotency-key": uid()}
        assert (
            await actor.request(
                "POST", req, dict(body, model=ids[1]), headers=headers, status=503
            )
        )["code"] == "MODEL_UNAVAILABLE"
        accepted = await actor.request("POST", req, body, status=202, headers=headers)
        await asyncio.wait_for(started.wait(), 5)
        rid = accepted["run_id"]
        assert actor.jobs.runs[rid]["harness_id"] == h
        assert "first" in str(actor.jobs.snapshot(actor.jobs.runs[rid]))
        assert (await actor.request("POST", req, body, status=202, headers=headers))[
            "run_id"
        ] == rid
        resume.set()
        await actor.wait_jobs()
        assert len(turns) == 1
        with pytest.raises(Fault):
            turns[0].delta("late")
        assert "firstsecond" in str(await actor.get(f"/branches/{b}"))

        # Force the history across the same budget threshold without flooding
        # a browser with a long transcript. The real compressor calls the hidden
        # model, the child answer is bound to a different provider.
        async def child(status=202):
            revision = await actor.jobs.db.read(
                lambda d: d.get("trees", created["tree"]["id"])["revision"]
            )
            return await actor.request(
                "POST",
                f"/branches/{b}/children",
                {
                    "title": "branch",
                    "question": "why?",
                    "harness_id": "fake",
                    **COMBO,
                    "revision": revision,
                    "anchor": {
                        "kind": "answer",
                        "message_version_id": accepted["answer_version_id"],
                    },
                },
                headers=V2 | {"idempotency-key": uid()},
                status=status,
            )

        await child()
        await actor.wait_jobs()
        assert len(turns) == 1
        saved = await actor.get("/settings", headers=V2)
        project = (await actor.get("/projects"))["projects"][0]
        assert project["question_choices"] == {
            "last_harness_id": "fake",
            "by_harness": {h: default, "fake": COMBO},
        }
        assert saved["last_root_harness_id"] == h
        assert saved["harness_preferences"][h] == updated["harness_preferences"][h]
        assert saved["harness_preferences"]["fake"]["default"] == COMBO
        patch.setattr(
            "commands.BranchHistory",
            lambda history, room: BranchHistory(["history " * 250, *history], 1024),
        )
        await child()
        await actor.wait_jobs()
        assert [turn.model.id for turn in turns] == ["demo-0", "demo-1"]
        page = await actor.get("/connection/" + h)
        await actor.request(
            "PATCH",
            f"/connection/{h}/activation",
            {"enabled": False},
            headers={"if-match": f'"{page["revision"]}"'},
        )
        assert not gateway.tasks.enabled(actor.jobs, h)
        assert (await child(status=503))["code"] == "SUMMARY_UNAVAILABLE"
        assert len(turns) == 2
        assert (await actor.get("/settings", headers=V2))["branch_summary"] == summary
        assert (await actor.get(f"/branches/{b}"))["harness_id"] == h


async def test_hp05_hp06_hp07_hp08(harness_spec, tmp_path, monkeypatch):
    if harness_spec.id in BUILTINS.ids:
        await exercise(tmp_path, monkeypatch, harness_spec.id)
    else:
        dispatch("extend", tmp_path)


def dispatch(mode, tmp_path):
    # Load the entire application afresh so even DTOs, SQL guards, login routes
    # and permission tables bind to the injected directory before app assembly.
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(sys.path)
    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("run_directory.py")),
            mode,
            str(tmp_path),
        ],
        check=True,
        timeout=60,
        env=env,
    )


@pytest.mark.parametrize(
    "mode",
    [
        "empty",
        "only",
        "reverse",
        "remove",
        "device",
        *("single-" + h for h in BUILTINS.ids),
    ],
)
def test_hp12_directories(mode, tmp_path):
    dispatch(mode, tmp_path)


def test_manual_callback_uses_the_registered_plugin_and_its_own_redirect(monkeypatch):
    import base64
    import hashlib
    from urllib.parse import urlencode

    from harness_plugins.contracts import Component, Program
    from identity.security import token
    from isolation.authorization_code import AuthorizationCode
    from personal_connections import profiles

    base = BUILTINS.require("antigravity")
    sample = replace(
        base,
        id="sample",
        program=Program("sample", (Component("sample"),)),
        login_host="auth.example.invalid",
        login_path="/start",
        login_redirect="https://sample.example.invalid/finish",
    )
    for invalid in (
        "http://example.invalid/finish",
        "https://example.invalid/path#other",
        None,
    ):
        with pytest.raises(ValueError):
            Registry([replace(sample, login_redirect=invalid)])
    monkeypatch.setattr(profiles, "BUILTINS", Registry([sample]))

    class SampleGrant(AuthorizationCode):
        def check_request(self, auth):
            assert auth["client_id"] == "sample-client"

    verifier, state, code = token(), token(), token()
    fields = {
        "client_id": "sample-client",
        "response_type": "code",
        "state": state,
        "code_challenge": base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        )
        .decode()
        .rstrip("="),
        "code_challenge_method": "S256",
        "redirect_uri": sample.login_redirect,
    }
    grant = SampleGrant(
        sample, "https://auth.example.invalid/start?" + urlencode(fields)
    )
    response = "?" + urlencode({"code": code, "state": state})
    with pytest.raises(Fault):
        grant.complete(base.login_redirect + response)
    assert grant.complete(sample.login_redirect + response) == code
    grant.consume(
        {
            "code_verifier": verifier,
            "code": code,
            "client_id": "sample-client",
            "redirect_uri": sample.login_redirect,
        }
    )
    assert grant.consumed
