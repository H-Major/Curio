"""Rebuildable per-tree recency in the private workspace, independent of tree order."""

import json

from chat_groups import CHATS
from db import now

PREFIX = "sidebar.activity."


def _read(raw):
    try:
        data = json.loads(raw) if raw else {}
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)}


def _write(d, tree, entries):
    d.execute(
        "insert or replace into settings(key,value_json) values(?,?)",
        PREFIX + tree,
        json.dumps(entries),
    )


def record_use(d, project, tree, stamp):
    # Independent of local position. Reusing the first item can promote it
    # across machines without invalidating catalog write preconditions.
    key = "tree" if project == CHATS else "project"
    target = tree if project == CHATS else project
    d.execute(
        "insert or replace into settings(key,value_json) values(?,json_quote(?))",
        f"sidebar.used.{key}.{target}",
        stamp,
    )


def touch(d, tree, item, *, replace=None, admitted_at=None, tree_updated=None):
    """Only a change of leading row needs a directory notification."""
    entries = _read(
        d.value("select value_json from settings where key=?", PREFIX + tree)
    )
    previous = max(entries, key=entries.get, default=None)
    # A move can put a tree first without making any of its flat rows first.
    unchanged = previous == item and (not tree_updated or entries[item] >= tree_updated)
    if replace:
        entries.pop(replace, None)
    # A slow child preparation must not outrank a later user action.
    entries[item] = admitted_at or now()
    _write(d, tree, entries)
    return not unchanged


def keep_legacy_use(d, row):
    """Freeze an older draft's prior time before an options-only save."""
    branch = row["branch_id"]
    tree = d.value("select tree_id from branches where id=?", branch)
    entries = _read(
        d.value("select value_json from settings where key=?", PREFIX + tree)
    )
    item = row["id"] if row["kind"] == "child" else branch
    if item in entries:
        return
    stamp = row["updated_at"]
    if item == branch:
        run = d.value("select max(created_at) from runs where branch_id=?", branch)
        stamp = max(stamp, run or "")
    entries[item] = stamp
    _write(d, tree, entries)


def forget_draft(d, tree, draft):
    entries = _read(
        d.value("select value_json from settings where key=?", PREFIX + tree)
    )
    if entries.pop(draft, None) is not None:
        _write(d, tree, entries)


def prune(d, tree):
    entries = _read(
        d.value("select value_json from settings where key=?", PREFIX + tree)
    )
    if not entries:
        return
    live = d.rows(
        """select id from branches where tree_id=?
           union all select d.id from drafts d join branches b on b.id=d.branch_id
           where b.tree_id=? and d.kind='child'""",
        tree,
        tree,
    )
    _write(d, tree, {r["id"]: entries[r["id"]] for r in live if r["id"] in entries})


def page(d, trees, limit, target, pending):
    """Rank all eligible IDs before fetching the visible non-root summaries."""
    import drafts
    import records

    if not trees:
        return {"total": 0, "rows": [], "branches": []}
    ids = json.dumps([t["id"] for t in trees])
    activity = {}
    for row in d.rows(
        "select value_json from settings where key in (select ? || value from json_each(?))",
        PREFIX,
        ids,
    ):
        activity.update(_read(row["value_json"]))
    # Older workspaces and restored backups have no derived index. Runs belong
    # to the actual destination, including the first run on a child.
    items = {}
    for row in d.rows(
        """select b.id,b.tree_id,coalesce(
             (select max(created_at) from runs where branch_id=b.id), b.created_at
           ) used from branches b where tree_id in (select value from json_each(?))""",
        ids,
    ):
        bid = row["id"]
        items[bid] = (row["tree_id"], bid, None, activity.get(bid, row["used"]))
    for row in d.rows(
        f"""select d.id,d.branch_id,d.kind,d.updated_at from drafts d
            join branches b on b.id=d.branch_id
            where b.tree_id in (select value from json_each(?)) and {drafts.VISIBLE_CONTENT}""",
        ids,
        drafts.WHITESPACE,
    ):
        bid = row["branch_id"]
        tid, _, _, used = items[bid]
        if row["kind"] == "child":
            did = row["id"]
            items[did] = (tid, bid, did, activity.get(did, row["updated_at"]))
        elif bid not in activity:
            items[bid] = (tid, bid, None, max(used, row["updated_at"]))
    order = sorted(items, key=lambda key: (items[key][3], key), reverse=True)
    if target in items:
        size = 10 if trees[0]["project_id"] == CHATS else 6
        limit = max(limit, (order.index(target) // size + 1) * size)
    rows = [
        {"tree_id": tid, "branch_id": bid, "draft_id": did, "used_at": stamp}
        for tid, bid, did, stamp in (items[k] for k in order[:limit])
    ]
    roots = {t["root_branch_id"] for t in trees}
    children = [
        r["branch_id"]
        for r in rows
        if not r["draft_id"] and r["branch_id"] not in roots
    ]
    branches = (
        records.nodes_for(
            d, "b.id in (select value from json_each(?))", pending, json.dumps(children)
        )
        if children
        else []
    )
    return {"rows": rows, "branches": branches, "total": len(order)}
