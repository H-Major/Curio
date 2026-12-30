"""MU-10. Stopped disposable installations, real age transport, never a public URL."""

import errno
import io
import os
import sqlite3
import subprocess
import sys
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from account_client import API, application, bootstrap, browser, call, initialize, login
from test_identity_api import ADMIN, EMAIL, Account, Clock, ok
from test_identity_storage import install_prior_site
from test_offline_drill import Operator, confidential

from db import ROOT, Settings, uid
from identity import storage
from identity.core import DAY
from identity.security import token
from identity.storage import RECOVERY_HOLD, SOURCE_HOLD, StorageError, SystemStore
from owned_library import verify_owner
from personal_credentials import VaultError, keys, safe
from personal_credentials.maintenance import maintain
from site_recovery import archive, service
from site_recovery.service import capture, finish, restore, resume, witness
from workspaces import paths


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


def add_credential(op, admin):
    from test_personal_credentials import account

    from personal_credentials import Vault
    account(Vault(op.state, admin["user"]["id"]))


class Drill(Operator):
    def __init__(self, tmp_path, monkeypatch):
        super().__init__(tmp_path, monkeypatch)
        self.ledger = tmp_path / "ledger"
        self.ledger.mkdir(mode=0o700)
        self.bundle = self.media / "site.age"
        self.decrypt = tmp_path / "decrypt" / "private.json"
        self.decrypt.parent.mkdir(mode=0o700)
        self.target = tmp_path / "new"
        self.recovered = self.target / "instance"
        self.password = token()
        self.record(self.password, ADMIN, EMAIL)

    def backup(self):
        capture(self.state, self.bundle, self.decrypt)
        return witness(self.state, self.ledger)

    def recover(self, n=1, *, verify=False):
        restore(
            self.bundle, self.decrypt, self.ledger, n, self.target, verify_only=verify
        )

    def cli(self, action, message, *, ok=True):
        args = ["-m", "site_recovery", action]
        if action != "capture":
            args.extend(["--ledger", str(self.ledger)])
        if action in ("capture", "verify", "restore"):
            args.extend(["--archive", str(self.bundle), "--key", str(self.decrypt)])
        if action in ("capture", "witness", "resume"):
            args.extend(["--instance", str(self.state)])
        if action in ("resume", "restore", "finish", "verify"):
            args.extend(["--generation", "1"])
        if action in ("restore", "finish", "verify"):
            args.extend(["--target", str(self.target)])
        self.command(args, message=message, ok=ok)


@pytest.fixture
def stopped(tmp_path, monkeypatch):
    op = Drill(tmp_path, monkeypatch)
    with browser(application(tmp_path)) as client:
        initialize(client, op.password)
    maintain(op.state, "init")
    return op


def test_cli_recovers_vault_backup_and_workspace_writes(
    tmp_path, monkeypatch
):
    from account_programs.workers.binding import DIRECTORY

    op = Drill(tmp_path, monkeypatch)
    app = application(tmp_path)
    with browser(app) as c:
        admin = initialize(c, op.password)
        add_credential(op, admin)
        owner = admin["user"]["id"]
        current = create_project(c, admin, "切换后新建")
        download, payload, backup_id = save_file(c, admin, current)
        op.cli("witness", "未完成", ok=False)
        op.cli("capture", "未完成", ok=False)
    workers = op.state / DIRECTORY
    workers.mkdir(mode=0o700)
    (workers / "private-sentinel").write_bytes(os.urandom(32))
    op.cli("witness", "序号 1")
    op.cli("capture", "已创建")
    assert op.bundle.read_bytes().startswith(b"age-encryption.org/v1")
    confidential(
        op.bundle.read_bytes(),
        [
            *op.private,
            b"SQLite format 3",
            payload,
            op.key.read_bytes(),
            op.decrypt.read_bytes(),
        ],
    )
    confidential(
        bytes(op.output),
        [*op.private, safe.decode(safe.read(op.decrypt))["key"].encode()],
    )
    op.cli("verify", "未发布")
    assert not op.target.exists()
    op.cli("restore", "已恢复")
    op.cli("restore", "未完成", ok=False)
    assert not (op.recovered / "learning.sqlite3").exists()
    assert not (op.recovered / "codex-login").exists()
    assert not (op.recovered / DIRECTORY).exists()
    home = paths.home(op.recovered, owner)
    assert verify_owner(home / "learning.sqlite3", owner) != current["library_id"]
    assert (home / "backups" / backup_id).is_dir()
    assert maintain(op.recovered, "verify") > 0
    recovered = application(
        tmp_path, settings=Settings(data=op.recovered, provider="fake")
    )
    with browser(recovered) as c:
        assert not bootstrap(c)["setup_required"]
        view = login(c, ADMIN, op.password)
        assert view["user"]["id"] == owner
        catalog = ok(call(c, view, "GET", "/projects"))
        assert "切换后新建" in {row["title"] for row in catalog["projects"]}
        assert catalog["library_id"] != current["library_id"]
        assert call(c, view, "GET", download).content == payload
        assert len(ok(call(c, view, "GET", "/backups"))) == 1
    op.check()


def set_network(admin, monkeypatch):
    async def resolve(host, port):
        return ["203.0.113.42"]

    monkeypatch.setattr("identity.policy.resolve_public", resolve)
    p = "/admin/endpoints"
    ok(
        admin.api(
            "POST",
            p,
            {"harness_id": "opencode", "base_url": "https://api.example.org/v1"},
            version=admin.get(p)["revision"],
        ),
        201,
    )
    ok(
        admin.api(
            "PUT",
            "/settings/public-domains",
            {"previous": [], "domains": ["chat.example.org"]},
        )
    )
    route = "/admin/network"
    ok(
        admin.api(
            "PATCH",
            route,
            {"public_access_enabled": True},
            version=admin.get(route)["revision"],
        )
    )


def test_latest_revocations_required_before_republishing(tmp_path, monkeypatch):
    op = Drill(tmp_path, monkeypatch)
    clock = Clock(time.time() - 7 * DAY)
    app = application(tmp_path, clock=clock)
    with browser(app) as client:
        admin = Account(
            app,
            clock,
            client,
            initialize(client, op.password),
            op.password,
        )
        removed = uid()
        with app.state.identity.store.transaction() as db:
            db.execute("INSERT INTO deleted_users VALUES(?,?)", (removed, clock.value))
    assert op.backup() == 1
    assert witness(op.state, op.ledger) == 1
    with pytest.raises(StorageError):
        SystemStore(op.state).open()
    op.cli("resume", "原实例可以启动")
    with pytest.raises(VaultError):
        op.recover()
    old, old_key = op.bundle, op.decrypt
    app = application(tmp_path, clock=clock)
    with browser(app) as client:
        admin = Account(
            app, clock, client, login(client, ADMIN, op.password), op.password
        )
        set_network(admin, monkeypatch)

        # A restored site keeps the shared library, never its entry or delegations.
        def change(path, data):
            return ok(
                admin.api(
                    "PATCH", path, data, version=admin.get("/admin/demo")["revision"]
                )
            )

        change("/admin/demo/harnesses/fake", {"enabled": True})
        change("/admin/demo", {"enabled": True})
        guest = browser(app, "public")
        guest.portal = client.portal
        key = ok(admin.api("POST", "/admin/demo/link"))["url"].split("#demo=")[1]
        prepared = ok(
            call(guest, bootstrap(guest), "POST", "/auth/demo/prepare", {"key": key})
        )
        visitor = ok(
            call(
                guest,
                bootstrap(guest),
                "POST",
                "/auth/demo/enter",
                {"intent_id": prepared["intent_id"], "confirm_switch": False},
            )
        )
        create_project(guest, visitor, "共享样例")
        shared = visitor["user"]["id"]
        admin.view = ok(admin.api("POST", "/auth/refresh"))
        cookies = client.cookies
        epochs = {
            r[0]: tuple(r[1:])
            for r in app.state.identity.db.execute(
                "SELECT id,auth_epoch,task_epoch FROM users"
            )
        }
        assert app.state.identity.db.execute("SELECT 1 FROM spent_refresh").fetchone()
    assert witness(op.state, op.ledger) == 3
    for number in (1, 2, 3):
        with pytest.raises(VaultError):
            op.recover(number)
        assert not op.target.exists()
    op.bundle, op.decrypt = old.with_name("new.age"), old_key.with_name("new.json")
    capture(op.state, op.bundle, op.decrypt)
    with pytest.raises(VaultError):
        restore(old, op.decrypt, op.ledger, 3, op.target)
    op.recover(3)
    with pytest.raises(VaultError):
        resume(op.state, op.ledger, 3)
    with closing(SystemStore(op.recovered).open()) as store:
        db = store.db
        assert (
            db.execute("SELECT public_access_enabled FROM system_policy").fetchone()[0]
            == 0
        )
        assert tuple(
            db.execute(
                "SELECT demo_enabled,demo_link_nonce FROM system_policy"
            ).fetchone()
        ) == (0, None)
        assert not db.execute("SELECT 1 FROM demo_harnesses WHERE enabled").fetchone()
        assert db.execute("SELECT id FROM users WHERE is_demo").fetchone()[0] == shared
        with closing(
            sqlite3.connect(paths.home(op.recovered, shared) / "learning.sqlite3")
        ) as contents:
            assert contents.execute(
                "SELECT 1 FROM projects WHERE title=?", ("共享样例",)
            ).fetchone()
        assert db.execute("SELECT user_id FROM deleted_users").fetchone()[0] == removed
        assert not (op.recovered / "users" / removed).exists()
        states = {r[0]: r[1] for r in db.execute("SELECT id,state FROM users")}
        assert states == {shared: "active", admin.view["user"]["id"]: "active"}
        for row in db.execute("SELECT id,auth_epoch,task_epoch FROM users"):
            assert tuple(row[1:]) == tuple(x + 1 for x in epochs[row[0]])
        for table in ("web_sessions", "spent_refresh"):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
        assert not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name IN ('invitations','recovery_codes')"
        ).fetchone()
        for table in ("allowed_endpoints", "harness_policy"):
            assert db.execute(f"SELECT 1 FROM {table}").fetchone()
            assert not db.execute(f"SELECT 1 FROM {table} WHERE enabled").fetchone()
        assert (
            db.execute(
                "SELECT count(*) FROM audit_events WHERE event='site.offline_restore'"
            ).fetchone()[0]
            == 1
        )
    app = application(
        tmp_path, settings=Settings(data=op.recovered, provider="fake"), clock=clock
    )
    with browser(app) as client:
        client.cookies.update(cookies)
        assert client.get(API + "/projects").status_code == 401
        assert bootstrap(client)["state"] == "anonymous"
        view = login(client, ADMIN, op.password)
        assert view["user"]["id"] == admin.view["user"]["id"]
        assert browser(app, "public").get(API + "/auth/session").status_code == 403
    assert old.exists() and old_key.exists()


def test_capture_folds_committed_wal_before_reading_data(stopped):
    op = stopped
    folder = next((op.state / "users").iterdir())
    db = folder / "learning.sqlite3"
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA journal_mode=wal").fetchone() == ("wal",)
    before = db.read_bytes()
    with closing(sqlite3.connect(db)) as conn:
        conn.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("UPDATE projects SET title=?", ("最后一次写入",))
        conn.commit()
    assert db.read_bytes() == before
    assert db.with_name("learning.sqlite3-wal").stat().st_size > 0
    assert op.backup() == 1
    op.recover()
    restored = op.recovered / "users" / folder.name / db.name
    with closing(sqlite3.connect(restored)) as conn:
        assert conn.execute("SELECT title FROM projects").fetchone() == (
            "最后一次写入",
        )
    with pytest.raises(VaultError):
        op.recover()
    assert op.recovered.exists()
    with pytest.raises(StorageError):
        SystemStore(op.target).open()
    with pytest.raises(VaultError):
        witness(op.state, op.ledger)
    empty = op.base / "second-register"
    empty.mkdir(mode=0o700)
    with pytest.raises(VaultError):
        witness(op.state, empty)
    assert not any(empty.iterdir())
    assert witness(op.recovered, op.ledger) == 3
    with pytest.raises(VaultError):
        restore(
            op.bundle, op.decrypt, op.ledger, 1, op.base / "second", verify_only=True
        )


def test_incomplete_instance_does_not_bootstrap_or_get_repaired(stopped, tmp_path):
    op = stopped
    absent = tmp_path / "absent"
    with pytest.raises(VaultError):
        witness(absent, op.ledger)
    assert not absent.exists()
    marker = op.state / ".identity.lock"
    original = marker.read_bytes()
    for damage in (b"", original[:-32], original[:-1], original + b"unknown"):
        marker.write_bytes(damage)
        with pytest.raises(VaultError):
            op.backup()
        assert marker.read_bytes() == damage
    assert not any(op.ledger.iterdir())
    marker.write_bytes(original)
    hold = op.state / RECOVERY_HOLD
    safe.write(hold, {"v": 1}, new=True)
    with pytest.raises(StorageError):
        SystemStore(op.state).open()
    with pytest.raises(VaultError):
        op.backup()
    assert marker.read_bytes() == original
    assert not op.bundle.exists() and not op.decrypt.exists()


@pytest.mark.parametrize("claimed", [True, False])
def test_offline_snapshot_never_upgrades_an_older_system(tmp_path, claimed):
    root = tmp_path / "state"
    ledger = tmp_path / "ledger"
    for directory in (root, ledger):
        directory.mkdir(mode=0o700)
    database = install_prior_site(root, claimed=claimed)
    files = [database, root / ".identity.lock", root / ".identity.secret"]
    before = [paths.checksum(path) for path in files]
    with pytest.raises(VaultError):
        witness(root, ledger)
    assert not any(ledger.iterdir())
    assert not (root / SOURCE_HOLD).exists()
    assert [paths.checksum(path) for path in files] == before
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "s0001",
        )


def test_starting_while_recovery_publishes_keeps_the_new_copy_locked(
    stopped, monkeypatch
):
    # Simulate publication after startup's path preflight but before it
    # opens the lock. The directory it locks now belongs to a pending copy.
    op = stopped
    acquire = storage._acquire

    def publish(path):
        assert path.parent == op.recovered
        op.recovered.rmdir()
        op.state.rename(op.recovered)
        return acquire(path)

    safe.write(op.state / RECOVERY_HOLD, {"v": 1}, new=True)
    monkeypatch.setattr(storage, "_acquire", publish)
    with pytest.raises(StorageError), closing(SystemStore(op.recovered).open()):
        pytest.fail("pending recovery copy was opened")
    assert (op.recovered / RECOVERY_HOLD).exists()


def test_wrapper_occupied_during_publication_never_releases_archive(
    stopped, monkeypatch
):
    op = stopped
    op.backup()
    write = safe.write
    concurrent = op.target / ".identity.lock"

    def start(path, data, *, new=False):
        if path == op.target / RECOVERY_HOLD:
            concurrent.touch(mode=0o600, exist_ok=False)
        return write(path, data, new=new)

    monkeypatch.setattr(safe, "write", start)
    with pytest.raises(VaultError):
        op.recover()
    assert concurrent.is_file()
    assert not op.recovered.exists()
    assert (op.state / SOURCE_HOLD).exists()
    entry = service.head(op.ledger)
    assert entry and entry.action == "witness"


def test_reject_other_site_missing_and_stale_records(stopped, tmp_path):
    op = stopped
    assert op.backup() == 1
    with browser(application(tmp_path / "another")) as c:
        initialize(c, token())
    other = tmp_path / "another/state"
    with pytest.raises(VaultError):
        witness(other, op.ledger)
    isolated = tmp_path / "other-ledger"
    isolated.mkdir(mode=0o700)
    assert witness(other, isolated) == 1
    with pytest.raises(VaultError):
        restore(op.bundle, op.decrypt, isolated, 1, op.target)
    resume(op.state, op.ledger, 1)
    assert witness(op.state, op.ledger) == 3
    for n in (-1, 0, 1, 2, 4):
        with pytest.raises(VaultError):
            op.recover(n)
    first, second, third = sorted(op.ledger.glob("[0-9]*.json"))
    saved = first.read_bytes()
    first.unlink()
    with pytest.raises(VaultError):
        op.recover(3)
    first.touch(mode=0o600)
    first.write_bytes(saved + b" ")
    with pytest.raises(VaultError):
        op.recover(3)
    first.write_bytes(saved)
    third.unlink()
    with pytest.raises(VaultError):
        op.recover(3)
    first.unlink()
    second.unlink()
    with pytest.raises(VaultError):
        op.recover(1)
    assert not op.target.exists()


def test_ciphertext_private_identity_and_vault_are_required(stopped, monkeypatch):
    op = stopped
    op.backup()
    encrypted = op.bundle.read_bytes()
    identity = safe.decode(safe.read(op.decrypt))
    for edit in (
        encrypted[:-1],
        encrypted + b"\0",
        encrypted[0:128] + b"different" + encrypted[137:],
    ):
        op.bundle.write_bytes(edit)
        with pytest.raises(VaultError):
            op.recover()
        # Even a matching outer transport checksum cannot bypass age or the register.
        safe.write(
            op.decrypt,
            dict(identity, length=len(edit), sha256=paths.checksum(op.bundle)),
        )
        with pytest.raises(VaultError):
            op.recover()
        safe.write(op.decrypt, identity)
    op.bundle.write_bytes(encrypted)
    safe.write(
        op.decrypt, dict(identity, key=str(archive.age.x25519.Identity.generate()))
    )
    with pytest.raises(VaultError):
        op.recover()
    safe.write(op.decrypt, identity)
    master = op.key.read_bytes()
    op.key.unlink()
    with pytest.raises(VaultError):
        op.recover()
    with monkeypatch.context() as env:
        env.delenv(keys.ENV)
        with pytest.raises(VaultError):
            op.recover()
    other_key = os.urandom(32)
    keys.save_ring(op.key, {keys.key_id(other_key): other_key}, new=True)
    with pytest.raises(VaultError):
        op.recover()
    assert not op.target.exists()
    op.key.write_bytes(master)
    op.recover(verify=True)
    assert not any(p.name.startswith(".curio-recovery-") for p in op.base.iterdir())


def test_exclusion_links_namespaces_and_existing_files(stopped, tmp_path):
    op = stopped
    for bad in (
        op.state / "inside.age",
        op.decrypt.parent / "near.age",
        op.key.parent / "with-master.age",
    ):
        with pytest.raises(VaultError):
            capture(op.state, bad, op.decrypt)
        assert not bad.exists()
    with pytest.raises(VaultError):
        witness(op.state, op.state / "users")
    op.bundle.write_bytes(b"keep")
    with pytest.raises(VaultError):
        capture(op.state, op.bundle, op.decrypt)
    assert op.bundle.read_bytes() == b"keep"
    op.bundle.unlink()
    folder = next((op.state / "users").iterdir())
    alias = folder / "alias"
    os.link(op.key, alias)
    with pytest.raises(VaultError):
        op.backup()
    alias.unlink()
    if os.name != "nt":
        alias.symlink_to(op.key)
        with pytest.raises(VaultError):
            op.backup()
        alias.unlink()
        op.ledger.chmod(0o755)
        with pytest.raises(VaultError):
            witness(op.state, op.ledger)
        op.ledger.chmod(0o700)
    op.backup()
    for target in (
        op.state,
        folder / "restored",
        op.key.parent / "new",
        tmp_path / "ledger" / "new",
    ):
        with pytest.raises(VaultError):
            restore(op.bundle, op.decrypt, op.ledger, 1, target)
    op.target.mkdir(mode=0o700)
    with pytest.raises(VaultError):
        op.recover()
    assert not any(op.target.iterdir())
    assert not alias.exists()


@pytest.mark.parametrize(
    "bad",
    [
        "..",
        "../file",
        "/users/file",
        "users/../escape",
        "users//x",
        "users/./x",
        "users/a\\b",
        "users/NUL.txt",
        "users/C:ads",
        "unrelated",
        "users/foo.",
        "users/.",
    ],
)
def test_strict_portable_names(bad):
    with pytest.raises(VaultError):
        archive.member(bad, directory=False)


@pytest.mark.parametrize(
    "kind",
    [
        tarfile.LNKTYPE,
        tarfile.SYMTYPE,
        tarfile.CHRTYPE,
        tarfile.FIFOTYPE,
        tarfile.BLKTYPE,
        tarfile.GNUTYPE_SPARSE,
    ],
)
def test_untrusted_tar_cannot_create_links_devices_or_sparse_files(tmp_path, kind):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as out:
        item = tarfile.TarInfo("system.sqlite3")
        item.type = kind
        item.mode = 0o600
        item.linkname = "elsewhere"
        out.addfile(item)
    buf.seek(0)
    with pytest.raises((VaultError, tarfile.TarError)):
        archive.unpack(buf, tmp_path, len(buf.getvalue()))
    assert not any(tmp_path.iterdir())


def test_corrupt_personal_backup_or_blob_never_accepted(stopped):
    op = stopped
    with browser(application(op.base)) as c:
        admin = login(c, ADMIN, op.password)
        project = create_project(c, admin, "切换后新建")
        _, payload, backup_id = save_file(c, admin, project)
    home = next((op.state / "users").iterdir())
    for obj in (
        next((home / "attachments/objects").iterdir()),
        next((home / "backups" / backup_id / "objects").iterdir()),
    ):
        assert obj.read_bytes() == payload
        previous = obj.stat().st_mode
        obj.chmod(0o600)
        obj.write_bytes(b"x" * len(payload))
        with pytest.raises(VaultError):
            op.backup()
        obj.write_bytes(payload)
        obj.chmod(previous)
    assert not op.bundle.exists()
    assert op.backup() == 1


def test_full_disk_and_register_changes_do_not_publish(stopped, monkeypatch):
    op = stopped

    def disk_full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "private synthetic detail")

    with monkeypatch.context() as ctx:
        ctx.setattr(archive.age, "encrypt_io", disk_full)
        with pytest.raises(VaultError, match="^VAULT_UNAVAILABLE$"):
            op.backup()
    assert not any(op.media.iterdir()) and not op.decrypt.exists()
    op.backup()
    with monkeypatch.context() as ctx:
        ctx.setattr(archive.shutil, "copyfileobj", disk_full)
        with pytest.raises(VaultError, match="^VAULT_UNAVAILABLE$"):
            op.recover()
    assert not op.target.exists()
    original = service.quarantine

    def change(stage):
        original(stage)
        resume(op.state, op.ledger, 1)

    with monkeypatch.context() as ctx:
        ctx.setattr(service, "quarantine", change)
        with pytest.raises(VaultError):
            op.recover()
    assert not op.target.exists()
    assert not any(p.name.startswith(".curio-recovery-") for p in op.base.iterdir())
    with pytest.raises(VaultError):
        op.recover(1, verify=True)
    assert witness(op.state, op.ledger) == 3
    op.recover(3, verify=True)


def test_interruption_before_publication_leaves_hold_in_place(stopped, monkeypatch):
    op = stopped
    op.backup()
    original = Path.unlink

    def interrupt(path, *args, **kwargs):
        if path == op.recovered / RECOVERY_HOLD:
            raise KeyboardInterrupt
        return original(path, *args, **kwargs)

    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "unlink", interrupt)
        with pytest.raises(KeyboardInterrupt):
            op.recover()
    assert (op.recovered / RECOVERY_HOLD).is_file()
    with pytest.raises(StorageError):
        SystemStore(op.recovered).open()
    with pytest.raises(VaultError):
        op.recover()
    with pytest.raises(VaultError):
        witness(op.recovered, op.ledger)
    with pytest.raises(VaultError):
        restore(op.bundle, op.decrypt, op.ledger, 1, op.base / "other")
    with pytest.raises(VaultError):
        resume(op.state, op.ledger, 1)
    with pytest.raises(VaultError):
        finish(op.target, op.ledger, 2)
    op.cli("finish", "已完成上次恢复")
    with pytest.raises(VaultError):
        finish(op.target, op.ledger, 1)
    with closing(SystemStore(op.target / "instance").open()) as store:
        assert not store.db.execute("SELECT 1 FROM web_sessions").fetchone()


def test_recovery_and_resume_cannot_both_succeed_in_separate_processes(stopped):
    op = stopped
    op.backup()

    def run(command):
        args = [
            sys.executable,
            "-m",
            "site_recovery",
            command,
            "--ledger",
            str(op.ledger),
            "--generation",
            "1",
        ]
        if command == "resume":
            args.extend(["--instance", str(op.state)])
        else:
            args.extend(
                [
                    "--target",
                    str(op.target),
                    "--archive",
                    str(op.bundle),
                    "--key",
                    str(op.decrypt),
                ]
            )
        result = subprocess.run(
            args,
            check=False,
            cwd=ROOT / "src",
            env=op.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=45,
        )
        confidential(
            result.stdout + result.stderr,
            [*op.private, b"Traceback", os.fsencode(op.base)],
        )
        return result.returncode

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(run, ("resume", "restore")))
    assert sorted(results) == [0, 1]
    assert len(list(op.ledger.glob("[0-9]*.json"))) == 2
    if results[0] == 0:
        assert not (op.state / SOURCE_HOLD).exists()
        assert not op.recovered.exists() or (op.recovered / RECOVERY_HOLD).is_file()
        chosen = op.state
    else:
        assert (op.state / SOURCE_HOLD).is_file()
        with pytest.raises(StorageError):
            SystemStore(op.state).open()
        chosen = op.recovered
    with closing(SystemStore(chosen).open()) as store:
        assert store.db.execute("SELECT count(*) FROM users").fetchone()[0] == 1


def test_interrupted_register_and_resume_are_retried_on_same_source(
    stopped, monkeypatch
):
    op = stopped
    original = safe.write

    def fail_registration(path, *args, **kwargs):
        if path.parent == op.ledger and path.name != ".authority.json":
            raise OSError(errno.ENOSPC, "synthetic")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as ctx:
        ctx.setattr(safe, "write", fail_registration)
        with pytest.raises(VaultError):
            witness(op.state, op.ledger)
    assert (op.state / SOURCE_HOLD).exists() and not any(op.ledger.glob("[0-9]*.json"))
    with pytest.raises(StorageError):
        SystemStore(op.state).open()
    assert witness(op.state, op.ledger) == 1
    previous = Path.unlink

    def interrupt(path, *args, **kwargs):
        if path == op.state / SOURCE_HOLD:
            raise KeyboardInterrupt
        return previous(path, *args, **kwargs)

    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "unlink", interrupt)
        with pytest.raises(KeyboardInterrupt):
            resume(op.state, op.ledger, 1)
    with pytest.raises(StorageError):
        SystemStore(op.state).open()
    with pytest.raises(VaultError):
        resume(op.state, op.ledger, 2)
    resume(op.state, op.ledger, 1)
    with closing(SystemStore(op.state).open()) as store:
        assert store.db.execute("SELECT count(*) FROM users").fetchone()[0] == 1


def test_must_quiesce_incomplete_upload_before_witness(stopped):
    op = stopped
    with browser(application(op.base)) as client:
        view = login(client, ADMIN, op.password)
        project = create_project(client, view, "切换后新建")
        download, _, _ = save_file(client, view, project)
        draft = download.split("?draft_id=")[1]
        upload = uid()
        ok(
            call(
                client,
                view,
                "PUT",
                f"/drafts/{draft}/uploads/{upload}",
                {"name": "unconfirmed.txt", "size_bytes": 5},
                **{"x-library-id": project["library_id"]},
            ),
            201,
        )
    with pytest.raises(VaultError):
        op.backup()
    assert not (op.state / SOURCE_HOLD).exists()
    with browser(application(op.base)) as client:
        view = login(client, ADMIN, op.password)
        assert call(client, view, "GET", "/projects").status_code == 200
    op.backup()
    op.recover()
    db = next((op.recovered / "users").iterdir()) / "learning.sqlite3"
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute(
            "SELECT state,error_code FROM draft_uploads WHERE id=?", (upload,)
        ).fetchone() == ("failed", "UPLOAD_INTERRUPTED")


def test_active_credential_requires_its_reservation(tmp_path, monkeypatch):
    op = Drill(tmp_path, monkeypatch)
    app = application(tmp_path)
    with browser(app) as client:
        add_credential(op, initialize(client, op.password))
    with (
        closing(sqlite3.connect(op.state / "credential-system/nonce.sqlite3")) as db,
        db,
    ):
        assert db.execute("DELETE FROM nonce").rowcount > 0
    with pytest.raises(VaultError):
        op.backup()
    assert not op.bundle.exists()
    assert not (op.state / SOURCE_HOLD).exists()


def test_restore_removes_ordinary_data_only_from_pending_copy(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from test_personal_upgrade import old_site

    import owned_library
    from db import MIGRATION_LOCK

    # s0006 was released before personal library 0019. Use its real schema
    # rather than combining the old system DB with a current workspace.
    def prepare_previous(path, owner):
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.attributes.update(path=path, owner_id=owner, staged=True)
        with MIGRATION_LOCK:
            command.upgrade(cfg, "0018")
        return {
            "schema_version": "0018",
            "library_id": verify_owner(path, owner, allow_legacy=True),
        }

    op = Drill(tmp_path, monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(owned_library, "prepare_library", prepare_previous)
        owner, demo, ordinary = old_site(
            op.state, ("active", "pending_delete", "disabled")
        )
    assert op.backup() == 1
    before = op.bundle.read_bytes()
    op.recover(verify=True)
    assert not op.target.exists()
    op.recover()
    assert op.bundle.read_bytes() == before
    with SystemStore(op.recovered).snapshot() as store:
        assert (
            store.db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "s0008"
        )
        assert {r[0] for r in store.db.execute("SELECT id FROM users")} == {owner, demo}
        assert {
            r[0] for r in store.db.execute("SELECT user_id FROM deleted_users")
        } == set(ordinary)
        assert not store.db.execute("SELECT 1 FROM web_sessions").fetchone()
        assert not store.db.execute(
            "SELECT 1 FROM system_policy WHERE demo_enabled OR demo_link_nonce IS NOT NULL"
        ).fetchone()
    assert {p.name for p in (op.recovered / "users").iterdir()} == {owner, demo}
    for user in ordinary:
        assert verify_owner(
            op.state / "users" / user / "learning.sqlite3", user, allow_legacy=True
        )


def test_hp03_restore_stopped_s0002_before_first_upgrade(tmp_path, monkeypatch):
    """Upgrade only the staged copy and keep its older library until startup."""
    from hashlib import sha256

    from alembic import command
    from alembic.config import Config
    from test_identity_storage import add_user

    from db import MIGRATION_LOCK
    from personal_credentials import initialize_connections
    from workspaces.provision import REPORT, inventory

    op = Drill(tmp_path, monkeypatch)
    op.state.mkdir(mode=0o700)
    owner = uid()
    database = install_prior_site(op.state, claimed=False, version="s0002")
    with closing(sqlite3.connect(database)) as db, db:
        add_user(db, owner)
        db.execute("DELETE FROM harness_policy WHERE harness_id='antigravity'")
    marker = op.state / ".identity.lock"
    with marker.open("ab") as stream:
        stream.write(sha256(owner.encode()).digest())
    original = marker.read_bytes()
    home = paths.users(op.state, create=True) / owner
    home.mkdir(mode=0o700)
    path = home / "learning.sqlite3"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes.update(path=path, owner_id=owner, staged=True)
    with MIGRATION_LOCK:
        command.upgrade(cfg, "0013")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO settings VALUES('global',?)", ('{"model":"before"}',))
    initialize_connections(home, owner, op.state)
    (home / ".connection-manifests.json").unlink()
    safe.write(home / REPORT, {"owner": owner, "installed": inventory(home)})
    prior = verify_owner(path, owner, allow_legacy=True)
    # Following the documented key-backup procedure must not upgrade just the
    # system DB or seed a missing program before we archive the matching pair.
    assert maintain(op.state, "init") == 0
    assert maintain(op.state, "backup", op.media / "legacy-keys.json") == 0
    assert op.backup() == 1
    with pytest.raises(VaultError):
        maintain(op.state, "verify")
    op.recover(verify=True)
    op.recover()
    assert marker.read_bytes() == original
    with SystemStore(op.recovered).snapshot() as store:
        assert (
            store.db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "s0008"
        )
        assert (
            store.db.execute("SELECT COUNT(*) FROM harness_policy").fetchone()[0] == 3
        )
    restored = paths.home(op.recovered, owner) / "learning.sqlite3"
    recovered = verify_owner(restored, owner, allow_legacy=True)
    assert recovered != prior
    app = application(
        tmp_path, settings=Settings(data=op.recovered, provider="registered")
    )
    with browser(app):
        assert not app.state.workspaces.registry.blocked
        assert (restored.parent / ".connection-manifests.json").is_file()
        assert verify_owner(restored, owner) == recovered
        assert (
            app.state.identity.db.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchone()[0]
            == "s0008"
        )
        with closing(sqlite3.connect(restored)) as db:
            assert (
                db.execute(
                    "SELECT json_extract(value_json,'$.harness_preferences.codex.default.model') FROM settings WHERE key='global'"
                ).fetchone()[0]
                == "before"
            )
