"""Seed conversation order from existing user actions, once per database."""

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    # Request admission belongs to the user. Answer completion, title generation
    # and general tree updates can all occur much later.
    whitespace = "\t\n\v\f\r \xa0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
        chr(cp) for cp in range(0x2000, 0x200B)
    )
    sql(
        """with activity(tree_id, used_at) as (
            select id, created_at from trees
            union all
            select b.tree_id, r.created_at from requests r join branches b on b.id=r.parent_id
            union all
            select b.tree_id, d.updated_at from drafts d join branches b on b.id=d.branch_id
            where trim(d.question, ?) <> ''
                or exists (select 1 from draft_uploads where draft_id=d.id)
                or exists (select 1 from draft_focus where draft_id=d.id)
        ), ranked as materialized (
            select t.id, t.project_id, t.position,
                row_number() over (partition by t.project_id order by t.position) as slot,
                row_number() over (
                    partition by t.project_id order by max(a.used_at) desc, t.position
                ) as desired
            from trees t join activity a on a.tree_id=t.id
            where t.state='active' group by t.id
        )
        update trees set position=-dest.position-1 from ranked src join ranked dest
            on src.project_id=dest.project_id and src.desired=dest.slot
        where trees.id=src.id and src.slot<>src.desired""",
        (whitespace,),
    )
    if sql("select changes()").scalar():
        sql("update trees set position=-position-1 where position<0")
        sql("update catalog_state set catalog_revision=catalog_revision+1")


def downgrade():
    # Position already has the same meaning in 0011. Retain the current order.
    pass
