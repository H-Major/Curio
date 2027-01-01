"""Persistent five-second undo, admission freeze and restart-safe finalization."""

import asyncio
import hashlib
import json
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import project_choices
import records
import sidebar_activity
from chat_groups import CHATS, GROUPS, draft_id, require_project
from db import ACTIVE, now, require, uid


def digest(data):
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def pending(d):
    return d.value(
        "select count(*) from catalog_operations where state='open' and kind!='archive_project'"
    )


def active_projects(d):
    return d.value(
        "select count(*) from projects where state='active' and id not in (?,?)",
        *GROUPS,
    )


def validate(d):
    require(
        active_projects(d)
        and not d.value("""
        select 1 from catalog_operations o left join projects p on p.id=o.project_id
        left join trees t on t.id=o.target_id and t.project_id=p.id
        where o.state='open' and (p.id is null or
        (o.kind='delete_tree' and (t.id is null or t.state!='pending_delete' or p.state!='active')) or
        (o.kind!='delete_tree' and (o.target_id!=p.id or
          p.state!=case when o.kind='archive_project' then 'archived' else 'pending_delete' end)))
        union all select 1 from projects p where p.state='pending_delete' and not exists
        (select 1 from catalog_operations o where o.state='open' and o.kind='delete_project' and o.target_id=p.id)
        union all select 1 from trees t where t.state='pending_delete' and not exists
        (select 1 from catalog_operations o where o.state='open' and o.kind='delete_tree' and o.target_id=t.id)
        union all select 1 from trees t left join projects p on t.project_id=p.id
        where p.id is null or t.position is null or not exists(select 1 from branches b where b.tree_id=t.id and b.parent_id is null and b.title=t.title)
        union all select 1 from trees group by project_id having min(position)!=0 or max(position)!=count(*)-1
        union all select 1 from (select count(*) n,min(position) lo,max(position) hi from projects) where lo!=0 or hi!=n-1
        limit 1"""),
        "INVALID_BACKUP",
        422,
    )


def operation(d, oid):
    return d.one(
        """select o.id,o.kind,o.target_id,o.project_id,o.state,o.created_at,o.expires_at,
        case when o.kind='delete_tree' then t.title else p.title end target_title
        from catalog_operations o left join projects p on p.id=o.project_id
        left join trees t on t.id=o.target_id where o.id=?""",
        oid,
    )


def scope(d, pid, tid):
    # A single indexed scope also works beyond the SQLite bind parameter limit.
    d.execute("create temp table if not exists affected(id text primary key)")
    d.execute("delete from affected")
    d.execute(
        """insert into affected select b.id from branches b join trees t on b.tree_id=t.id
        where t.project_id=? and (? is null or t.id=?)""",
        pid,
        tid,
        tid,
    )


def impact(d, action, target, hub=None):
    tree = records.require_tree(d, target) if action == "delete_tree" else {}
    tid = tree.get("id")
    pid = tree.get("project_id", target)
    if not tid:
        require_project(pid)
    elif pid == CHATS:
        require(tid != draft_id(d), "INVALID_PROJECT_STATE")
    p = d.get("projects", pid)
    require(
        p["state"] == ("archived" if action == "delete_project" else "active"),
        "INVALID_PROJECT_STATE",
    )
    trees = d.rows(
        "select id,revision,state from trees where project_id=? and (? is null or id=?) order by id",
        pid,
        tid,
        tid,
    )
    require(all(t["state"] == "active" for t in trees), "PENDING_DELETIONS")
    scope(d, pid, tid)
    snap = records.snapshot(d)
    ids = d.rows("select id from affected order by id")
    data = [
        snap["library_id"],
        action,
        pid,
        p["title"],
        p["state"],
        p["archived_at"],
        trees,
        ids,
    ]
    drafts = d.rows(
        "select id,draft_revision from drafts where branch_id in affected order by id"
    )
    files = d.rows("""select a.id,a.upload_id,qa.question_version_id from attachments a
        left join draft_uploads u on u.id=a.upload_id left join drafts dr on dr.id=u.draft_id
        left join question_attachments qa on qa.attachment_id=a.id
        left join message_versions v on v.id=qa.question_version_id left join messages m on m.id=v.message_id
        left join queue_files qf on qf.attachment_id=a.id and qf.position is not null
        left join queue_items qi on qi.id=qf.item_id
        where dr.branch_id in affected or m.branch_id in affected or qi.branch_id in affected order by a.id""")
    active = d.value(
        f"select count(*) from runs where branch_id in affected and status in {ACTIVE}"
    )
    if action != "archive_project":
        data.extend(
            [
                drafts,
                files,
                d.rows(
                    "select v.id from message_versions v join messages m on m.id=v.message_id where m.branch_id in affected order by v.id"
                ),
                d.rows(
                    "select id,status,cancelled_by_user from runs where branch_id in affected order by id"
                ),
                d.rows(
                    "select id,state from requests where parent_id in affected order by id"
                ),
                d.rows(
                    "select u.id,u.state from draft_uploads u join drafts dr on u.draft_id=dr.id where dr.branch_id in affected order by u.id"
                ),
                d.rows(
                    "select f.* from question_focus f join message_versions v on v.id=f.question_version_id join messages m on m.id=v.message_id where m.branch_id in affected order by 1,2"
                ),
            ]
        )
    extra = {}
    if hub and tid is None:
        from development.bindings import read

        terminals = sorted(
            t.id for t in hub.terminals.values() if t.project_id == pid and not t.closed
        )
        directory = read(d, pid)
        if directory or terminals:
            data.append([directory.id if directory else None, terminals])
            extra.update(development=bool(directory), terminal_count=len(terminals))
    return dict(
        **snap,
        **extra,
        action=action,
        project_id=pid,
        project_title=p["title"],
        tree_id=tid,
        tree_title=tree.get("title"),
        tree_revision=tree.get("revision"),
        tree_count=len(trees),
        branch_count=len(ids),
        draft_count=len(drafts),
        attachment_count=len(files),
        active_run_count=active,
        impact_digest=digest(data),
    )


def supersede(d, pid, ts):
    d.execute(
        """update catalog_operations set state=case when expires_at<=? then 'expired' else 'superseded' end
        where state='open' and kind='archive_project' and project_id=?""",
        ts,
        pid,
    )


def freeze(d, jobs, remove, ts):
    branches = {r["id"] for r in d.rows("select id from affected")}
    uploads = d.rows("""select u.id,u.draft_id from draft_uploads u join drafts dr on u.draft_id=dr.id
            where dr.branch_id in affected and u.state in ('reserved','uploading')""")
    d.execute(
        """update drafts set preparing_request_id=null,draft_revision=draft_revision+1,updated_at=?
        where branch_id in affected and (preparing_request_id is not null or id in
        (select draft_id from draft_uploads where state in ('reserved','uploading')))""",
        ts,
    )
    d.execute(
        """update draft_uploads set state='failed',error_code='UPLOAD_INTERRUPTED',updated_at=?
        where draft_id in (select id from drafts where branch_id in affected) and state in ('reserved','uploading')""",
        ts,
    )
    d.execute(
        "update requests set state='failed',error_code='SUMMARY_CANCELLED' where state='preparing' and parent_id in affected"
    )
    from question_queue import storage

    for branch in branches:
        for row in storage.pending(d, branch):
            if row["state"] == "preparing":
                storage.failed_prepare(d, row["preparation_request_id"])
            if row["state"] == "steering":
                storage.interrupt(d, row["target_run_id"])
        storage.pause(d, branch, "archived")
    if remove:
        for row in d.rows(
            f"select * from runs where branch_id in affected and status in {ACTIVE}"
        ):
            live = jobs.runs.get(row["id"], row)
            d.update(
                "runs",
                row["id"],
                status="cancelled",
                cancelled_by_user=1,
                seq=live["seq"] + 1,
                partial_text=live["partial_text"],
                updated_at=ts,
            )
        d.execute("update sessions set state='stale' where branch_id in affected")
    return branches, [r["id"] for r in uploads], remove


def confirm(d, jobs, kind, target, expected, revision):
    require(expected, "VALIDATION_ERROR", 422)
    view = impact(d, kind, target, getattr(jobs, "development", None))
    pid, tid = view["project_id"], view["tree_id"]
    ts = now()
    if tid:
        require(revision is not None, "VALIDATION_ERROR", 422)
        require(view["tree_revision"] == revision, "REVISION_CONFLICT")
    require(view["impact_digest"] == expected, "IMPACT_CHANGED")
    position = d.get("trees" if tid else "projects", target)["position"]
    if kind == "archive_project":
        require(
            active_projects(d) > 1,
            "LAST_ACTIVE_PROJECT",
        )
        d.update("projects", pid, state="archived", archived_at=ts, updated_at=ts)
    elif tid:
        records.bump(d, tid, revision)
        d.update("trees", tid, state="pending_delete")
    else:
        supersede(d, pid, ts)
        d.update("projects", pid, state="pending_delete", updated_at=ts)
    isolation = freeze(d, jobs, kind != "archive_project", ts)
    oid = uid()
    ts = now()
    d.insert(
        "catalog_operations",
        id=oid,
        kind=kind,
        target_id=target,
        project_id=pid,
        original_position=position,
        state="open",
        created_at=ts,
        expires_at=(datetime.fromisoformat(ts) + timedelta(seconds=5)).isoformat(),
    )
    d.catalog_changed([pid], [tid] if tid else [])
    return oid, isolation


def undo(d, oid):
    op = operation(d, oid)
    ts = now()
    require(
        op["state"] not in ("finalized", "expired") and op["expires_at"] > ts,
        "UNDO_EXPIRED",
        410,
    )
    require(op["state"] == "open", "OPERATION_CLOSED")
    target, pid = op["target_id"], op["project_id"]
    if op["kind"] == "delete_tree":
        require(
            d.execute(
                "update trees set state='active' where id=? and project_id=? and state='pending_delete'",
                target,
                pid,
            ).rowcount,
            "OPERATION_CLOSED",
        )
        records.bump(d, target, d.get("trees", target)["revision"])
    else:
        p = d.get("projects", pid)
        archive = op["kind"] == "archive_project"
        require(
            p["state"] == ("archived" if archive else "pending_delete"),
            "OPERATION_CLOSED",
        )
        d.update(
            "projects",
            pid,
            state="active" if archive else "archived",
            archived_at=None if archive else p["archived_at"],
            updated_at=ts,
        )
        d.catalog_changed([pid])
    d.update("catalog_operations", oid, state="undone")
    return target


def finalize(d, oid):
    op = operation(d, oid)
    if op["state"] != "open" or op["expires_at"] > now():
        return False
    if op["kind"] == "archive_project":
        d.update("catalog_operations", oid, state="expired")
        return False
    validate(d)
    pid = op["project_id"]
    tid = op["target_id"] if op["kind"] == "delete_tree" else None
    scope(d, pid, tid)
    d.execute("update branches set active_tip_id=null where id in affected")
    d.execute(
        "delete from settings where key in (select ? || id from trees where project_id=? and (? is null or id=?))",
        sidebar_activity.PREFIX, pid, tid, tid,
    )
    d.execute(
        "delete from settings where key in (select 'sidebar.used.tree.' || id from trees where project_id=? and (? is null or id=?))",
        pid, tid, tid,
    )
    d.execute(
        "delete from settings where key in (select 'session-import:' || id from trees where project_id=? and (? is null or id=?))",
        pid, tid, tid,
    )
    if tid is None:
        d.execute("delete from settings where key=?", "sidebar.used.project." + pid)
    # Delete leaves in depth order to stay under SQLite's cascade limit.
    for row in d.rows(
        "select distinct depth from branches where id in affected order by depth desc"
    ):
        d.execute("delete from branches where id in affected and depth=?", row["depth"])
    d.execute(
        "delete from trees where project_id=? and (? is null or id=?)", pid, tid, tid
    )
    if not tid:
        d.execute("delete from settings where key=?", project_choices.PREFIX + pid)
        d.execute("delete from settings where key=?", "development:" + pid)
        d.execute("delete from projects where id=?", pid)
    table = "trees" if tid else "projects"
    where, args = (" where project_id=?", (pid,)) if tid else ("", ())
    d.execute(f"update {table} set position=-position-1" + where, *args)
    d.execute(
        f"""with ranked as materialized (select id,row_number() over (order by position desc)-1 pos from {table}{where})
        update {table} set position=(select pos from ranked where ranked.id={table}.id){where}""",
        *args,
        *args,
    )
    records.cleanup_orphans(d)
    d.update(
        "catalog_operations",
        oid,
        state="finalized",
        next_retry_at=None,
        last_error_code=None,
    )
    d.catalog_changed([pid], [tid] if tid else [])
    return True


def retry(d, oid):
    attempts = d.get("catalog_operations", oid)["attempts"] + 1
    d.update(
        "catalog_operations",
        oid,
        attempts=attempts,
        last_error_code="CLEANUP_FAILED",
        next_retry_at=(
            datetime.now(UTC) + timedelta(seconds=min(60, 2 ** min(6, attempts - 1)))
        ).isoformat(),
    )


def _finalize_branches(d, oid):
    if finalize(d, oid):
        return [r["id"] for r in d.rows("select id from affected")]
    return None


async def sweep(jobs):
    while True:
        async with jobs.gate:
            due = await jobs.db.read(
                lambda d: (
                    d.rows("""select id,coalesce(next_retry_at,expires_at) deadline from catalog_operations
                where state='open' order by deadline,id limit 1""")
                )
            )
            if not due:
                return None
            wait = (
                datetime.fromisoformat(due[0]["deadline"]) - datetime.now(UTC)
            ).total_seconds()
            if wait > 0:
                return wait
            oid = due[0]["id"]
            try:
                removed = await jobs.db.call(_finalize_branches, oid)
            except Exception:  # noqa: BLE001 - keep other cleanup operations running
                logging.getLogger(__name__).warning("Cleanup failed operation=%s", oid)
                await jobs.db.call(retry, oid)
                continue
        if removed is not None:
            if history := getattr(jobs, "history", None):
                for branch in removed:
                    history.forget(branch)
            await jobs.store.gc_pending_blobs(jobs.db)


async def worker(jobs, wake):
    while True:
        wake.clear()
        try:
            wait = await sweep(jobs)
        except Exception:  # noqa: BLE001 - keep other cleanup operations running
            logging.getLogger(__name__).warning("Catalog scan failed")
            wait = 1
        with suppress(TimeoutError):
            await asyncio.wait_for(wake.wait(), wait)
