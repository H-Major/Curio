"""Project directory. The route table mirrors the public catalog protocol."""

import unicodedata
from typing import Annotated, Literal

from fastapi import Header, Request, Response

import contracts as c
import drafts
import lifecycle
import project_choices
import project_colors
import records
import sidebar_activity
from chat_groups import (
    ARCHIVED_CHATS,
    CHATS,
    GROUPS,
    archived_chats,
    draft_id,
    ensure_group,
    require_project,
)
from commands import defaults
from db import Fault, current_principal, now, require, uid
from development import bindings, imports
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
                require_project(parts[1])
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
    rows = d.rows(
        """select p.id,p.title,p.icon_color,p.state,p.archived_at,p.created_at,p.updated_at,
        (select json_extract(value_json,'$') from settings where key='sidebar.used.project.' || p.id) used_at,
        count(distinct t.id) tree_count,count(b.id) branch_count,
        coalesce(sum(case when b.unread_kind='danger' then 1 else 0 end),0) unread_danger_count,
        coalesce(sum(case when b.unread_kind='completed' then 1 else 0 end),0) unread_completed_count
        from projects p left join trees t on t.project_id=p.id and t.state='active'
        left join branches b on b.tree_id=t.id where p.state=? and p.id not in (?,?)
        and (? is null or p.id=?) group by p.id
        order by p.archived_at desc, case when p.state='active' then p.position end,p.id""",
        state,
        *GROUPS,
        only,
        only,
    )

    project_choices.attach(d, rows)
    actor = current_principal.get()
    if actor and actor.role == "admin":
        directories = dict(
            d.execute(
                "SELECT key, value_json FROM settings WHERE key LIKE 'development:%'"
            ).all()
        )
        for item in rows:
            if raw := directories.get(bindings.PREFIX + item["id"]):
                item["development"] = bindings.Binding.model_validate_json(raw).public()
    return rows


def listing(d, state="active"):
    snap = records.snapshot(d)
    ops = d.rows(
        "select id from catalog_operations where state='open' and expires_at>? order by created_at,id",
        snap["server_time"],
    )
    return dict(
        **snap,
        projects=projects(d, state),
        has_chats=bool(
            d.value("select 1 from trees where project_id=? and state='active' limit 1", CHATS)
        ),
        archived_chats=archived_chats(d) if state == "archived" else [],
        operations=[lifecycle.operation(d, o["id"]) for o in ops],
        pending_delete_count=lifecycle.pending(d),
    )


def active(d, pid):
    state = d.get("projects", pid)["state"]
    require(state != "archived", "PROJECT_ARCHIVED")
    require(state == "active", "PENDING_DELETE")


def group(d, pid):
    if pid != ARCHIVED_CHATS:
        active(d, pid)
    return d.rows("select id from trees where project_id=? order by position", pid)


def save_order(d, pid, items):
    d.execute("update trees set position=-position-1 where project_id=?", pid)
    for i, item in enumerate(items):
        d.update("trees", item, project_id=pid, position=i)


def move(d, jobs, tid, body, revision):
    src, dest = body["source_project_id"], body["target_project_id"]
    if src == ARCHIVED_CHATS:
        require(dest == CHATS, "INVALID_PROJECT_STATE")
        t = d.get("trees", tid)
        require(t["state"] == "active", "PENDING_DELETE")
    else:
        t = records.require_tree(d, tid)
        if src == CHATS:
            require(tid != draft_id(d), "INVALID_PROJECT_STATE")
        else:
            require_project(dest)
    require(t["revision"] == revision, "REVISION_CONFLICT")
    require(t["project_id"] == src and src != dest, "INVALID_PROJECT_STATE")
    if dest in GROUPS:
        ensure_group(d, dest)
    rest = [r["id"] for r in group(d, src) if r["id"] != tid]
    to = [tid, *[r["id"] for r in group(d, dest)]]
    save_order(d, src, rest)
    save_order(d, dest, to)
    isolation = None
    if dest == ARCHIVED_CHATS:
        lifecycle.scope(d, dest, tid)
        isolation = lifecycle.freeze(d, jobs, False, now())
    # A move is transparent to a child already admitted on this exact topology.
    d.execute(
        """update requests set revision=revision+1 where state='preparing' and operation='children'
        and revision=? and parent_id in (select id from branches where tree_id=?)""",
        revision,
        tid,
    )
    records.bump(d, tid, revision)
    d.catalog_changed([src, dest], [tid])
    return isolation


def make_room(d, count):
    d.execute("update projects set position=-position-?", count)
    d.execute("update projects set position=-position")


def project_title(d, pid, title, *, import_position=None):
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
        if import_position is None:
            make_room(d, 1)
        d.insert(
            "projects",
            id=pid,
            title=title,
            title_key=key,
            icon_color=project_colors.random_color(d),
            position=import_position or 0,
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
    h = body["harness_id"]
    if body["project_id"] == CHATS:
        require(body.get("reuse_blank"), "VALIDATION_ERROR", 422)
        ensure_group(d, CHATS)
    if body.get("reuse_blank"):
        pid = body["project_id"]
        active(d, pid)
        require(body["title"] in ("新建对话", "新建会话"), "VALIDATION_ERROR", 422)
        existing = (
            draft_id(d)
            if pid == CHATS
            else d.value(
                """select t.id from trees t join branches b on b.tree_id=t.id
               where t.project_id=? and t.state='active' and t.title in ('新建对话', '新建会话') and b.parent_id is null
               and not exists (select 1 from messages where branch_id=b.id)
               order by t.position limit 1""",
                pid,
            )
        )
        if existing:
            return existing
    pid = body["project_id"]
    if h is None:
        require(body.get("reuse_blank"), "HARNESS_REQUIRED", 422)
        return records.create(d, pid, body["title"], None)
    prefs = preferences(d)
    project = project_choices.read(d, pid)
    saved = project.get("by_harness", {}).get(h)
    development = bindings.read(d, pid)
    if development:
        bindings.admin()
    if body.get("reuse_blank") or development:
        require(
            h in jobs.providers
            or (
                body.get("reuse_blank")
                and (saved or h == prefs["last_root_harness_id"])
            ),
            "HARNESS_UNAVAILABLE",
            422,
        )
        saved = saved or prefs["harness_preferences"].get(h, {}).get("default")
        if not saved and h == prefs["last_root_harness_id"]:
            saved = prefs.get("last_root_combo")
        if saved:
            combo = saved["model"], saved["effort"]
        elif h in jobs.providers:
            combo = defaults(jobs.providers[h], prefs)
        else:
            combo = None, None
        return records.create(d, pid, body["title"].strip(), h, *combo)
    target = jobs.resolve(h)
    combo = (saved["model"], saved["effort"]) if saved else defaults(target, prefs)
    require(
        target.caps["connection_status"] == "connected"
        and target.caps["auth_status"] == "authenticated",
        "HARNESS_UNAVAILABLE",
        422,
    )
    if combo[0]:
        jobs.check_visible(target, prefs, combo[0])
        target.validate(*combo)
    return records.create(
        d,
        body["project_id"],
        body["title"].strip(),
        h,
        *combo,
    )


def response(d, jobs, kind, target, oid, replayed):
    p = t = None
    if kind in ("create_project", "import_projects", "rename_project", "color_project", "restore_project"):
        p = next(iter(projects(d, "active", target)), None)
    if kind in ("create_tree", "rename_tree", "move_tree"):
        pid = d.value("select project_id from trees where id=?", target)
        t = next(iter(records.summaries(d, pid, jobs.pending, [target])), None)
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


def reorder_projects(d, ids, moved):
    slots = d.rows(
        """select id, position from projects
        where state='active' and id not in (?,?) order by position""",
        *GROUPS,
    )
    current = [slot["id"] for slot in slots]
    require(sorted(current) == sorted(ids), "INVALID_ORDER", 422)
    # Older tabs could submit a complete permutation without a drag target.
    require(moved is not None, "PROJECT_ORDER_MANAGED", 409)
    require(
        moved in current
        and [p for p in ids if p != moved] == [p for p in current if p != moved],
        "INVALID_ORDER",
        422,
    )
    if current == ids:
        return
    # Reuse only the changed visible slots, staging negatives for UNIQUE(position).
    for slot, pid in zip(slots, ids, strict=True):
        if slot["id"] != pid:
            d.update("projects", pid, position=-slot["position"] - 1)
    d.execute("update projects set position=-position-1 where position<0")
    d.catalog_changed([moved])


def execute(
    d,
    jobs,
    key,
    kind,
    target=None,
    body=None,
    revision=None,
    match=None,
    impact=None,
    resolved=None,
):
    snap = records.snapshot(d)
    payload = body.model_dump(exclude_none=kind == "create_project") if body else {}
    if kind in (
        "rename_project", "color_project", "restore_project", "archive_project", "delete_project"
    ):
        require_project(target)
    if kind == "project_order":
        known = {row["id"] for row in d.rows("select id from projects")} - set(GROUPS)
        require(known.issuperset(payload["project_ids"]), "NOT_FOUND", 404)
        if payload["moved_project_id"] is None:
            del payload["moved_project_id"]  # Keep legacy receipt digests stable.
        else:
            require(payload["moved_project_id"] in known, "NOT_FOUND", 404)
    elif kind == "create_tree" and payload["project_id"] != CHATS:
        require_project(payload["project_id"])
        d.one("select id from projects where id=?", payload["project_id"])
    elif kind == "move_tree":
        for key_name in ("source_project_id", "target_project_id"):
            if key_name == "target_project_id" and payload[key_name] in GROUPS:
                continue
            d.one("select id from projects where id=?", payload[key_name])
    if kind == "create_tree":
        payload["contract_version"] = 2
    if kind == "create_tree" and not payload["reuse_blank"]:
        del payload["reuse_blank"]  # Preserve pre-0009 idempotency digests.
    digest = lifecycle.digest(
        [snap["library_id"], kind, target, payload, revision, match, impact]
    )
    old = d.rows("select * from catalog_commands where key=?", key)
    if kind == "move_tree" and not (old and old[0]["payload_hash"] == digest):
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
        case "import_projects":
            if not isinstance(resolved, list):
                raise Fault("DIRECTORY_CHANGED")
            items = payload["imports"]
            pairs = list(zip(items, resolved, strict=True))
            imports.check(d, [(item["import_id"], folder) for item, folder in pairs])
            make_room(d, len(items))
            for index, (item, folder) in enumerate(pairs):
                target = project_title(
                    d, None, item["title"], import_position=len(items) - index - 1
                )
                bindings.save(d, target, folder)
        case "create_project" | "rename_project":
            if payload.get("import_id"):
                imports.check(d, [(payload["import_id"], resolved)])
            target = project_title(d, target, payload["title"])
            if kind == "create_project" and payload.get("working_directory"):
                require(resolved, "DIRECTORY_CHANGED")
                bindings.save(d, target, resolved)
        case "color_project":
            active(d, target)
            color = payload["icon_color"]
            if color == "random":
                color = project_colors.random_color(d)
            else:
                color = color.upper()
            if d.get("projects", target)["icon_color"] != color:
                d.update("projects", target, icon_color=color, updated_at=now())
                d.catalog_changed([target])
        case "project_order":
            reorder_projects(d, payload["project_ids"], payload.get("moved_project_id"))
            target = snap["library_id"]
        case "create_tree":
            target = create_tree(d, jobs, payload)
        case "rename_tree":
            records.rename(d, "trees", target, **payload)
        case "move_tree":
            isolation = move(d, jobs, target, payload, match)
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


def tree_list(d, pid, pending, limit, target=None, *, startup_size=0):
    # A recently used child can belong to any root. Rank lightweight IDs before
    # loading summaries for large groups in the initial directory.
    blank = draft_id(d) if pid == CHATS else None
    page = selected = None
    if startup_size:
        roots = d.rows(
            """select t.id,t.project_id,b.id root_branch_id from trees t
            join branches b on b.tree_id=t.id and b.parent_id is null
            where t.project_id=? and t.state='active' and t.id is not ?
            order by t.position""",
            pid,
            blank,
        )
        if len(roots) > startup_size:
            if limit:
                page = sidebar_activity.page(d, roots, startup_size, None, pending)
                selected = [row["tree_id"] for row in page["rows"]]
            else:
                selected = [root["id"] for root in roots[:startup_size]]
            if blank:
                selected.append(blank)

    trees = records.summaries(d, pid, pending, selected)
    draft = next((t for t in trees if t["id"] == blank), None) if blank else None
    if draft:
        trees.remove(draft)
    if limit > 0 and page is None:
        page = sidebar_activity.page(d, trees, limit, target, pending)
    hints = drafts.roots_with_child_drafts(d, pid) if trees else []
    if selected is not None:
        hints = [tid for tid in hints if tid in selected]
    result = dict(
        **records.snapshot(d),
        project_id=pid,
        trees=trees,
        chat_draft=draft,
        flat=page,
        root_child_draft_tree_ids=hints,
    )
    if startup_size:
        result["partial"] = selected is not None
    return result


def sidebar_nodes(pages):
    for page in pages:
        for tree in page["trees"]:
            yield tree["root"]
        if page["chat_draft"]:
            yield page["chat_draft"]["root"]
        if page["flat"]:
            yield from page["flat"]["branches"]


def initial_sidebar(d, data, hint, pending):
    mode, *opened = hint.split(",")
    if mode not in ("flat", "tree"):
        return
    # Select from this account's active directory, never by direct lookup.
    groups = [
        p["id"]
        for i, p in enumerate(data["projects"])
        if p["id"] in opened or (i == 0 and "first" in opened)
    ][:6]
    if data["has_chats"]:
        groups.append(CHATS)
    data["sidebar"] = []
    for pid in groups:
        size = 10 if pid == CHATS else 6
        data["sidebar"].append(
            tree_list(d, pid, pending, size if mode == "flat" else 0, startup_size=size)
        )


def register(router, jobs, wake, *, branch_sync=True, speech_status=None):
    db = jobs.db

    async def write(key, kind, target, body=None, *conditions):
        async with jobs.gate, db.lock:
            result, isolation = await db.transact(
                execute, jobs, key, kind, target, body, *conditions
            )
            if isolation:
                jobs.isolate(*isolation)
                wake.set()
            if (
                kind == "delete_project"
                and not result["replayed"]
                and getattr(jobs, "development", None)
            ):
                jobs.development.remove(target)
            changed = not (
                kind == "rename_tree"
                and body is not None
                and result["tree"]
                and result["tree"]["revision"] == body.revision
            )
            if result["tree"] and not result["replayed"] and changed:
                jobs.changed(result["tree"]["id"], result["tree"]["revision"])
            if result["root_branch"]:
                records.add_sidebar_models([result["root_branch"]], jobs.providers)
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
        request: Request,
        response: Response,
        state: Literal["active", "archived"] = "active",
        x_curio_sidebar: Annotated[str | None, Header(max_length=512)] = None,
    ):
        def read(d):
            data = listing(d, state)
            if state == "active" and x_curio_sidebar:
                initial_sidebar(d, data, x_curio_sidebar, jobs.pending)
            if (
                state == "active"
                and speech_status
                and request.scope["curio.principal"].site.entry == "local"
            ):
                prefs = preferences(d)
                enabled = prefs["voice_input"]
                status = speech_status().state
                data["voice"] = {
                    "settings_revision": prefs["settings_revision"],
                    "ready": status == "ready",
                    "enabled": status == "ready" and enabled is not False,
                    "downloading": status == "downloading",
                }
            return data

        data = await db.read(read)
        if data.get("sidebar"):
            records.add_sidebar_models(sidebar_nodes(data["sidebar"]), jobs.providers)
        if hub := getattr(jobs, "development", None):
            terminals = {t.project_id for t in hub.terminals.values()}
            for project in data["projects"]:
                if project["id"] in terminals:
                    project["has_terminals"] = True
        if branch_sync and state == "active":
            response.headers["X-Curio-Branch-Sync"] = "1"
        return data

    @router.get("/trees", response_model=c.Trees)
    async def get_trees(
        project_id: str, flat_limit: int = 0, flat_target: str | None = None
    ):
        def read(d):
            if project_id != CHATS:
                require_project(project_id)
                active(d, project_id)
            return tree_list(d, project_id, jobs.pending, flat_limit, flat_target)

        page = await db.read(read)
        records.add_sidebar_models(sidebar_nodes([page]), jobs.providers)
        return page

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
        return await db.read(
            lifecycle.impact, action, id, getattr(jobs, "development", None)
        )

    @router.get("/projects/{id}/impact", response_model=c.Impact)
    async def project_impact(
        id: str, action: Literal["archive_project", "delete_project"]
    ):
        return await db.read(
            lifecycle.impact, action, id, getattr(jobs, "development", None)
        )

    @router.post("/projects", status_code=201, response_model=c.CatalogResult)
    async def add_project(body: c.NewProject | c.ImportProjects, key: Key, revision: Revision):
        directory = None
        batch = isinstance(body, c.ImportProjects)
        if batch or body.working_directory or body.import_id:
            bindings.admin()
            if not await db.read(
                lambda d: d.value("select 1 from catalog_commands where key=?", key)
            ):
                if batch:
                    directory = await imports.resolve_batch(body.imports)
                else:
                    directory = await bindings.resolve(body.working_directory)
        kind = "import_projects" if batch else "create_project"
        return await write(key, kind, None, body, revision, None, None, directory)

    @router.put("/projects/order", response_model=c.CatalogResult)
    async def project_order(body: c.ProjectOrder, key: Key, revision: Revision):
        return await write(key, "project_order", None, body, revision)

    @router.patch("/projects/{id}", response_model=c.CatalogResult)
    async def update_project(
        id: str, body: c.ProjectTitle | c.ProjectColor, key: Key, revision: Revision
    ):
        kind = "color_project" if isinstance(body, c.ProjectColor) else "rename_project"
        return await write(key, kind, id, body, revision)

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
