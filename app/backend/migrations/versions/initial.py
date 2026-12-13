from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    for statement in [
        "\nCREATE TABLE trees(id TEXT PRIMARY KEY NOT NULL,title TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)",
        "\nCREATE TABLE branches(id TEXT PRIMARY KEY NOT NULL,tree_id TEXT NOT NULL REFERENCES trees ON DELETE CASCADE,parent_id TEXT,title TEXT NOT NULL,summary TEXT NOT NULL DEFAULT '',anchor_required TEXT GENERATED ALWAYS AS (CASE WHEN parent_id IS NOT NULL THEN id END) VIRTUAL REFERENCES anchors(child_branch_id) DEFERRABLE INITIALLY DEFERRED,active_tip_id TEXT REFERENCES message_versions ON DELETE SET NULL,depth INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,UNIQUE(tree_id,id),FOREIGN KEY(tree_id,parent_id) REFERENCES branches(tree_id,id) ON DELETE CASCADE,CHECK(parent_id IS NULL OR parent_id<>id))",
        "\nCREATE UNIQUE INDEX root ON branches(tree_id) WHERE parent_id IS NULL",
        "\nCREATE INDEX children ON branches(tree_id,parent_id)",
        "\nCREATE TABLE messages(id TEXT PRIMARY KEY NOT NULL,branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,role TEXT NOT NULL CHECK(role IN ('user','assistant')),predecessor_version_id TEXT REFERENCES message_versions DEFERRABLE INITIALLY DEFERRED,created_at TEXT NOT NULL)",
        "\nCREATE INDEX successors ON messages(predecessor_version_id)",
        "\nCREATE INDEX history ON messages(branch_id)",
        "\nCREATE UNIQUE INDEX answer ON messages(predecessor_version_id) WHERE role='assistant'",
        "\nCREATE TABLE message_versions(id TEXT PRIMARY KEY NOT NULL,message_id TEXT NOT NULL REFERENCES messages ON DELETE CASCADE,ordinal INTEGER NOT NULL,body TEXT NOT NULL,normalized_text TEXT NOT NULL,normalization_version INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL,UNIQUE(message_id,ordinal))",
        "\nCREATE TABLE anchors(child_branch_id TEXT PRIMARY KEY NOT NULL REFERENCES branches ON DELETE CASCADE,id TEXT NOT NULL UNIQUE,message_version_id TEXT NOT NULL REFERENCES message_versions DEFERRABLE INITIALLY DEFERRED,start_offset INTEGER NOT NULL,end_offset INTEGER NOT NULL,exact_text TEXT NOT NULL,prefix TEXT NOT NULL,suffix TEXT NOT NULL,normalization_version INTEGER NOT NULL,created_at TEXT NOT NULL,CHECK(start_offset>=0 AND end_offset>start_offset))",
        "\nCREATE INDEX refs ON anchors(message_version_id)",
        "\nCREATE TABLE runs(id TEXT PRIMARY KEY NOT NULL,branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,question_version_id TEXT NOT NULL REFERENCES message_versions ON DELETE CASCADE,answer_version_id TEXT UNIQUE REFERENCES message_versions ON DELETE CASCADE,planned_id TEXT UNIQUE NOT NULL,message_id TEXT NOT NULL REFERENCES messages ON DELETE CASCADE,previous_tip TEXT REFERENCES message_versions,target TEXT REFERENCES message_versions,status TEXT NOT NULL,cancelled_by_user INTEGER NOT NULL DEFAULT 0,model TEXT,effort TEXT,search_enabled INTEGER NOT NULL,seq INTEGER NOT NULL DEFAULT 0,partial_text TEXT NOT NULL DEFAULT '',error_code TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)",
        "\nCREATE UNIQUE INDEX one_run ON runs(branch_id) WHERE status IN ('queued','running','cancelling')",
        "\nCREATE INDEX attempts ON runs(question_version_id)",
        "\nCREATE INDEX recent ON runs(branch_id,created_at)",
        "\nCREATE TABLE sessions(id TEXT PRIMARY KEY NOT NULL,branch_id TEXT NOT NULL REFERENCES branches ON DELETE CASCADE,provider_session_id TEXT NOT NULL,path_tip_id TEXT REFERENCES message_versions ON DELETE CASCADE,state TEXT NOT NULL,generation INTEGER NOT NULL,search_enabled INTEGER NOT NULL,created_at TEXT NOT NULL)",
        "\nCREATE UNIQUE INDEX one_session ON sessions(branch_id) WHERE state='active'",
        "\nCREATE TABLE requests(id TEXT PRIMARY KEY NOT NULL,key TEXT NOT NULL UNIQUE,operation TEXT NOT NULL,payload_hash TEXT NOT NULL,state TEXT NOT NULL,result_id TEXT REFERENCES runs ON DELETE CASCADE,parent_id TEXT REFERENCES branches ON DELETE CASCADE,error_code TEXT,revision INTEGER,created_at TEXT NOT NULL)",
        "\nCREATE TABLE settings(key TEXT PRIMARY KEY NOT NULL,value_json TEXT NOT NULL)\n",
    ]:
        op.execute(statement)
    op.execute("""CREATE TRIGGER predecessor BEFORE INSERT ON messages WHEN
    (NEW.predecessor_version_id IS NULL AND NEW.role!='user') OR
    (NEW.predecessor_version_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM message_versions v JOIN messages m ON m.id=v.message_id WHERE v.id=NEW.predecessor_version_id AND m.branch_id=NEW.branch_id AND m.role<>NEW.role))
    BEGIN SELECT RAISE(ABORT,'invalid predecessor'); END""")
    op.execute("""CREATE TRIGGER valid_anchor BEFORE INSERT ON anchors WHEN NOT EXISTS (
        SELECT 1 FROM branches b JOIN messages m ON m.branch_id=b.parent_id
        JOIN message_versions v ON v.message_id=m.id
        WHERE b.id=NEW.child_branch_id AND v.id=NEW.message_version_id AND m.role='assistant'
        AND v.normalization_version=NEW.normalization_version
        AND NEW.end_offset<=length(v.normalized_text)
        AND substr(v.normalized_text,NEW.start_offset+1,NEW.end_offset-NEW.start_offset)=NEW.exact_text)
        BEGIN SELECT RAISE(ABORT,'invalid anchor'); END""")
    op.execute("""CREATE TRIGGER valid_tip BEFORE UPDATE OF active_tip_id ON branches
        WHEN NEW.active_tip_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM messages m JOIN message_versions v ON v.message_id=m.id
        WHERE v.id=NEW.active_tip_id AND m.role='assistant' AND m.branch_id=NEW.id)
        BEGIN SELECT RAISE(ABORT,'invalid tip'); END""")
    for table, cols in [
        ("branches", "parent_id,tree_id"),
        ("messages", "predecessor_version_id,branch_id,role"),
        (
            "message_versions",
            "body,normalized_text,message_id,ordinal,normalization_version",
        ),
    ]:
        op.execute(
            f"CREATE TRIGGER immutable_{table} BEFORE UPDATE OF {cols} ON {table} BEGIN SELECT RAISE(ABORT,'immutable'); END"
        )


def downgrade():
    op.execute("DELETE FROM trees")
    for name in [
        "settings",
        "requests",
        "sessions",
        "runs",
        "branches",
        "anchors",
        "messages",
        "message_versions",
        "trees",
    ]:
        op.drop_table(name)
