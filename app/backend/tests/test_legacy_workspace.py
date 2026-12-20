"""M0 inputs for MU-06. Only the single-user side of the boundary is tested here."""

import json

import pytest
from legacy_workspace import (
    BLOB,
    REVISIONS,
    SECRET_MARKER,
    committed_wal,
    legacy_id,
    make_legacy,
    upgrade,
)

import lifecycle
from codex_programs.paths import data_root
from maintenance import _inspect_bundle, copy_db, inspect_sqlite
from project_export import connection, export


def test_every_legacy_backup_can_be_verified_and_upgraded_to_0012(tmp_path):
    root = tmp_path / "source"
    make_legacy(root)
    for revision in REVISIONS:
        path = root / "backups" / legacy_id("backup-" + revision)
        if revision < "0004":
            db = path.with_suffix(".sqlite3")
            meta = inspect_sqlite(db, verify=True, allow_v4=False)
            assert meta["format"] == "sqlite_v1"
        else:
            meta = _inspect_bundle(path, verify=True)
            assert meta["format"] == "bundle_v2"
            assert (meta["attachment_count"], meta["missing_count"]) == (2, 1)
            assert (path / "objects" / legacy_id("available")).read_bytes() == BLOB
            db = path / "learning.sqlite3"
        assert meta["schema_version"] == revision and meta["compatible"]
        target = tmp_path / (revision + ".sqlite3")
        copy_db(db, target)
        upgrade(target, "0012")
        with connection(target) as d:
            lifecycle.validate(d)
            assert d.value("select version_num from alembic_version") == "0012"
            assert d.value("pragma integrity_check") == "ok"
            assert not d.rows("pragma foreign_key_check")
            assert d.get("branches", legacy_id("root"))["title"] == "历史会话"
            assert d.get("anchors", legacy_id("selection"))["exact_text"] == "🌳"
            assert (
                d.get("message_versions", legacy_id("assistant-v1"))["body"]
                == "第一段🌳回答"
            )
            assert d.value("select count(*) from draft_focus") == int(
                revision >= "0004"
            )
            assert not lifecycle.pending(d)
    for file in (root / "backups").rglob("*"):
        if file.is_file():
            assert SECRET_MARKER.encode() not in file.read_bytes()


@pytest.mark.parametrize("reuse", [False, True])
def test_0012_includes_private_data_and_interrupted_operations(tmp_path, reuse):
    root = tmp_path / "source"
    path = make_legacy(root, reuse=reuse, all_backups=False)
    with connection(path) as d:
        lifecycle.validate(d)
        assert lifecycle.pending(d) == 1
        assert d.get("projects", legacy_id("archive"))["state"] == "archived"
        assert d.get("runs", legacy_id("run"))["partial_text"] == "未写完的回答"
        assert d.get("sessions", legacy_id("session"))["state"] == "active"
        assert d.get("drafts", legacy_id("locked"))[
            "preparing_request_id"
        ] == legacy_id("children")
        assert d.get("drafts", legacy_id("draft"))["question"] == "未发送的草稿"
        pid = d.get("trees", legacy_id("tree"))["project_id"]
        settings = {
            row["key"]: json.loads(row["value_json"])
            for row in d.rows("select * from settings")
        }
        assert settings["global"]["lan_access_enabled"]
        assert settings["codex_auth"]["mode"] == ("reuse" if reuse else "app")
    result = tmp_path / "project.json"
    export(path, pid, result)
    (tree,) = json.loads(result.read_text(encoding="utf-8"))["trees"]
    assert tree["id"] == legacy_id("tree")
    assert {node["id"] for node in tree["branches"]} == {
        legacy_id(n) for n in ("root", "whole", "child")
    }
    assert (root / "codex-login" / "auth.json").exists() is not reuse
    scope = data_root(root).name
    for harness, field in [("antigravity", "method"), ("dsh", "origin")]:
        path = root / (harness + "-home") / scope / "connections.json"
        host, personal = json.loads(path.read_bytes())["connections"]
        assert host[field] == "host" and personal[field] != "host"
    oc = json.loads((root / "opencode-home" / "connections.json").read_bytes())
    assert not oc["connections"][0]["lan_enabled"]
    with pytest.raises(FileExistsError):
        make_legacy(root)


def test_committed_data_in_wal_requires_consistent_snapshot(tmp_path):
    path = make_legacy(tmp_path / "source", pending_delete=False, all_backups=False)
    main = path.read_bytes()
    snapshot = tmp_path / "snapshot.sqlite3"
    with committed_wal(path):
        assert path.read_bytes() == main
        copy_db(path, snapshot)
    with connection(snapshot) as d:
        assert d.get("drafts", legacy_id("draft"))["question"] == "仅在预写日志"
        assert not lifecycle.pending(d)
