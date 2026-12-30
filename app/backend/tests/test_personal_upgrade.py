"""PW-01–04. Work only on disposable historical sites and their copies."""

import asyncio
import os
import sqlite3
from contextlib import closing
from hashlib import sha256

import pytest
from test_identity_storage import add_user, install_prior_site

from db import uid
from identity.storage import StorageError, SystemStore
from owned_library import verify_owner
from workspaces import retirement
from workspaces.provision import SOURCE, Install


def build_home(root, owner):
    job = Install(root, owner, 0)
    receipt = job.stage(job.snapshot("[]"))
    job.publish(receipt)
    return job.finish(receipt)


def old_site(root, states=("active",), *, demo=True, version="s0006"):
    root.mkdir(mode=0o700, exist_ok=True)
    site = install_prior_site(root, claimed=False, version=version)
    owner, visitor = uid(), uid()
    retired = []
    with closing(sqlite3.connect(site)) as db, db:
        add_user(db, owner)
        build_home(root, owner)
        if demo:
            db.execute(
                """INSERT INTO users(id,email,email_key,password_hash,role,state,
                created_at,password_changed_at,is_demo)
                VALUES(?,?,?,'old','user','active',1,1,1)""",
                (visitor, visitor, visitor),
            )
            build_home(root, visitor)
            db.execute("""UPDATE system_policy SET ever_multi_user=1,demo_enabled=1,
                        demo_link_nonce=randomblob(32),demo_epoch=8""")
        for state in states:
            target = uid()
            add_user(db, target, role="user")
            retired.append(target)
            if state.startswith("provision:"):
                phase = state.split(":")[1]
                job = Install(root, target, 0)
                receipt = "[]"
                if phase != "snapshot":
                    receipt = job.snapshot(receipt)
                if phase in ("verified", "installed"):
                    receipt = job.stage(receipt)
                if phase == "installed":
                    job.publish(receipt)
                db.execute(
                    "UPDATE users SET state='provisioning' WHERE id=?", (target,)
                )
                db.execute(
                    """INSERT INTO maintenance_jobs(user_id,kind,stage,manifest_ref)
                    VALUES(?,'provision',?,?)""",
                    (target, phase, receipt),
                )
            else:
                home = build_home(root, target)
                deadline = 1 if state in ("pending_delete", "purging") else None
                db.execute(
                    "UPDATE users SET state=?,delete_after=? WHERE id=?",
                    (state, deadline, target),
                )
                if state == "purging":
                    retired_folder = root / ".curio-purge"
                    retired_folder.mkdir(mode=0o700)
                    home.rename(retired_folder / target)
                    db.execute(
                        """INSERT INTO maintenance_jobs(user_id,kind,stage)
                        VALUES(?,'purge','detached')""",
                        (target,),
                    )
        if retired:
            db.execute(
                "UPDATE system_policy SET ever_multi_user=1,user_access_enabled=1"
            )
            db.execute(
                """INSERT INTO invitations VALUES('old',randomblob(32),?,0,20,1,NULL,NULL,NULL)""",
                (owner,),
            )
            db.execute(
                """INSERT INTO recovery_codes VALUES('old',randomblob(32),?,?,0,20,1,1,NULL,NULL)""",
                (retired[0], owner),
            )
        for who in (owner, *([visitor] if demo else []), *retired):
            db.execute(
                """INSERT INTO web_sessions VALUES(
                    ?,?,randomblob(32),randomblob(32),1,1,1,1,'local','https://localhost',
                    'device',0,1,1,10,20,30,NULL,NULL)""",
                (uid(), who),
            )
    with (root / ".identity.lock").open("ab") as file:
        file.write(sha256(owner.encode()).digest())
    return owner, visitor, retired


def test_ordinary_erasure_and_sole_demo_restart(tmp_path):
    root = tmp_path / "instance"
    owner, visitor, removed = old_site(
        root,
        (
            "active",
            "disabled",
            "pending_delete",
            "purging",
            "provision:snapshot",
            "provision:stage",
            "provision:verified",
            "provision:installed",
        ),
    )
    outside = tmp_path / "offline"
    outside.write_text("untouched")
    for who in (owner, visitor, removed[0]):
        home = root / "users" / who
        for folder in ("backups", "attachments", "exports"):
            (home / folder / "marker").write_text(who)
        base = root / "acp-positions"
        base.mkdir(mode=0o700, exist_ok=True)
        (base / who).mkdir(mode=0o700)
        (base / who / "ref").write_text(who)
        cache = root / "model-cache"
        cache.mkdir(mode=0o700, exist_ok=True)
        (cache / who).mkdir(mode=0o700)
        (cache / who / "ref").write_text(who)
    with closing(SystemStore(root).open()) as store:
        db = store.db
        assert dict(db.execute("SELECT id,is_demo FROM users")) == {
            owner: 0,
            visitor: 1,
        }
        assert {r[0] for r in db.execute("SELECT user_id FROM deleted_users")} == set(
            removed
        )
        assert not db.execute("SELECT 1 FROM maintenance_jobs").fetchone()
        assert [r[0] for r in db.execute("SELECT user_id FROM web_sessions")] == [owner]
        assert not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name IN ('invitations','recovery_codes')"
        ).fetchone()
        assert tuple(
            db.execute(
                "SELECT demo_epoch,demo_enabled,demo_link_nonce FROM system_policy"
            ).fetchone()
        ) == (9, 0, None)
        db.execute(
            "UPDATE system_policy SET demo_enabled=1,demo_link_nonce=randomblob(32)"
        )
        link = db.execute("SELECT demo_link_nonce FROM system_policy").fetchone()[0]
    with closing(SystemStore(root).open()) as store:
        assert tuple(
            store.db.execute(
                "SELECT demo_epoch,demo_enabled,demo_link_nonce FROM system_policy"
            ).fetchone()
        ) == (9, 1, link)
    assert {p.name for p in (root / "users").iterdir()} == {owner, visitor}
    assert {p.name for p in (root / "acp-positions").iterdir()} == {owner, visitor}
    assert {p.name for p in (root / "model-cache").iterdir()} == {owner, visitor}
    for area in (".curio-preparation", ".curio-purge"):
        assert not list((root / area).iterdir())
    for who in (owner, visitor):
        home = root / "users" / who
        assert verify_owner(home / SOURCE, who)
        for folder in ("backups", "attachments", "exports"):
            assert (home / folder / "marker").read_text() == who
    assert outside.read_text() == "untouched"


@pytest.mark.parametrize("version", ["s0004", "s0005", "s0006"])
def test_earlier_site_and_no_ordinary_accounts(tmp_path, version):
    root = tmp_path / "instance"
    has_demo = version != "s0004"
    owner, visitor, removed = old_site(
        root, () if has_demo else ("disabled",), demo=has_demo, version=version
    )
    with closing(SystemStore(root).open()) as store:
        assert store.db.execute("SELECT COUNT(*) FROM deleted_users").fetchone()[
            0
        ] == len(removed)
    assert verify_owner(root / "users" / owner / SOURCE, owner)
    if has_demo:
        assert verify_owner(root / "users" / visitor / SOURCE, visitor)


@pytest.mark.parametrize("operation", ["detach", "erase"])
def test_resume_without_deleting_a_replacement(tmp_path, monkeypatch, operation):
    root = tmp_path / "instance"
    owner, _, (target,) = old_site(root)
    callback = getattr(retirement.Retirement, operation)

    def stop(job):
        callback(job)
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(retirement.Retirement, operation, stop)
        with pytest.raises(StorageError):
            SystemStore(root).open()
    # An unexpected occupant at the previous path must never be removed.
    new = root / "users" / target
    new.mkdir(mode=0o700)
    marker = new / "unrelated"
    marker.write_text("untouched")
    with pytest.raises(StorageError):
        SystemStore(root).open()
    assert marker.read_text() == "untouched"
    new.rename(tmp_path / "foreign")
    with closing(SystemStore(root).open()) as store:
        assert (
            store.db.execute("SELECT user_id FROM deleted_users").fetchone()[0]
            == target
        )
    assert verify_owner(root / "users" / owner / SOURCE, owner)


@pytest.mark.parametrize(
    "damage", ["mismatch", "hardlink", "symlink", "scratch", "demo", "cache-parent"]
)
def test_mismatch_refuses_before_any_home_is_erased(tmp_path, damage):
    root = tmp_path / "instance"
    owner, visitor, targets = old_site(root, ("active", "disabled"))
    home = root / "users" / max(targets)
    marker = tmp_path / "marker"
    marker.write_text("outside")
    if damage == "mismatch":
        (home / SOURCE).write_bytes((root / "users" / owner / SOURCE).read_bytes())
    elif damage == "demo":
        (root / "users" / visitor / SOURCE).write_bytes((home / SOURCE).read_bytes())
    elif damage == "cache-parent":
        cache = root / "model-cache"
        if os.name == "nt":
            from importlib import import_module

            outside = tmp_path / "outside-cache"
            outside.mkdir()
            import_module("_winapi").CreateJunction(str(outside), str(cache))
        else:
            cache.symlink_to(tmp_path, target_is_directory=True)
    elif damage == "hardlink":
        os.link(marker, home / "alias")
    elif damage == "symlink":
        try:
            (home / "alias").symlink_to(marker)
        except OSError as exc:
            if os.name != "nt" or getattr(exc, "winerror", None) != 1314:
                raise
            pytest.skip("Windows account cannot create a file symlink (WinError 1314)")
    elif damage == "scratch":
        (root / ".curio-preparation" / home.name).mkdir(mode=0o700)
    with pytest.raises(StorageError):
        SystemStore(root).open()
    with closing(sqlite3.connect(root / "system.sqlite3")) as db:
        assert (
            db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "s0006"
        )
        assert db.execute("SELECT count(*) FROM invitations").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM web_sessions").fetchone()[0] == 4
    for who in targets:
        assert (root / "users" / who / SOURCE).exists()
    assert marker.read_text() == "outside"
    assert verify_owner(root / "users" / owner / SOURCE, owner)


def test_existing_owner_keeps_password_and_workspace_without_email(tmp_path):
    from account_client import application, bootstrap, browser, call, login
    from test_identity_api import ADMIN, denied, ok

    from identity.security import Passwords, token

    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    site = install_prior_site(root, claimed=False, version="s0007")
    owner, password = uid(), token()
    with closing(Passwords()) as passwords:
        encoded = asyncio.run(passwords.hash(password))
    with closing(sqlite3.connect(site)) as db, db:
        add_user(db, owner)
        db.execute("UPDATE users SET password_hash=?", (encoded,))
    with (root / ".identity.lock").open("ab") as marker:
        marker.write(sha256(owner.encode()).digest())
    home = build_home(root, owner)
    library = verify_owner(home / "learning.sqlite3", owner)
    app = application(tmp_path)
    with browser(app) as client:
        anon = bootstrap(client)
        assert not anon["setup_required"]
        row = app.state.identity.db.execute(
            "SELECT id,email,email_key,password_hash FROM users WHERE role='admin'"
        ).fetchone()
        assert tuple(row) == (owner, "", "", encoded)
        denied(
            call(
                client,
                anon,
                "POST",
                "/auth/setup",
                {"password": password, "password_confirm": password},
            ),
            422,
            "SETUP_FAILED",
        )
        view = login(client, ADMIN, password)
        assert view["user"]["id"] == owner and not view["user"]["email"]
        assert ok(call(client, view, "GET", "/projects"))["library_id"] == library
