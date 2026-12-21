"""Project directory. The route table mirrors the public catalog protocol."""

import unicodedata
from typing import Annotated, Literal

from fastapi import Header, Response

import contracts as c
import lifecycle
import records
from commands import defaults
from db import harness_v2, now, require, uid
from harness_plugins.compat import legacy_id
from maintenance import preferences

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Revision = Annotated[int, Header(alias="X-Catalog-Revision", ge=1)]
Match = Annotated[int, Header(alias="If-Match", ge=1)]
Digest = Annotated[str, Header(alias="X-Impact-Digest")]


def workspace_guard(path, method, library, *, owned=False):
    parts = path.removeprefix("/api/v1/").split("/")
    group = parts[0]
    owner = {
        "branches": "select id from branches where id=?",
        "requests": "select parent_id from requests where id=?",
        "messages": "select branch_id from messages where id=?",
        "versions": "select m.branch_id from message_versions v join messages m on m.id=v.message_id where v.id=?1 union select branch_id from runs where planned_id=?1",
        "drafts": "select branch_id from drafts where id=?",
        "runs": "select branch_id from runs where id=?",
    }.get(group)
    writing = method not in ("GET", "HEAD", "OPTIONS") and group not in (
        "settings",
        "connection",
        "security",
    )
    if not writing and not owner and not owned:
        return None

    sync = group == "branches" and len(parts) == 3 and parts[2] == "sync"
    version_read = group == "versions" and library is not None

    def check(d):
        if writing or sync or version_read:
            require(
                library and d.value("select library_id from catalog_state") == library,
                "LIBRARY_CHANGED",
            )
        if owned and len(parts) > 1:
            if group == "projects" and not (method == "PUT" and parts[1] == "order"):
                d.one("select id from projects where id=?", parts[1])
            elif group == "trees":
                d.one(
                    """select t.id from trees t join projects p on p.id=t.project_id
                    where t.id=?""",
                    parts[1],
                )
            elif group == "catalog-operations":
                d.one(
                    """select o.id from catalog_operations o
                    join projects p on p.id=o.project_id
                    left join trees t on t.id=o.target_id and t.project_id=p.id
                    where o.id=? and case when o.kind='delete_tree'
                    then t.id is not null else o.target_id=p.id end""",
                    parts[1],
                )
        if owner and len(parts) > 1:
            state = d.value(
                f"""select case when t.state='pending_delete' then t.state else p.state end
                from branches b join trees t on b.tree_id=t.id join projects p on p.id=t.project_id
                where b.id=({owner})""",
                parts[1],
            )
            if owned or sync or version_read:
                require(state is not None, "NOT_FOUND", 404)
            require(state != "archived", "PROJECT_ARCHIVED")
            require(state != "pending_delete", "PENDING_DELETE")
        if group == "drafts" and len(parts) >= 4 and parts[2] == "uploads":
            if owned and (method == "DELETE" or len(parts) == 5):
                d.one(
                    "select id from draft_uploads where id=? and draft_id=?",
                    parts[3],
                    parts[1],
                )
            require(
                not d.value(
                    "select 1 from draft_uploads where id=? and draft_id<>?",
                    parts[3],
                    parts[1],
                ),
                "NOT_FOUND",
                404,
            )

    return check


def projects(d, state, only=None):
    return d.rows(
        """select p.id,p.title,p.state,p.archived_at,p.created_at,p.updated_at,
        count(distinct t.id) tree_count,count(b.id) branch_count
        from projects p left join trees t on t.project_id=p.id and t.state='active'
        left join branches b on b.tree_id=t.id where p.state=? and (? is null or p.id=?) group by p.id
        order by p.archived_at desc, case when p.state='active' then p.position end,p.id""",
        state,
        only,
        only,
    )


def listing(d, state="active"):
    snap = records.snapshot(d)
    ops = d.rows(
        "select id from catalog_operations where state='open' and expires_at>? order by created_at,id",
        snap["server_time"],
    )
    return dict(
        **snap,
        projects=projects(d, state),
        operations=[lifecycle.operation(d, o["id"]) for o in ops],
        pending_delete_count=lifecycle.pending(d),
    )


def active(d, pid):
    state = d.get("projects", pid)["state"]
    require(state != "archived", "PROJECT_ARCHIVED")
    require(state == "active", "PENDING_DELETE")


def group(d, pid):
    if pid:
        active(d, pid)
        return d.rows(
            "select id,state from trees where project_id=? order by position", pid
        )
    return d.rows("select id,state from projects order by position")


def save_order(d, pid, items):
    if pid:
        d.execute("update trees set position=-position-1 where project_id=?", pid)
    else:
        d.execute("update projects set position=-position-1")
    for i, item in enumerate(items):
        if pid:
            d.update("trees", item, project_id=pid, position=i)
        else:
            d.update("projects", item, position=i)


def reorder_projects(d, order):
    rows = group(d, None)
    current = [r["id"] for r in rows if r["state"] == "active"]
    require(sorted(current) == sorted(order), "INVALID_ORDER", 422)
    if current != order:
        changes = iter(order)
        save_order(
            d,
            None,
            [next(changes) if r["state"] == "active" else r["id"] for r in rows],
        )
        d.catalog_changed(order)


def move(d, tid, body, revision):
    src, dest = body["source_project_id"], body["target_project_id"]
    t = records.require_tree(d, tid)
    require(t["revision"] == revision, "REVISION_CONFLICT")
    require(t["project_id"] == src and src != dest, "INVALID_PROJECT_STATE")
    rest = [r["id"] for r in group(d, src) if r["id"] != tid]
    to = [tid, *[r["id"] for r in group(d, dest)]]
    save_order(d, src, rest)
    save_order(d, dest, to)
    # A move is transparent to a child already admitted on this exact topology.
    d.execute(
        """update requests set revision=revision+1 where state='preparing' and operation='children'
        and revision=? and parent_id in (select id from branches where tree_id=?)""",
        revision,
        tid,
    )
    records.bump(d, tid, revision)
    d.catalog_changed([src, dest], [tid])


def project_title(d, pid, title):
    title = title.strip()
    require(title, "VALIDATION_ERROR", 422)
    key = unicodedata.normalize("NFC", unicodedata.normalize("NFC", title).casefold())
    require(
        not d.value(
            "select id from projects where title_key=? and id is not ?", key, pid
        ),
        "PROJECT_TITLE_TAKEN",
    )
    ts = now()
    if pid is None:
        pid = uid()
        d.execute("update projects set position=-position-1")
        d.execute("update projects set position=-position")
        d.insert(
            "projects",
            id=pid,
            title=title,
            title_key=key,
            position=0,
            created_at=ts,
            updated_at=ts,
        )
    else:
        active(d, pid)
        if d.get("projects", pid)["title"] == title:
            return pid
        d.update("projects", pid, title=title, title_key=key, updated_at=ts)
    d.catalog_changed([pid])
    return pid


def create_tree(d, jobs, body):
    h = body.get("harness_id")
    modern = harness_v2.get()
    if h is None and not modern:
        h = legacy_id(jobs) if d.owner_id else jobs.provider.harness_id
        if d.owner_id is None and not body.get("reuse_blank"):
            # Pre-account catalogs used Codex by default in mixed installations.
            h = (
                "fake"
                if set(jobs.providers) - {"opencode", "antigravity", "dsh"} == {"fake"}
                else "codex"
            )
    if body.get("reuse_blank"):
        pid = body["project_id"]
        active(d, pid)
        require(body["title"] in ("新建对话", "新建会话"), "VALIDATION_ERROR", 422)
        existing = d.value(
            """select t.id from trees t join branches b on b.tree_id=t.id
               where t.project_id=? and t.state='active' and t.title in ('新建对话', '新建会话') and b.parent_id is null
               and not exists (select 1 from messages where branch_id=b.id)
               order by t.position limit 1""",
            pid,
        )
        if existing:
            if not modern:
                require(
                    d.value(
                        "select harness_id from branches where tree_id=? and parent_id is null",
                        existing,
                    ),
                    "CLIENT_REFRESH_REQUIRED",
                )
            return existing
        if modern:
            prefs = preferences(d)
            if h is None:
                return records.create(d, pid, body["title"], None)
            require(
                h in jobs.providers or h == prefs["last_root_harness_id"],
                "HARNESS_UNAVAILABLE",
                422,
            )
            last = prefs.get("last_root_combo")
            if h == prefs["last_root_harness_id"] and isinstance(last, dict):
                combo = last["model"], last["effort"]
            elif h in jobs.providers:
                combo = defaults(jobs.providers[h], prefs)
            else:
                combo = None, None
            return records.create(d, pid, body["title"], h, *combo)
        # Only an inert branch is created here. No probe, provider session or
        # grant. Admission still calls jobs.resolve before the first question.
        require(h in jobs.providers, "HARNESS_UNAVAILABLE", 422)
        combo = defaults(
            jobs.providers[h], preferences(d), None if d.owner_id else jobs.provider
        )
        return records.create(d, pid, body["title"], h, *combo)
    require(h, "HARNESS_REQUIRED", 422)
    target = jobs.resolve(h)
    prefs = preferences(d, None if modern else {"last_root_harness_id": h})
    combo = defaults(target, prefs, None if d.owner_id else jobs.provider)
    if d.owner_id:
        require(
            target.caps["connection_status"] == "connected"
            and target.caps["auth_status"] == "authenticated",
            "HARNESS_UNAVAILABLE",
            422,
        )
        if combo[0]:
            jobs.check_visible(target, prefs, combo[0])
            target.validate(*combo)
    elif h in ("opencode", "antigravity", "dsh"):
        jobs.check_visible(target, prefs, combo[0])
        target.validate(*combo)
    else:
        require(
            target.caps["connection_status"] == "connected"
            and target.caps["auth_status"] == "authenticated",
            "HARNESS_UNAVAILABLE",
            422,
        )
    return records.create(
        d,
        body["project_id"],
        body["title"].strip(),
        h,
        *combo,
    )


def response(d, jobs, kind, target, oid, replayed):
    p = t = None
    if kind in ("create_project", "rename_project", "restore_project"):
        p = next(iter(projects(d, "active", target)), None)
    if kind in ("create_tree", "rename_tree", "move_tree"):
        pid = d.value("select project_id from trees where id=?", target)
        t = next(iter(records.summaries(d, pid, jobs.pending, target)), None)
    return dict(
        **records.snapshot(d),
        replayed=replayed,
        reused=replayed and kind == "create_tree",
        target_id=target,
        project=p,
        tree=t,
        root_branch=t and t["root"],
        operation=lifecycle.operation(d, oid) if oid else None,
    )


def execute(
    d, jobs, key, kind, target=None, body=None, revision=None, match=None, impact=None
):
    snap = records.snapshot(d)
    payload = body.model_dump() if body else {}
    if d.owner_id is not None:
        if kind == "project_order":
            known = {row["id"] for row in d.rows("select id from projects")}
            require(known.issuperset(payload["project_ids"]), "NOT_FOUND", 404)
        elif kind == "create_tree":
            d.one("select id from projects where id=?", payload["project_id"])
        elif kind == "move_tree":
            for key_name in ("source_project_id", "target_project_id"):
                d.one("select id from projects where id=?", payload[key_name])
    if kind == "create_tree" and harness_v2.get():
        require(
            body is not None and "harness_id" in body.model_fields_set,
            "VALIDATION_ERROR",
            422,
        )
        payload["contract_version"] = 2
    if kind == "create_tree" and not payload["reuse_blank"]:
        del payload["reuse_blank"]  # Preserve pre-0009 idempotency digests.
    digest = lifecycle.digest(
        [snap["library_id"], kind, target, payload, revision, match, impact]
    )
    old = d.rows("select * from catalog_commands where key=?", key)
    if (
        d.owner_id is not None
        and kind == "move_tree"
        and not (old and old[0]["payload_hash"] == digest)
    ):
        d.one(
            "select id from trees where id=? and project_id=?",
            target,
            payload["source_project_id"],
        )
    if old:
        require(old[0]["payload_hash"] == digest, "KEY_CONFLICT")
        return response(
            d, jobs, kind, old[0]["target_id"], old[0]["operation_id"], True
        ), None
    require(not d.value("select 1 from root_keys where key=?", key), "KEY_CONFLICT")
    if revision is not None:
        require(snap["catalog_revision"] == revision, "CATALOG_CONFLICT")
    oid = isolation = None
    match kind:
        case "create_project" | "rename_project":
            target = project_title(d, target, payload["title"])
        case "project_order":
            reorder_projects(d, payload["project_ids"])
            target = snap["library_id"]
        case "create_tree":
            target = create_tree(d, jobs, payload)
        case "rename_tree":
            records.rename(d, "trees", target, **payload)
        case "move_tree":
            move(d, target, payload, match)
        case "restore_project":
            require(
                d.get("projects", target)["state"] == "archived",
                "INVALID_PROJECT_STATE",
            )
            ts = now()
            lifecycle.supersede(d, target, ts)
            d.update(
                "projects", target, state="active", archived_at=None, updated_at=ts
            )
            d.catalog_changed([target])
        case "undo":
            oid = target
            target = lifecycle.undo(d, oid)
        case "archive_project" | "delete_project" | "delete_tree":
            oid, isolation = lifecycle.confirm(d, jobs, kind, target, impact, match)
        case _:
            raise ValueError(kind)
    result = response(d, jobs, kind, target, oid, False)
    if kind == "create_tree":
        result["reused"] = result["catalog_revision"] == snap["catalog_revision"]
    d.insert(
        "catalog_commands",
        key=key,
        payload_hash=digest,
        kind=kind,
        target_id=target,
        operation_id=oid,
        result_revision=result["catalog_revision"],
        created_at=now(),
    )
    return result, isolation


def register(router, jobs, wake, *, branch_sync=True):
    db = jobs.db

    async def write(key, kind, target, body=None, *conditions):
        async with jobs.gate, db.lock:
            result, isolation = await db.transact(
                execute, jobs, key, kind, target, body, *conditions
            )
            if isolation:
                jobs.isolate(*isolation)
                wake.set()
            changed = not (
                kind == "rename_tree"
                and body is not None
                and result["tree"]
                and result["tree"]["revision"] == body.revision
            )
            if result["tree"] and not result["replayed"] and changed:
                jobs.changed(result["tree"]["id"], result["tree"]["revision"])
            return result

    @router.get(
        "/projects",
        response_model=c.Projects,
        responses={
            200: {
                "headers": {
                    "X-Curio-Branch-Sync": {
                        "description": "1 for active catalogs when incremental reads are enabled",
                        "schema": {"type": "string"},
                    }
                }
            }
        },
    )
    async def get_projects(
        response: Response, state: Literal["active", "archived"] = "active"
    ):
        data = await db.read(listing, state)
        if branch_sync and state == "active":
            response.headers["X-Curio-Branch-Sync"] = "1"
        return data

    @router.get("/trees", response_model=c.Trees)
    async def get_trees(project_id: str):
        def read(d):
            active(d, project_id)
            return dict(
                **records.snapshot(d),
                project_id=project_id,
                trees=records.summaries(d, project_id, jobs.pending),
            )

        return await db.read(read)

    @router.get("/trees/{id}/legacy-titles", response_model=c.LegacyTitles)
    async def legacy(id: str):
        def read(d):
            records.require_tree(d, id)
            return d.one(
                "select tree_title,root_title from trees t left join tree_legacy_titles l on t.id=l.tree_id where t.id=?",
                id,
            )

        return await db.read(read)

    @router.get("/trees/{id}/impact", response_model=c.Impact)
    async def tree_impact(id: str, action: Literal["delete_tree"]):
        return await db.read(lifecycle.impact, action, id)

    @router.get("/projects/{id}/impact", response_model=c.Impact)
    async def project_impact(
        id: str, action: Literal["archive_project", "delete_project"]
    ):
        return await db.read(lifecycle.impact, action, id)

    @router.post("/projects", status_code=201, response_model=c.CatalogResult)
    async def add_project(body: c.ProjectTitle, key: Key, revision: Revision):
        return await write(key, "create_project", None, body, revision)

    @router.put("/projects/order", response_model=c.CatalogResult)
    async def project_order(body: c.ProjectOrder, key: Key, revision: Revision):
        return await write(key, "project_order", None, body, revision)

    @router.patch("/projects/{id}", response_model=c.CatalogResult)
    async def rename_project(
        id: str, body: c.ProjectTitle, key: Key, revision: Revision
    ):
        return await write(key, "rename_project", id, body, revision)

    @router.post("/trees", status_code=201, response_model=c.CatalogResult)
    async def add_tree(body: c.CreateTreeRequest, key: Key, revision: Revision):
        return await write(key, "create_tree", None, body, revision)

    @router.patch("/trees/{id}", response_model=c.CatalogResult)
    async def rename_tree(id: str, body: c.RenameRequest, key: Key):
        return await write(key, "rename_tree", id, body)

    @router.post("/trees/{id}/move", response_model=c.CatalogResult)
    async def move_tree(
        id: str, body: c.MoveTree, key: Key, revision: Revision, match: Match
    ):
        return await write(key, "move_tree", id, body, revision, match)

    @router.post("/projects/{id}/restore", response_model=c.CatalogResult)
    async def restore_project(id: str, key: Key, revision: Revision):
        return await write(key, "restore_project", id, None, revision)

    @router.post("/projects/{id}/archive", response_model=c.CatalogResult)
    async def archive_project(id: str, key: Key, digest: Digest):
        return await write(key, "archive_project", id, None, None, None, digest)

    @router.delete("/projects/{id}", status_code=202, response_model=c.CatalogResult)
    async def delete_project(id: str, key: Key, digest: Digest):
        return await write(key, "delete_project", id, None, None, None, digest)

    @router.delete("/trees/{id}", status_code=202, response_model=c.CatalogResult)
    async def delete_tree(id: str, key: Key, digest: Digest, match: Match):
        return await write(key, "delete_tree", id, None, None, match, digest)

    @router.post("/catalog-operations/{id}/undo", response_model=c.CatalogResult)
    async def undo_operation(id: str, key: Key):
        return await write(key, "undo", id)
