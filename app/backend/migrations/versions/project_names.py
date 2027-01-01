"""Identify projects by ID only, including archived projects and chat groups."""

from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    if sql("PRAGMA foreign_keys").scalar():
        raise RuntimeError("0025 requires the isolated migration connection")

    # SQLite cannot drop the inline UNIQUE constraint on title_key in place.
    sql("""CREATE TABLE projects_new(
        id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL,
        position INTEGER UNIQUE NOT NULL,
        state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','archived','pending_delete')),
        archived_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        icon_color TEXT CHECK(icon_color IS NULL OR icon_color GLOB '#[0-9A-F][0-9A-F][0-9A-F][0-9A-F][0-9A-F][0-9A-F]'),
        CHECK ((state='active')=(archived_at IS NULL)))""")
    columns = "rowid,id,title,position,state,archived_at,created_at,updated_at,icon_color"
    sql(f"INSERT INTO projects_new({columns}) SELECT {columns} FROM projects")
    sql("DROP TABLE projects")
    sql("ALTER TABLE projects_new RENAME TO projects")
    sql("CREATE INDEX project_list ON projects(state,position)")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")
