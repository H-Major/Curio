"""Search permission and version-scoped files are independent (AC-10a)."""

import pytest
from test_api import COMBO, Browser
from test_attachments_api import ClientHelper

from tool_activity import ToolActivity


def submit_file(ui, branch):
    draft = ui.post(f"branches/{branch}/drafts", {"kind": "question"}, 201)
    did = draft["draft_id"]
    uploaded, revision = ClientHelper.upload_file(ui, did, "notes.txt", b"local-marker")
    aid = uploaded["attachment"]["attachment_id"]
    turn = ui.post(
        f"branches/{branch}/questions",
        dict(
            **COMBO,
            question="结合资料和公开文档核对结论",
            tip_version_id=ui.branch(branch)["current_tip_version_id"],
            draft_id=did,
            draft_revision=revision,
            attachment_ids=[aid],
            focus_attachment_ids=[aid],
        ),
    )
    return turn, aid


def set_search(ui, enabled):
    ui.patch_settings({"search_enabled": enabled}).raise_for_status()


def test_search_switch_preserves_inherited_files_and_invalidates_session(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        branch = ui.root()
        first, aid = submit_file(ui, branch)
        assert ui.wait("runs/" + first["run_id"])["status"] == "completed"
        sid, _, _, prompt = ui.agent.calls[-1]
        assert ui.agent.sessions[sid] and aid in prompt
        assert "公开关键词" in prompt and "local-marker" not in prompt

        ui.ask(branch, "继续核对")
        assert ui.agent.calls[-1][0] == sid
        set_search(ui, False)
        ui.ask(branch, "只读文件")
        disabled, _, _, prompt = ui.agent.calls[-1]
        assert disabled != sid and not ui.agent.sessions[disabled]
        assert aid in prompt and "公开关键词" not in prompt

        set_search(ui, True)
        ui.ask(branch, "再查网页")
        enabled, _, _, prompt = ui.agent.calls[-1]
        assert enabled != disabled and ui.agent.sessions[enabled] and aid in prompt
        assert [
            t["answer_versions"][0]["search_enabled"]
            for t in ui.branch(branch)["turns"]
        ] == [True, True, False, True]

        child = ui.fork(first, "用第一轮资料查证")
        assert child["status"] == "completed"
        child_sid, _, _, child_prompt = ui.agent.calls[-1]
        assert child_sid != enabled and ui.agent.sessions[child_sid]
        assert aid in child_prompt


@pytest.mark.parametrize("initial", [False, True])
def test_file_retry_cannot_gain_search_but_regeneration_uses_current_setting(
    tmp_path, initial
):
    with Browser(tmp_path) as ui:
        ui.confirm()
        set_search(ui, initial)
        branch = ui.root()
        ui.agent.failure = "SEARCH_UNAVAILABLE" if initial else "CODEX_UNREACHABLE"
        failed, aid = submit_file(ui, branch)
        row = ui.wait("runs/" + failed["run_id"])
        assert row["status"] == "failed" and row["error"]["code"] == ui.agent.failure
        assert not ui.app.state.jobs.broker._grants_by_token
        ui.agent.failure = None
        set_search(ui, not initial)
        retry = ui.post("runs/" + failed["run_id"] + "/retry")
        assert ui.wait("runs/" + retry["run_id"])["status"] == "completed"
        sid, _, _, prompt = ui.agent.calls[-1]
        assert not ui.agent.sessions[sid] and aid in prompt

        set_search(ui, True)
        regen = ui.regen({**failed, **retry})
        assert ui.wait("runs/" + regen["run_id"])["status"] == "completed"
        fresh, _, _, prompt = ui.agent.calls[-1]
        assert fresh != sid and ui.agent.sessions[fresh] and aid in prompt
        assert not ui.app.state.jobs.broker._grants_by_token


def test_model_hints_do_not_block_files_and_authorized_search(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        model = next(m for m in ui.agent.caps["models"] if m["id"] == COMBO["model"])
        model.update(search_available=False, read_search_available=False)
        turn, aid = submit_file(ui, ui.root())
        assert ui.wait("runs/" + turn["run_id"])["status"] == "completed"
        sid, _, _, prompt = ui.agent.calls[-1]
        assert ui.agent.sessions[sid] and aid in prompt


def test_lost_search_capability_does_not_silently_downgrade_queued_turn(
    tmp_path, monkeypatch
):
    with Browser(tmp_path) as ui:
        ui.confirm()
        jobs = ui.app.state.jobs
        prompt = jobs.prompt

        async def revoke_before_dispatch(run, *args, **kwargs):
            ui.agent.caps["search_available"] = False
            return await prompt(run, *args, **kwargs)

        monkeypatch.setattr(jobs, "prompt", revoke_before_dispatch)
        turn, _ = submit_file(ui, ui.root())
        row = ui.wait("runs/" + turn["run_id"])
        assert (
            row["status"] == "failed" and row["error"]["code"] == "SEARCH_UNAVAILABLE"
        )
        assert not ui.agent.calls and not ui.app.state.jobs.broker._grants_by_token


def test_tool_activity_follows_most_recent_unfinished_call():
    calls = ToolActivity()
    calls.start("a", "read", "attachment")
    calls.start("b", "web", "search")
    calls.start("a", "read", "attachment")
    assert calls.current == "search" and calls.name_for("a") == "read"
    calls.finish("b")
    assert calls.current == "attachment" and calls.name_for("b") is None
    calls.finish("a")
    assert calls.current is None
