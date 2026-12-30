"""Assign persistent colors to user projects, leaving chat groups uncolored."""

from alembic import op

from project_colors import colors_0020

revision = "0020"
down_revision = "0019"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    sql(
        "ALTER TABLE projects ADD COLUMN icon_color TEXT "
        "CHECK(icon_color IS NULL OR icon_color GLOB '#" + "[0-9A-F]" * 6 + "')"
    )
    colors = colors_0020(sql("SELECT id FROM projects ORDER BY position").scalars())
    if colors:
        sql(
            "UPDATE projects SET icon_color=? WHERE id=?",
            [(v, k) for k, v in colors.items()],
        )


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")
