"""Standalone CLI configuration and attachment permissions."""

from unittest.mock import AsyncMock

import pytest

from db import Fault
from local_programs import Programs
from opencode.runtime import ISOLATION, Runtime


async def test_runtime_rejects_changed_configuration_before_launch(
    tmp_path, monkeypatch
):
    import os

    from opencode import runtime

    service = Programs(tmp_path)
    program = tmp_path / "binary"
    program.touch()
    target = service.register("test")
    await target.select(program)
    base = Runtime(program, tmp_path / "profiles" / "account", target=target)
    base.write_config({"tool": "none"})
    manager = base.fork()
    db = manager.validate_paths() / "opencode.db"
    launch = AsyncMock()
    monkeypatch.setattr(runtime, "launch", launch)
    base.config_path.write_text('{"tool": "bash"}')
    with pytest.raises(Fault) as failed:
        await manager.start("serve")
    assert failed.value.code == ISOLATION
    base.write_config({"tool": "none"})
    private = tmp_path / "private"
    private.write_text("unchanged")
    os.link(private, db)
    with pytest.raises(Fault) as failed:
        await base.start("serve")
    assert failed.value.code == ISOLATION
    assert private.read_text() == "unchanged"
    launch.assert_not_called()


def test_configuration_parent_must_be_private(tmp_path):
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    profiles = tmp_path / "profiles"
    try:
        profiles.symlink_to(foreign, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(Fault) as failure:
        Runtime(tmp_path / "program", profiles / "account").write_config({})
    assert failure.value.code == ISOLATION
    assert not list(foreign.iterdir())


def test_native_images_without_reader_drop_existing_reader_session(tmp_path):
    from test_attachments_api import COMBO, ClientHelper, make_png_bytes

    from codex import CodexAcpProvider
    from db import uid
    from providers import capabilities

    codex = CodexAcpProvider()
    codex.caps = capabilities({"vision": []}, "vision", None)
    codex.update_reader(False)
    assert not codex.caps["files"]["enabled"]
    codex.reader_vision = True
    codex.update_reader(False)
    files = codex.caps["files"]
    assert files["enabled"] and not files["reader_ready"] and not files["ocr_ready"]
    assert "txt" not in files["extensions"] and "png" in files["extensions"]

    with ClientHelper(tmp_path) as ui:
        _, branch = ui.create_root()
        drafts = f"branches/{branch}/drafts"
        draft = ui.http.post(drafts, json={"kind": "question"}).json()["draft_id"]
        item, revision = ui.upload_file(draft, "image.png", make_png_bytes())
        aid = item["attachment"]["attachment_id"]
        questions = f"branches/{branch}/questions"

        def submit(**values):
            result = (
                ui.http.post(
                    questions,
                    json=dict(**COMBO, question="看图", **values),
                    headers={"Idempotency-Key": uid()},
                )
                .raise_for_status()
                .json()
            )
            assert ui.wait_run(result["run_id"])["status"] == "completed"
            return result["answer_version_id"]

        # Start with an actual reader-backed session. A native-only image
        # already needs no token, even when the parser is available.
        ui.agent.model_files(COMBO["model"]).update(
            vision=False, native_image_extensions=[], readable_extensions=[]
        )
        answer = submit(
            tip_version_id=None,
            draft_id=draft,
            draft_revision=revision,
            attachment_ids=[aid],
            focus_attachment_ids=[aid],
        )
        pool = ui.app.state.jobs.pools["fake"]
        assert pool.session_tokens.get(branch)
        previous = pool.live[branch]
        # Dispatch through the real scheduler but use a synthetic image sink.
        ui.agent.caps["files"] = files
        ui.agent.model_files(COMBO["model"]).update(codex.model_files("vision"))
        submit(tip_version_id=answer)
        assert not pool.session_tokens.get(branch) and previous != pool.live[branch]
        assert ui.agent.image_calls[-1][0]["attachment_id"] == aid
        assert ui.agent.sessions[
            pool.live[branch]
        ]  # Native input still permits search.
    codex.update_reader(True)
    assert "txt" in codex.caps["files"]["extensions"]
