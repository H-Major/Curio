"""Instance-scoped sandbox acceptance. No initial grants or secrets."""

from uuid import uuid4

from alembic import op

revision = "s0004"
down_revision = "s0003"


def upgrade():
    sql = op.get_bind().exec_driver_sql
    sql("""CREATE TABLE hq_instance (
        id INTEGER PRIMARY KEY CHECK(id=1), instance_uuid TEXT NOT NULL UNIQUE,
        issuer TEXT, generation INTEGER, state TEXT NOT NULL DEFAULT 'missing',
        operation_id TEXT, updated_at REAL) STRICT""")
    sql("INSERT INTO hq_instance(id,instance_uuid) VALUES(1,?)", (str(uuid4()),))
    sql("""CREATE TABLE hq_requests (
        actor_id TEXT, request_id TEXT, target TEXT NOT NULL, body_digest TEXT NOT NULL,
        kind TEXT NOT NULL, resource_id TEXT NOT NULL, status INTEGER NOT NULL,
        created_at REAL NOT NULL, PRIMARY KEY(actor_id,request_id)) STRICT""")
    sql("""CREATE TABLE hq_jobs (
        id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, session_id TEXT NOT NULL,
        entry TEXT NOT NULL, site_digest TEXT NOT NULL, state TEXT NOT NULL,
        revision INTEGER NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL) STRICT""")
    sql("CREATE INDEX hq_recent ON hq_jobs(created_at,id)")
    sql("""CREATE TABLE hq_items (
        id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES hq_jobs,
        harness_id TEXT NOT NULL, stage TEXT NOT NULL, work_key TEXT NOT NULL,
        candidate_ref TEXT, execution_id TEXT, progress INTEGER NOT NULL DEFAULT 0,
        reason TEXT, report_id TEXT, UNIQUE(job_id,harness_id)) STRICT""")
    sql("CREATE INDEX hq_work ON hq_items(work_key,stage)")
    sql("""CREATE TABLE hq_reports (
        id TEXT PRIMARY KEY, item_id TEXT NOT NULL UNIQUE REFERENCES hq_items,
        execution_id TEXT NOT NULL, evidence_id TEXT NOT NULL UNIQUE,
        receipt TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL) STRICT""")
    sql("CREATE INDEX hq_match ON hq_reports(execution_id,expires_at)")
    sql("""CREATE TABLE hq_previews (
        id TEXT PRIMARY KEY, actor_id TEXT NOT NULL, session_id TEXT NOT NULL, entry TEXT NOT NULL,
        site_digest TEXT NOT NULL, policy_revision INTEGER NOT NULL, payload TEXT NOT NULL,
        digest TEXT NOT NULL, expires_at REAL NOT NULL, consumed_at REAL) STRICT""")
    sql("""CREATE TABLE hq_publications (
        id TEXT PRIMARY KEY, preview_id TEXT NOT NULL UNIQUE REFERENCES hq_previews,
        scope TEXT NOT NULL CHECK(scope IN ('instance','project')), action TEXT NOT NULL,
        state TEXT NOT NULL, actor_id TEXT NOT NULL, base_revision INTEGER NOT NULL,
        revision INTEGER, digest TEXT, reason TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL) STRICT""")
    sql("""CREATE UNIQUE INDEX hq_signing ON hq_publications(scope)
           WHERE scope='instance' AND state IN ('pending','signing','committed','reconciling')""")
    sql("""CREATE TABLE hq_publication_items (
        publication_id TEXT REFERENCES hq_publications, harness_id TEXT, execution_id TEXT NOT NULL,
        evidence_id TEXT, state TEXT NOT NULL, reason TEXT, application_id TEXT UNIQUE,
        payload_digest TEXT, credential_ref TEXT, sequence INTEGER, revision INTEGER,
        PRIMARY KEY(publication_id,harness_id)) STRICT""")
    sql("""CREATE TABLE hq_snapshots (
        scope TEXT, revision INTEGER CHECK(revision>0), digest TEXT NOT NULL UNIQUE,
        payload TEXT NOT NULL, PRIMARY KEY(scope,revision)) STRICT""")
    sql("""CREATE TABLE hq_heads (
        scope TEXT PRIMARY KEY, revision INTEGER NOT NULL, updated_at REAL NOT NULL,
        FOREIGN KEY(scope,revision) REFERENCES hq_snapshots) STRICT""")
    sql("""CREATE TABLE hq_holds (
        harness_id TEXT PRIMARY KEY, execution_id TEXT NOT NULL, reason TEXT NOT NULL,
        revision INTEGER NOT NULL, created_at REAL NOT NULL) STRICT""")


def downgrade():
    raise RuntimeError("Restore a matching offline site backup to roll back.")
