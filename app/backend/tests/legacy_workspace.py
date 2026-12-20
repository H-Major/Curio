"""Rebuild the single-user 0012 layout inside a new test directory.

Explicit revisions and backup wire formats are intentional. Advancing Alembic
head or changing Backups.create must not silently change the upgrade input.
"""

import json
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from alembic import command
from alembic.config import Config

from antigravity_cli import profiles as agy
from codex_programs.paths import data_root
from db import ROOT, Query
from dsh_cli import profiles as dsh
from maintenance import copy_db
from private_files import write_private
from project_export import connection

STAMP = "2026-12-10T00:00:00+00:00"
REVISIONS = tuple(f"{n:04d}" for n in range(1, 13))
BLOB = "资料 · 有效文件 📄".encode()
SECRET_MARKER = "synthetic-credential-for-migration-"


def legacy_id(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, "https://fixture.invalid/" + name))


def profile_id(name: str) -> str:
    return legacy_id(name).replace("-", "")


@contextmanager
def committed_wal(path: Path):
    """Keep a committed edit outside the main file during a snapshot test."""
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("pragma journal_mode").fetchone() == ("wal",)
        db.execute("pragma wal_autocheckpoint=0")
        db.execute(
            "update drafts set question=? where id=?",
            ("仅在预写日志", legacy_id("draft")),
        )
        db.commit()
        assert path.with_name(path.name + "-wal").stat().st_size > 0
        yield


def upgrade(path: Path, revision: str):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["path"] = path
    command.upgrade(cfg, revision)


def _history(d: Query):
    ts = {"created_at": STAMP, "updated_at": STAMP}
    tree, root = legacy_id("tree"), legacy_id("root")
    d.insert("trees", id=tree, title="历史会话", **ts)
    d.insert("branches", id=root, tree_id=tree, title="旧标题", **ts)
    d.insert(
        "settings",
        key="global",
        value_json=json.dumps(
            {
                "model": "gpt-6-luna",
                "effort": "low",
                "first_use_confirmed": True,
                "search_enabled": False,
                "lan_access_enabled": True,
            }
        ),
    )
    previous = None
    for role, body in (("user", "历史问题"), ("assistant", "第一段🌳回答")):
        message, version = legacy_id(role), legacy_id(role + "-v1")
        d.insert(
            "messages",
            id=message,
            branch_id=root,
            role=role,
            predecessor_version_id=previous,
            created_at=STAMP,
        )
        d.insert(
            "message_versions",
            id=version,
            message_id=message,
            ordinal=1,
            body=body,
            normalized_text=body,
            created_at=STAMP,
        )
        previous = version
    d.update("branches", root, active_tip_id=previous)
    d.insert(
        "runs",
        id=legacy_id("completed"),
        branch_id=root,
        question_version_id=legacy_id("user-v1"),
        answer_version_id=previous,
        planned_id=previous,
        message_id=legacy_id("assistant"),
        status="completed",
        search_enabled=False,
        model="gpt-6-luna",
        effort="low",
        **ts,
    )
    d.insert(
        "branches",
        id=legacy_id("child"),
        tree_id=tree,
        parent_id=root,
        title="已有划词",
        depth=1,
        **ts,
    )
    d.insert(
        "anchors",
        id=legacy_id("selection"),
        child_branch_id=legacy_id("child"),
        message_version_id=previous,
        start_offset=3,
        end_offset=4,
        exact_text="🌳",
        prefix="第一段",
        suffix="回答",
        normalization_version=1,
        created_at=STAMP,
    )


def _files(d: Query, root: Path):
    objects = root / "attachments" / "objects"
    objects.mkdir(parents=True)
    draft, upload = legacy_id("draft"), legacy_id("upload")
    d.insert(
        "drafts",
        id=draft,
        branch_id=legacy_id("root"),
        kind="question",
        question="未发送的草稿",
        updated_at=STAMP,
    )
    d.insert(
        "draft_uploads",
        id=upload,
        draft_id=draft,
        name="同名.txt",
        size_bytes=len(BLOB),
        state="ready",
        created_at=STAMP,
        updated_at=STAMP,
    )
    for name, payload in (("available", BLOB), ("missing", b"already absent")):
        blob, file = legacy_id(name), legacy_id(name + "-file")
        present = name == "available"
        d.insert(
            "attachment_blobs",
            id=blob,
            sha256=sha256(payload).hexdigest(),
            size_bytes=len(payload),
            state=name,
            created_at=STAMP,
        )
        d.insert(
            "attachments",
            id=file,
            blob_id=blob,
            upload_id=upload if present else None,
            name="同名.txt",
            extension="txt",
            media_type="text/plain",
            preview_kind="text",
            created_at=STAMP,
        )
        if present:
            (objects / blob).write_bytes(payload)
            d.insert("draft_focus", draft_id=draft, attachment_id=file)
        else:
            d.insert(
                "question_attachments",
                question_version_id=legacy_id("user-v1"),
                attachment_id=file,
                position=0,
            )


def _catalog(d: Query):
    ts = {"created_at": STAMP, "updated_at": STAMP}
    d.insert(
        "projects",
        id=legacy_id("archive"),
        title="旧归档",
        title_key="旧归档",
        state="archived",
        position=1,
        archived_at=STAMP,
        **ts,
    )
    for name, title, pos in (("second", "次序", 1), ("archived", "归档会话", 0)):
        pid = (
            legacy_id("archive")
            if not pos
            else d.value("select id from projects where position=0")
        )
        d.insert(
            "trees", id=legacy_id(name), title=title, project_id=pid, position=pos, **ts
        )
        d.insert(
            "branches",
            id=legacy_id(name + "-root"),
            tree_id=legacy_id(name),
            title=title,
            harness_id="codex",
            **ts,
        )
    d.insert(
        "branches",
        id=legacy_id("whole"),
        tree_id=legacy_id("tree"),
        title="整段回答",
        parent_id=legacy_id("root"),
        depth=1,
        harness_id="codex",
        **ts,
    )
    d.insert(
        "anchors",
        id=legacy_id("answer"),
        child_branch_id=legacy_id("whole"),
        message_version_id=legacy_id("assistant-v1"),
        anchor_kind="answer",
        created_at=STAMP,
    )


def _interrupted(d: Query, *, reuse: bool, pending_delete: bool):
    root = legacy_id("root")
    ts = {"created_at": STAMP, "updated_at": STAMP}
    d.insert(
        "sessions",
        id=legacy_id("session"),
        branch_id=root,
        provider_session_id=legacy_id("native-session"),
        path_tip_id=legacy_id("assistant-v1"),
        state="active",
        generation=1,
        search_enabled=False,
        harness_id="codex",
        created_at=STAMP,
    )
    d.insert(
        "runs",
        id=legacy_id("run"),
        branch_id=root,
        question_version_id=legacy_id("user-v1"),
        planned_id=legacy_id("planned"),
        message_id=legacy_id("assistant"),
        previous_tip=legacy_id("assistant-v1"),
        target=legacy_id("assistant-v1"),
        status="running",
        harness_id="codex",
        model="gpt-6-luna",
        effort="low",
        search_enabled=False,
        seq=2,
        partial_text="未写完的回答",
        **ts,
    )
    for operation, state in (("regenerate", "ready"), ("children", "preparing")):
        d.insert(
            "requests",
            id=legacy_id(operation),
            key=legacy_id(operation + "-key"),
            payload_hash=sha256(operation.encode()).hexdigest(),
            parent_id=root,
            operation=operation,
            state=state,
            created_at=STAMP,
            result_id=legacy_id("run") if state == "ready" else None,
        )
    d.insert(
        "drafts",
        id=legacy_id("locked"),
        branch_id=root,
        kind="child",
        anchor_kind="answer",
        anchor_version_id=legacy_id("assistant-v1"),
        question="待解锁",
        updated_at=STAMP,
        harness_id="codex",
        preparing_request_id=legacy_id("children"),
    )
    if pending_delete:
        tid = legacy_id("second")
        d.update("trees", tid, state="pending_delete")
        d.insert(
            "catalog_operations",
            id=legacy_id("operation"),
            kind="delete_tree",
            target_id=tid,
            project_id=d.get("trees", tid)["project_id"],
            original_position=1,
            state="open",
            created_at=STAMP,
            expires_at="2026-12-10T00:00:05+00:00",
        )
    prefs = json.loads(d.value("select value_json from settings where key='global'"))
    oc_id = legacy_id("opencode")
    oc_model = f"oc:{oc_id}:provider:provider:deepseek/chat"
    prefs.update(
        codex_path="/legacy/cli",
        acp_adapter_path="/legacy/adapter",
        response_verbosity="detailed",
        harness_preferences={
            "opencode": {
                "model": oc_model,
                "effort": None,
                "visible_models": {oc_id: [oc_model]},
            }
        },
        future_preference="retain-in-offline-copy",
    )
    d.execute("update settings set value_json=? where key='global'", json.dumps(prefs))
    d.insert(
        "settings",
        key="codex_auth",
        value_json=json.dumps({"mode": "reuse" if reuse else "app"}),
    )


def _backup(root: Path, revision: str):
    backup = root / "backups" / legacy_id("backup-" + revision)
    db = root / "learning.sqlite3"
    if revision < "0004":
        copy_db(db, backup.with_suffix(".sqlite3"))
        return
    (backup / "objects").mkdir(parents=True)
    target = backup / "learning.sqlite3"
    copy_db(db, target)
    blob_id = legacy_id("available")
    (backup / "objects" / blob_id).write_bytes(BLOB)
    write_private(
        backup / "manifest.json",
        {
            "format": "bundle_v2",
            "schema_version": revision,
            "created_at": STAMP,
            "db": {
                "file": target.name,
                "size_bytes": target.stat().st_size,
                "sha256": sha256(target.read_bytes()).hexdigest(),
            },
            "blobs": [
                {
                    "id": blob_id,
                    "sha256": sha256(BLOB).hexdigest(),
                    "size_bytes": len(BLOB),
                }
            ],
            "missing_blob_ids": [legacy_id("missing")],
        },
    )


def _machine(root: Path, reuse: bool):
    write_private(root / "public-domains.json", {"domains": ["legacy.invalid"]})
    write_private(root / "sandbox.json", {"mode": "off", "download_source": "official"})
    if not reuse:
        write_private(
            root / "codex-login" / "auth.json",
            {"OPENAI_API_KEY": SECRET_MARKER + "codex"},
        )
    scope = data_root(root).name
    write_private(
        data_root(root) / "preferences.json",
        {"download_source": "official", "pending_cli": "/legacy/cli"},
    )
    agy.Settings(
        connections=[
            agy.Profile(
                id=profile_id("agy-host"),
                alias="曾引用主机",
                method="host",
                identity=agy.account_id("host@example.invalid"),
            ),
            agy.Profile(
                id=profile_id("agy-key"),
                alias="个人",
                method="gemini_key",
                key=SECRET_MARKER + "gemini",
            ),
        ]
    ).save(root / "antigravity-home" / scope)
    ds_root = root / "dsh-home" / scope
    settings = dsh.Settings()
    key = SECRET_MARKER + "dsh"
    ref = profile_id("secret")
    write_private(dsh.secret_path(ds_root, ref), key)
    settings.connections = [
        dsh.Profile(
            id=profile_id("dsh-host"),
            alias="主机",
            kind="api_key",
            origin="host",
            source_id="old",
            stamp=settings.stamp("old"),
        ),
        dsh.Profile(
            id=profile_id("dsh-custom"),
            alias="旧地址",
            kind="custom",
            protocol="openai_chat",
            base_url="https://model.invalid/v1",
            models=[dsh.Model(id="example")],
            secret=ref,
            stamp=settings.stamp(key),
        ),
    ]
    settings.save(ds_root)
    oc = root / "opencode-home"
    ident = legacy_id("opencode")
    write_private(
        oc / "connections.json",
        {
            "enabled": True,
            "download_source": "official",
            "connections": [
                {
                    "id": ident,
                    "alias": "仅原设备",
                    "kind": "provider",
                    "provider": "deepseek",
                    "method": "key",
                    "enabled": True,
                    "lan_enabled": False,
                }
            ],
        },
    )
    data = oc / "profiles" / ident / "data"
    data.mkdir(parents=True)
    with closing(sqlite3.connect(data / "opencode.db")) as con, con:
        con.execute(
            "create table credential(id,integration_id,label,active,time_updated,value)"
        )
        con.execute(
            "insert into credential values(?,?,?,?,?,?)",
            (
                "old",
                "deepseek",
                "test",
                1,
                1,
                json.dumps({"type": "key", "key": SECRET_MARKER + "oc"}),
            ),
        )


def make_legacy(
    root: Path, *, reuse=False, pending_delete=True, all_backups=True
) -> Path:
    """Create only in a fresh root. Old backups predate the interrupted writes."""
    root.mkdir(mode=0o700, parents=True)
    (root / "backups").mkdir()
    path = root / "learning.sqlite3"
    for revision in REVISIONS:
        upgrade(path, revision)
        with connection(path, write=True) as d:
            if revision == "0001":
                _history(d)
            elif revision == "0004":
                _files(d, root)
            elif revision == "0012":
                _catalog(d)
        if all_backups or revision == "0012":
            _backup(root, revision)
    with connection(path, write=True) as d:
        _interrupted(d, reuse=reuse, pending_delete=pending_delete)
    _machine(root, reuse)
    return path
