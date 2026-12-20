"""MU-06/10. Two cutover decisions on disposable, stopped instances only."""

import asyncio
import errno
import json
import sqlite3
import threading
from contextlib import closing

import pytest
from account_client import API, application, bootstrap, browser, call, login
from cutover_copy import duplicate, inspect_db, legacy_probe, manifest, receipt
from legacy_workspace import BLOB, SECRET_MARKER, legacy_id, make_legacy
from test_account_workspaces import portal, start, upgrade
from test_identity_api import ADMIN, ok

from db import uid
from identity.security import token
from identity.storage import StorageError, SystemStore
from owned_library import verify_owner
from personal_credentials import Vault
from workspaces import paths
from workspaces.provision import REPORT, SOURCE, Install


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(
        "CURIOTREE_VAULT_KEY_FILE", str(tmp_path / "keys" / "master.json")
    )
    old = tmp_path / "single"
    path = make_legacy(old)
    # A closed last writer with a committed page not yet in the database file.
    before = path.read_bytes()
    with closing(sqlite3.connect(path)) as db:
        db.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute(
            "UPDATE drafts SET question=? WHERE id=?",
            ("停写前最后一笔", legacy_id("draft")),
        )
        db.commit()
    assert path.read_bytes() == before
    assert (old / (SOURCE + "-wal")).stat().st_size > 0
    expected = manifest(old)
    offline = duplicate(old, tmp_path / "offline", expected)
    with inspect_db(offline / SOURCE) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchall() == [
            ("0012",)
        ]
        assert db.execute(
            "SELECT question FROM drafts WHERE id=?", (legacy_id("draft"),)
        ).fetchone() == ("停写前最后一笔",)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM drafts")
        baseline = receipt(db)
    assert manifest(offline) == expected
    yield offline, expected, baseline
    assert manifest(offline) == manifest(old) == expected


def guarded(app, client, root):
    with pytest.raises(StorageError, match="占用"):
        SystemStore(root, upgrade_legacy=True).open()
    assert client.get(API + "/projects").status_code == 401
    remote = browser(app, "public", base="https://legacy.invalid")
    try:
        assert remote.get(API + "/auth/session").status_code == 403
        assert remote.get(API + "/projects").status_code == 403
    finally:
        remote.close()


async def join_install(app):
    # A 202 can mean either background work or a recorded failure. Join
    # the accepted attempt before examining its durable result.
    await asyncio.gather(*list(app.state.workspaces.tasks.values()))


def test_rollback_before_writes_preserves_fault_and_restores_complete_set(
    frozen, tmp_path, monkeypatch
):
    offline, expected, baseline = frozen
    root = duplicate(offline, tmp_path / "state", expected)
    with pytest.raises(StorageError, match="明确启用升级"):
        SystemStore(root).open()
    codes = []
    app = upgrade(tmp_path, codes)
    attempted = threading.Event()

    def full(self, reference):
        attempted.set()
        raise OSError(errno.ENOSPC, "synthetic disk full before publication")

    monkeypatch.setattr(Install, "publish", full)
    with browser(app) as client:
        guarded(app, client, root)
        assert ok(start(client, codes[0], token()), 202) == {"state": "provisioning"}
        guarded(app, client, root)
        assert not bootstrap(client)["setup_required"]
        db = app.state.identity.db
        assert not db.execute("SELECT 1 FROM web_sessions").fetchone()
        assert not db.execute("SELECT 1 FROM users WHERE state='active'").fetchone()
        portal(client, join_install, app)
        assert attempted.is_set()
        guarded(app, client, root)
        row = db.execute("SELECT stage,error_code FROM maintenance_jobs").fetchone()
        assert tuple(row) == ("verified", "STORAGE_LIMIT")
        assert not db.execute("SELECT 1 FROM web_sessions").fetchone()
        assert not db.execute("SELECT 1 FROM users WHERE state='active'").fetchone()

    # Preserve the complete failed upgrade for diagnosis. The old software
    # receives only a separate, verified copy, never the staged account DB.
    assert not app.state.ready
    fault = tmp_path / "failed-upgrade"
    root.rename(fault)
    evidence = manifest(fault)
    assert ".identity.lock" in evidence and "system.sqlite3" in evidence
    broken = duplicate(offline, tmp_path / "incomplete", expected)
    (broken / (SOURCE + "-wal")).unlink()
    with pytest.raises(AssertionError):
        duplicate(broken, root, expected)
    assert not root.exists()
    restored = duplicate(offline, root, expected)
    assert not (restored / ".identity.lock").exists()
    with inspect_db(restored / SOURCE) as db:
        assert receipt(db) == baseline
    legacy_probe(offline, restored / SOURCE, reject=False)
    assert manifest(fault) == evidence and manifest(restored) == expected


def enroll(app, client, code, password):
    response = start(client, code, password)
    if response.status_code == 202:
        assert ok(response, 202) == {"state": "provisioning"}
        portal(client, join_install, app)
    else:
        assert ok(response, 201)["state"] == "active"
    admin = login(client, ADMIN, password)
    assert not admin["user_access_enabled"]
    assert not ok(call(client, admin, "GET", "/admin/network"))["public_access_enabled"]
    return admin


def compare_legacy(home, baseline):
    data = json.loads((home / REPORT).read_bytes())
    assert data["database"]["source_version"] == "0012"
    assert data["database"]["schema_version"] == "0013"
    assert data["backups"]["count"] == 12
    assert data["attachments"] == {"count": 1, "missing": [legacy_id("missing")]}
    assert (
        home / "attachments" / "objects" / legacy_id("available")
    ).read_bytes() == BLOB
    with inspect_db(home / SOURCE) as db:
        after = receipt(db)
        assert after.keys() == baseline.keys()
        for table in baseline:
            if table not in ("alembic_version", "settings"):
                assert after[table][:2] == baseline[table][:2], table
            if table in (
                "projects",
                "trees",
                "branches",
                "anchors",
                "messages",
                "message_versions",
                "attachments",
            ):
                assert after[table] == baseline[table], table
        assert db.execute(
            "SELECT question FROM drafts WHERE id=?", (legacy_id("draft"),)
        ).fetchone() == ("停写前最后一笔",)
        assert db.execute(
            "SELECT partial_text,status FROM runs WHERE id=?", (legacy_id("run"),)
        ).fetchone() == ("未写完的回答", "interrupted")
    assert not any(
        SECRET_MARKER.encode() in p.read_bytes() for p in paths.contents(home)
    )


def create_project(client, admin, title):
    catalog = ok(call(client, admin, "GET", "/projects"))
    ok(
        call(
            client,
            admin,
            "POST",
            "/projects",
            {"title": title},
            **{
                "x-library-id": catalog["library_id"],
                "x-catalog-revision": str(catalog["catalog_revision"]),
                "idempotency-key": uid(),
            },
        ),
        201,
    )
    current = ok(call(client, admin, "GET", "/projects"))
    assert current["catalog_revision"] > catalog["catalog_revision"]
    assert title in {row["title"] for row in current["projects"]}
    return current


def save_file(client, view, current):
    project = next(
        row["id"] for row in current["projects"] if row["title"] == "切换后新建"
    )
    headers = {"x-library-id": current["library_id"]}
    tree = ok(
        call(
            client,
            view,
            "POST",
            "/trees",
            {"project_id": project, "title": "新工作区", "harness_id": "fake"},
            **(
                headers
                | {
                    "idempotency-key": uid(),
                    "x-catalog-revision": str(current["catalog_revision"]),
                }
            ),
        ),
        201,
    )
    branch = tree["root_branch"]["id"]
    draft = ok(
        call(
            client,
            view,
            "POST",
            f"/branches/{branch}/drafts",
            {"kind": "question"},
            **headers,
        ),
        201,
    )["draft_id"]
    upload = f"/drafts/{draft}/uploads/{uid()}"
    content = "切换后新资料".encode()
    ok(
        call(
            client,
            view,
            "PUT",
            upload,
            {"name": "新资料.txt", "size_bytes": len(content)},
            **headers,
        ),
        201,
    )
    attachment = ok(
        client.put(
            API + upload + "/content",
            content=content,
            headers=headers
            | {
                "content-type": "application/octet-stream",
                "origin": str(client.base_url).rstrip("/"),
                "x-session-id": view["session"]["id"],
                "x-csrf-token": view["csrf_token"],
            },
        )
    )["attachment"]["attachment_id"]
    backup = ok(call(client, view, "POST", "/backups", **headers))
    url = f"/branches/{branch}/attachments/{attachment}/content?draft_id={draft}"
    return url, content, backup["id"]


def test_forward_only_after_account_write(frozen, tmp_path):
    offline, expected, baseline = frozen
    root = duplicate(offline, tmp_path / "state", expected)
    codes = []
    password = token()
    app = upgrade(tmp_path, codes)
    with browser(app) as client:
        guarded(app, client, root)
        admin = enroll(app, client, codes[0], password)
        owner = admin["user"]["id"]
        home = paths.home(root, owner)
        compare_legacy(home, baseline)
        library = verify_owner(home / SOURCE, owner)
        assert (
            ok(call(client, admin, "GET", "/settings"))["response_verbosity"]
            == "detailed"
        )
        history = ok(call(client, admin, "GET", "/branches/" + legacy_id("root")))
        assert legacy_id("assistant-v1") in json.dumps(history)
        current = create_project(client, admin, "切换后新建")
        assert current["library_id"] == library
        download, payload, backup_id = save_file(client, admin, current)
        current = ok(call(client, admin, "GET", "/projects"))
        credential = Vault(root, owner).list("codex")
        assert credential.connections[0].credential_ref

    # Before any diagnostic restart, seal the complete stopped state (the
    # separate master key stays offline). Never restore old files over it.
    assert not app.state.ready
    evidence = manifest(root)
    preserved = duplicate(root, tmp_path / "preserved", evidence)
    key_dir = tmp_path / "keys"
    key_evidence = manifest(key_dir)
    preserved_keys = duplicate(key_dir, tmp_path / "preserved-keys", key_evidence)
    assert (preserved_keys / "master.json").is_file()
    archive = preserved / "users" / owner / "backups" / backup_id
    assert any(obj.read_bytes() == payload for obj in (archive / "objects").iterdir())
    with pytest.raises(FileExistsError):
        duplicate(offline, root, expected)
    assert manifest(root) == evidence
    current_db = preserved / "users" / owner / SOURCE
    with inspect_db(current_db) as db:
        new_rows = receipt(db)
        assert db.execute(
            "SELECT owner_id,library_id FROM catalog_state"
        ).fetchall() == [(owner, library)]
    legacy_probe(offline, current_db, reject=True)
    assert manifest(preserved) == evidence

    # Missing instance secret is a failure, not permission to claim the
    # residual 0012 again. Work on a throwaway copy with the upgrade flag set.
    damaged = duplicate(preserved, tmp_path / "damaged", evidence)
    (damaged / ".identity.secret").unlink()
    with pytest.raises(StorageError):
        SystemStore(damaged, upgrade_legacy=True).open()
    with inspect_db(damaged / "users" / owner / SOURCE) as db:
        assert receipt(db) == new_rows

    # Even a newer-looking 0012 left by an old writer is never authoritative.
    with closing(sqlite3.connect(root / SOURCE)) as stale:
        stale.execute("UPDATE projects SET title='来自旧程序' WHERE state='active'")
        stale.commit()
    for again in (
        upgrade(tmp_path, codes),
        application(tmp_path, display_setup=codes.append),
    ):
        with browser(again) as client:
            guarded(again, client, root)
            assert not bootstrap(client)["setup_required"]
            view = login(client, ADMIN, password)
            assert view["user"]["id"] == owner and len(codes) == 1
            latest = ok(call(client, view, "GET", "/projects"))
            assert latest["library_id"] == library
            assert latest["projects"] == current["projects"]
            assert (
                call(client, view, "GET", download, **{"x-library-id": library}).content
                == payload
            )
            assert backup_id in {
                item["id"] for item in ok(call(client, view, "GET", "/backups"))
            }
            assert Vault(root, owner).list("codex") == credential
            assert not again.state.workspaces.record(owner)
            if again.state.identity.cfg.upgrade_legacy:
                current = create_project(client, view, "前滚后继续写入")
    assert manifest(preserved) == evidence
    assert manifest(preserved_keys) == key_evidence
