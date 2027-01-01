"""Synthetic account contents for personal backup, capacity and recovery checks."""

from hashlib import sha256
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from db import Query
from project_export import connection

STAMP = "2026-12-10T00:00:00+00:00"
BLOB = "资料 · 有效文件 📄".encode()


def sample_id(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, "https://fixture.invalid/" + name))


def _history(d: Query):
    ts = {"created_at": STAMP, "updated_at": STAMP}
    tree, root = sample_id("tree"), sample_id("root")
    d.insert(
        "trees",
        id=tree,
        title="历史会话",
        project_id=d.value("select id from projects where position=0"),
        position=0,
        **ts,
    )
    d.insert(
        "branches", id=root, tree_id=tree, title="历史会话", harness_id="codex", **ts
    )
    previous = None
    for role, body in (("user", "历史问题"), ("assistant", "第一段🌳回答")):
        message, version = sample_id(role), sample_id(role + "-v1")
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
        id=sample_id("completed"),
        branch_id=root,
        question_version_id=sample_id("user-v1"),
        answer_version_id=previous,
        planned_id=previous,
        message_id=sample_id("assistant"),
        status="completed",
        harness_id="codex",
        search_enabled=False,
        model="gpt-6-luna",
        effort="low",
        **ts,
    )
    d.insert(
        "branches",
        id=sample_id("child"),
        tree_id=tree,
        parent_id=root,
        title="已有划词",
        harness_id="codex",
        depth=1,
        **ts,
    )
    d.insert(
        "anchors",
        id=sample_id("selection"),
        anchor_kind="selection",
        child_branch_id=sample_id("child"),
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
    objects.parent.mkdir(exist_ok=True, mode=0o700)
    objects.mkdir(exist_ok=True, mode=0o700)
    draft, upload = sample_id("draft"), sample_id("upload")
    d.insert(
        "drafts",
        id=draft,
        branch_id=sample_id("root"),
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
        blob, file = sample_id(name), sample_id(name + "-file")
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
                question_version_id=sample_id("user-v1"),
                attachment_id=file,
                position=0,
            )


def _catalog(d: Query):
    ts = {"created_at": STAMP, "updated_at": STAMP}
    columns = {row[1] for row in d.execute("PRAGMA table_info(projects)")}
    fields = {}
    if "icon_color" in columns:
        fields["icon_color"] = "#007788"
    if "title_key" in columns:
        fields["title_key"] = "旧归档"
    d.insert(
        "projects",
        id=sample_id("archive"),
        title="旧归档",
        **fields,
        state="archived",
        position=1,
        archived_at=STAMP,
        **ts,
    )
    for name, title, pos in (("second", "次序", 1), ("archived", "归档会话", 0)):
        pid = (
            sample_id("archive")
            if not pos
            else d.value("select id from projects where position=0")
        )
        d.insert(
            "trees", id=sample_id(name), title=title, project_id=pid, position=pos, **ts
        )
        d.insert(
            "branches",
            id=sample_id(name + "-root"),
            tree_id=sample_id(name),
            title=title,
            harness_id="codex",
            **ts,
        )
    d.insert(
        "branches",
        id=sample_id("whole"),
        tree_id=sample_id("tree"),
        title="整段回答",
        parent_id=sample_id("root"),
        depth=1,
        harness_id="codex",
        **ts,
    )
    d.insert(
        "anchors",
        id=sample_id("answer"),
        child_branch_id=sample_id("whole"),
        message_version_id=sample_id("assistant-v1"),
        anchor_kind="answer",
        created_at=STAMP,
    )


def _interrupted(d: Query, *, pending_delete: bool):
    root = sample_id("root")
    ts = {"created_at": STAMP, "updated_at": STAMP}
    d.insert(
        "sessions",
        id=sample_id("session"),
        branch_id=root,
        provider_session_id=sample_id("native-session"),
        path_tip_id=sample_id("assistant-v1"),
        state="active",
        generation=1,
        search_enabled=False,
        harness_id="codex",
        created_at=STAMP,
    )
    d.insert(
        "runs",
        id=sample_id("run"),
        branch_id=root,
        question_version_id=sample_id("user-v1"),
        planned_id=sample_id("planned"),
        message_id=sample_id("assistant"),
        previous_tip=sample_id("assistant-v1"),
        target=sample_id("assistant-v1"),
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
            id=sample_id(operation),
            key=sample_id(operation + "-key"),
            payload_hash=sha256(operation.encode()).hexdigest(),
            parent_id=root,
            operation=operation,
            state=state,
            created_at=STAMP,
            result_id=sample_id("run") if state == "ready" else None,
        )
    d.insert(
        "drafts",
        id=sample_id("locked"),
        branch_id=root,
        kind="child",
        anchor_kind="answer",
        anchor_version_id=sample_id("assistant-v1"),
        question="待解锁",
        updated_at=STAMP,
        harness_id="codex",
        preparing_request_id=sample_id("children"),
    )
    if pending_delete:
        tid = sample_id("second")
        d.update("trees", tid, state="pending_delete")
        d.insert(
            "catalog_operations",
            id=sample_id("operation"),
            kind="delete_tree",
            target_id=tid,
            project_id=d.get("trees", tid)["project_id"],
            original_position=1,
            state="open",
            created_at=STAMP,
            expires_at="2026-12-10T00:00:05+00:00",
        )
    d.execute(
        "update settings set value_json=json_set(value_json,'$.response_verbosity','detailed') where key='global'"
    )


def seed(path, *, pending=False):
    with connection(path, write=True) as d:
        _history(d)
        _files(d, path.parent)
        _catalog(d)
        _interrupted(d, pending_delete=pending)
