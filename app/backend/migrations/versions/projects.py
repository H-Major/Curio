"""Group existing trees in place, without rebuilding the cascade parent."""

import hashlib

from alembic import op

from db import now, uid

revision = "0008"
down_revision = "0007"


def upgrade():
    sql = op.get_bind().exec_driver_sql

    def fingerprint():
        digest = hashlib.sha256()
        for table in (
            "trees",
            "branches",
            "messages",
            "message_versions",
            "anchors",
            "runs",
            "sessions",
            "requests",
            "drafts",
            "draft_uploads",
            "attachment_blobs",
            "attachments",
            "draft_focus",
            "question_focus",
            "question_attachments",
        ):
            columns = {
                "trees": "id,revision,created_at,updated_at",
                "branches": "id,tree_id,parent_id,active_tip_id,harness_id,next_model,next_effort,preference_revision",
                "message_versions": "id,message_id,ordinal",
                "runs": "id,branch_id,question_version_id,answer_version_id",
                "drafts": "id,branch_id,anchor_version_id",
            }.get(table, "*")
            digest.update(table.encode())
            for row in sql(f"select {columns} from {table} order by rowid"):
                digest.update(repr(tuple(row)).encode())
        return digest.digest()

    before = fingerprint()
    pid, ts = uid(), now()
    sql(
        """create table catalog_state(id integer primary key check(id=1),library_id text not null,catalog_revision integer not null check(catalog_revision>=1))"""
    )
    sql("insert into catalog_state values(1,?,1)", (uid(),))
    sql("""create table projects(id text primary key not null,title text not null,title_key text unique not null,
        position integer unique not null,state text not null default 'active' check(state in ('active','archived','pending_delete')),
        archived_at text,created_at text not null,updated_at text not null,check ((state='active')=(archived_at is null)))""")
    sql("create index project_list on projects(state,position)")
    sql(
        "insert into projects values(?,'默认项目','默认项目',0,'active',null,?,?)",
        (pid, ts, ts),
    )
    sql(
        "alter table trees add column project_id text references projects(id) on delete restrict"
    )
    sql("alter table trees add column position integer")
    sql(
        "alter table trees add column state text not null default 'active' check(state in ('active','pending_delete'))"
    )
    sql(
        """with ranked as materialized (select id,row_number() over(order by updated_at desc,id)-1 pos from trees)
           update trees set project_id=?,position=(select pos from ranked where ranked.id=trees.id)""",
        (pid,),
    )
    sql("create unique index tree_position on trees(project_id,position)")
    sql("create index tree_list on trees(project_id,state,position)")
    for action in ("insert", "update"):
        sql(f"""create trigger tree_owner_{action} before {action} on trees
            when new.project_id is null or new.position is null
            begin select raise(abort,'tree requires project and position'); end""")
    sql("""create table tree_legacy_titles(tree_id text primary key not null references trees(id) on delete cascade,
        tree_title text not null,root_title text not null)""")
    sql("""insert into tree_legacy_titles select t.id,t.title,b.title from trees t
        join branches b on b.tree_id=t.id and b.parent_id is null""")
    sql(
        "update branches set title=(select title from trees where trees.id=tree_id) where parent_id is null"
    )
    sql("""create table catalog_operations(id text primary key not null,
        kind text not null check(kind in ('archive_project','delete_project','delete_tree')),
        target_id text not null,project_id text not null,original_position integer not null,
        state text not null check(state in ('open','undone','expired','superseded','finalized')),
        created_at text not null,expires_at text not null,attempts integer not null default 0,next_retry_at text,last_error_code text)""")
    sql("create index operation_due on catalog_operations(state,expires_at)")
    sql("create index operation_retry on catalog_operations(state,next_retry_at)")
    sql(
        "create unique index open_tree on catalog_operations(target_id) where state='open' and kind='delete_tree'"
    )
    sql(
        "create unique index open_project on catalog_operations(project_id) where state='open' and kind!='delete_tree'"
    )
    sql("""create table catalog_commands(key text primary key not null,payload_hash text not null,kind text not null,
        target_id text not null,result_revision integer not null,created_at text not null,operation_id text)""")
    if (
        before != fingerprint()
        or sql("pragma integrity_check").scalar() != "ok"
        or sql("pragma foreign_key_check").first()
        or sql("""select 1 from trees t left join tree_legacy_titles l on t.id=l.tree_id
        where l.tree_id is null or t.project_id is null or t.position is null""").first()
        or sql("""with recursive visited(id) as (select id from branches where parent_id is null
              union select b.id from branches b join visited v on b.parent_id=v.id)
              select id from branches except select id from visited""").first()
        or sql("""select 1 from messages m join message_versions v on v.id=m.predecessor_version_id
              join messages p on p.id=v.message_id where p.branch_id!=m.branch_id""").first()
        or sql("""select 1 from anchors a join branches b on b.id=a.child_branch_id join message_versions v on v.id=a.message_version_id
              join messages m on m.id=v.message_id where m.branch_id!=b.parent_id""").first()
    ):
        raise RuntimeError(
            "Invalid learning data. Migration aborted. Check the pre-migration snapshot."
        )


def downgrade():
    raise RuntimeError("Restore a verified pre-migration backup instead.")
