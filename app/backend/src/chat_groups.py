"""Non-project conversation groups in a personal library.

Trees require a non-null owner. Reserve two non-UUID keys for these groups
and keep them out of every user project operation, including project export.
"""

from db import now, require

CHATS = "chats"
ARCHIVED_CHATS = "archived-chats"
GROUPS = (CHATS, ARCHIVED_CHATS)


def require_project(pid):
    require(pid not in GROUPS, "NOT_FOUND", 404)


def ensure_group(d, pid):
    """Create only on a successful write, in the tree's transaction."""
    assert pid in GROUPS
    if d.value("select 1 from projects where id=?", pid):
        return
    archived = pid == ARCHIVED_CHATS
    ts = now()
    d.insert(
        "projects",
        id=pid,
        title="已归档聊天" if archived else "聊天",
        # User keys are case-folded, so this never reserves a display name.
        title_key="CURIO:" + pid,
        position=d.value("select count(*) from projects"),
        state="archived" if archived else "active",
        archived_at=ts if archived else None,
        created_at=ts,
        updated_at=ts,
    )


def draft_id(d):
    # A title, failed submission or attachment does not make a chat visible.
    return d.value(
        """select t.id from trees t join branches b on b.tree_id=t.id
           where t.project_id=? and t.state='active' and b.parent_id is null
           and not exists (select 1 from messages where branch_id=b.id)
           order by t.position limit 1""",
        CHATS,
    )


def archived_chats(d):
    return d.rows(
        """select id,title,revision from trees
           where project_id=? and state='active' order by position""",
        ARCHIVED_CHATS,
    )
