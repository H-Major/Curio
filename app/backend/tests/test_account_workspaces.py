"""MU-01,03,04,06,10. Never substitute a test activation or use host credentials."""

import asyncio
import errno
import os
from typing import Any

import pytest
from account_client import application, bootstrap, browser, call, initialize, login
from test_identity_api import ADMIN, EMAIL, Clock, cred, denied, ok

from db import Fault, Settings
from entry import Site
from identity.core import DAY, authenticated
from identity.security import token
from owned_library import verify_owner
from personal_credentials import Vault
from workspaces import paths
from workspaces.provision import REPORT, SOURCE, Install, inventory
from workspaces.service import Workspaces


@pytest.fixture(autouse=True)
def private_key(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "CURIOTREE_VAULT_KEY_FILE", str(tmp_path / "offline" / "vault.key")
    )


def start(client, code, password):
    return call(
        client,
        bootstrap(client),
        "POST",
        "/auth/setup",
        cred(ADMIN, password, setup_code=code),
    )


def first(client, codes):
    password = token()
    admin = initialize(client, codes[0], password)
    if not admin["user_access_enabled"]:
        policy = ok(call(client, admin, "GET", "/admin/policy"))
        ok(
            call(
                client,
                admin,
                "PATCH",
                "/admin/policy",
                {"user_access_enabled": True},
                version=policy["revision"],
            )
        )
    return admin, password


def member(app, client, admin, email=EMAIL):
    guest = browser(app)
    code = ok(call(client, admin, "POST", "/admin/invitations"), 201)["code"]
    password = token()
    response = call(
        guest,
        bootstrap(guest),
        "POST",
        "/auth/register",
        cred(email, password, invite_code=code),
    )
    assert ok(response, 201)["state"] == "active"
    return guest, login(guest, email, password), password


def actor(app, view):
    row = app.state.identity.by_id(view["session"]["id"])
    return authenticated(row, Site("local", "localhost:8000"))


def portal(client, fn, *args) -> Any:
    assert client.portal is not None
    return client.portal.call(fn, *args)


def test_registry_per_subject_single_open_pins_lru_and_rechecks_session(tmp_path):
    codes = []
    cfg = Settings(data=tmp_path / "state", provider="fake", workspace_capacity=1)
    app = application(tmp_path, settings=cfg, display_setup=codes.append)
    with browser(app) as c:
        admin, _ = first(c, codes)
        guest, other, _ = member(app, c, admin)
        registry = app.state.workspaces.registry
        a = actor(app, admin)
        b = actor(app, other)
        assert a.user_id != b.user_id

        async def inspect():
            async with registry.lease(a) as one:

                async def observe(who):
                    async with registry.lease(who) as handle:
                        return handle

                assert all(
                    h is one
                    for h in await asyncio.gather(*(observe(a) for _ in range(20)))
                )
                assert one.cfg.data == cfg.data / "users" / a.user_id
                assert one.db.owner_id == a.user_id
                assert (
                    await one.db.read(
                        lambda d: d.value("select count(*) from projects")
                    )
                    == 1
                )
                stamp = one.library_id
                with pytest.raises(Fault, match="SERVICE_UNAVAILABLE"):
                    await observe(b)
                assert not await registry.retire(a.user_id)
                one.in_use = lambda: True
            with pytest.raises(Fault, match="SERVICE_UNAVAILABLE"):
                await observe(b)
            one.in_use = lambda: False
            async with registry.lease(b) as two:
                assert two is not one and two.library_id != stamp
                assert two.store.root != one.store.root
                assert list(registry.slots) == [b.user_id]
                assert not list((two.cfg.data / "backups").iterdir())

        portal(c, inspect)
        ok(call(guest, other, "POST", "/auth/logout"), 204)

        async def revoked():
            with pytest.raises(Fault, match="SESSION_INVALID"):
                async with registry.lease(b):
                    pytest.fail("revoked actor acquired a lease")

        portal(c, revoked)


def remove_member(client, admin, guest):
    target = guest["user"]["id"]
    rows = ok(call(client, admin, "GET", "/admin/users"))["items"]
    revision = next(user["revision"] for user in rows if user["id"] == target)
    return ok(
        call(client, admin, "DELETE", "/admin/users/" + target, version=revision), 202
    )


@pytest.mark.parametrize("stage", ["draining", "detached"])
def test_frozen_erasure_waits_for_leases_and_resumes_after_fault(
    tmp_path, stage, monkeypatch
):
    clock = Clock()
    codes = []
    app = application(tmp_path, display_setup=codes.append, clock=clock)
    root = tmp_path / "state"
    with browser(app) as c:
        admin, password = first(c, codes)
        guest, view, _ = member(app, c, admin)
        _, other, _ = member(app, c, admin, "other@example.org")
        victim = view["user"]["id"]
        work: Workspaces = app.state.workspaces
        lease = work.registry.lease(actor(app, view))
        handle = portal(c, lease.__aenter__)
        assert handle.owner == victim
        home = paths.home(root, victim)
        lookup = paths.home(root, other["user"]["id"])
        before = inventory(lookup)
        for name in ("backups", "vault", "cache", "exports", "tmp", ".restore-stage"):
            folder = home / name
            folder.mkdir(mode=0o700, exist_ok=True)
            (folder / "private.bin").write_bytes(os.urandom(32))
        item = remove_member(c, admin, view)
        assert item["state"] == "pending_delete"
        denied(call(guest, view, "GET", "/auth/sessions"), 401, "SESSION_INVALID")
        clock.value += 7 * DAY - 1
        portal(c, work.scan)
        assert home.exists() and not work.record(victim)
        admin = ok(call(c, admin, "POST", "/auth/refresh"))
        admin = ok(call(c, admin, "POST", "/auth/reauth", {"password": password}))
        clock.value += 1
        portal(c, work.scan)
        job = work.record(victim)
        assert job["stage"] == "draining" and job["state"] == "purging"
        assert job["error_code"] == "WORKSPACE_BUSY" and home.is_dir()
        denied(
            call(
                c,
                admin,
                "POST",
                f"/admin/users/{victim}/undo-delete",
                version=item["revision"],
            ),
            409,
            "REVISION_CONFLICT",
        )
        invite = ok(call(c, admin, "POST", "/admin/invitations"), 201)["code"]
        denied(
            call(
                guest,
                bootstrap(guest),
                "POST",
                "/auth/register",
                cred(EMAIL, token(), invite_code=invite),
            ),
            422,
            "REGISTRATION_FAILED",
        )
        advance = work._advance

        async def fail(row, *args):
            if row["stage"] == stage:
                raise OSError(errno.ENOSPC, "injected")
            await advance(row, *args)

        monkeypatch.setattr(work, "_advance", fail)
        portal(c, lease.__aexit__, None, None, None)
        clock.value += 2
        portal(c, work.scan)
        job = work.record(victim)
        assert (
            job["stage"] == stage
            and job["state"] == "purging"
            and job["error_code"] == "STORAGE_LIMIT"
        )
        assert not home.exists()
        assert (root / ".curio-purge" / victim).exists() == (stage == "draining")
        assert before == inventory(lookup)
        assert not app.state.identity.db.execute(
            "SELECT 1 FROM deleted_users WHERE user_id=?", (victim,)
        ).fetchone()
    restarted = application(tmp_path, display_setup=codes.append, clock=clock)
    with browser(restarted) as c:
        db = restarted.state.identity.db
        assert not home.exists() and not (root / ".curio-purge" / victim).exists()
        assert (
            db.execute(
                "SELECT count(*) FROM deleted_users WHERE user_id=?", (victim,)
            ).fetchone()[0]
            == 1
        )
        assert not db.execute("SELECT id FROM users WHERE id=?", (victim,)).fetchone()
        assert not db.execute(
            "SELECT 1 FROM web_sessions WHERE user_id=?", (victim,)
        ).fetchone()
        assert not db.execute(
            "SELECT 1 FROM recovery_codes WHERE user_id=?", (victim,)
        ).fetchone()
        assert not db.execute(
            "SELECT 1 FROM invitations WHERE used_by=?", (victim,)
        ).fetchone()
        assert db.execute(
            "SELECT 1 FROM invitations WHERE used_at IS NOT NULL AND used_by IS NULL"
        ).fetchone()
        assert not restarted.state.workspaces.record(victim)
        joined = token()
        ok(
            call(
                c,
                bootstrap(c),
                "POST",
                "/auth/register",
                cred(EMAIL, joined, invite_code=invite),
            ),
            201,
        )
        new = login(c, EMAIL, joined)["user"]["id"]
        assert new != victim and not list((paths.home(root, new) / "backups").iterdir())
        assert not any(
            p.name == "private.bin" for p in paths.contents(paths.home(root, new))
        )
        assert len(codes) == 1


@pytest.mark.parametrize(
    "bad", ["symlink", "hardlink", "journal", "foreign", "file", "missing"]
)
def test_cold_recovery_rejects_one_bad_workspace_without_affecting_the_rest(
    tmp_path, bad
):
    codes = []
    app = application(tmp_path, display_setup=codes.append)
    root = tmp_path / "state"
    with browser(app) as c:
        admin, password = first(c, codes)
        _, user, personal = member(app, c, admin)
    owner = user["user"]["id"]
    home = paths.home(root, owner)
    good = paths.home(root, admin["user"]["id"])
    keep = tmp_path / "outside.bin"
    marker = os.urandom(20)
    keep.write_bytes(marker)
    if bad == "hardlink":
        os.link(keep, home / "exports" / "bad")
    if bad == "symlink":
        (home / "attachments" / "link").symlink_to(tmp_path, target_is_directory=True)
    if bad == "journal":
        (home / ".restore-journal.json").write_text("{}")
    if bad == "foreign":
        (home / SOURCE).write_bytes((good / SOURCE).read_bytes())
    if bad == "file":
        (home / "connections").rename(home / "saved")
        (home / "connections").write_bytes(marker)
    if bad == "missing":
        (home / SOURCE).unlink()
    app = application(tmp_path, display_setup=codes.append)
    with browser(app) as c:
        me = login(c, ADMIN, password)
        active = login(browser(app), EMAIL, personal)
        registry = app.state.workspaces.registry

        async def check():
            with pytest.raises(Fault, match="WORKSPACE_UNAVAILABLE"):
                async with registry.lease(actor(app, active)):
                    pytest.fail("opened damaged workspace")
            async with registry.lease(actor(app, me)) as handle:
                assert handle.owner == admin["user"]["id"]

        portal(c, check)
        assert keep.read_bytes() == marker and len(codes) == 1
        if bad == "missing":
            assert not (home / SOURCE).exists()


def test_setup_on_insufficient_free_space_is_accepted_once_and_resumes(tmp_path):
    codes = []
    cfg = Settings(data=tmp_path / "state", disk_reserve_bytes=10**18)
    app = application(tmp_path, settings=cfg, display_setup=codes.append)
    password = token()
    with browser(app) as client:
        assert ok(start(client, codes[0], password), 202)["state"] == "provisioning"
        job = app.state.identity.db.execute("select * from maintenance_jobs").fetchone()
        assert job["error_code"] == "STORAGE_LIMIT"
        assert not (cfg.data / "users").exists()
    app = application(tmp_path, display_setup=codes.append)
    with browser(app) as client:
        assert login(client, ADMIN, password)["user"]["id"] == job["user_id"]
        assert len(codes) == 1


@pytest.mark.parametrize("stage", ["snapshot", "stage", "verified", "installed"])
def test_abrupt_process_exit_after_writing_files_can_restart(tmp_path, stage):
    import subprocess
    import sys

    from db import ROOT
    from manage_identity import status

    root = tmp_path / "state"
    # The child is our own synthetic server. No live service, no real network.
    script = """
import os,sys
from pathlib import Path
from account_client import browser
from identity.security import token
from test_account_workspaces import start
from account_client import application
directory=Path(sys.argv[1])
codes=[]
app=application(directory,display_setup=codes.append)
work=app.state.workspaces
advance=work._advance
async def interrupt(row,*args):
    if row["stage"]==sys.argv[2]:
        os._exit(84)
    await advance(row,*args)
work._advance=interrupt
with browser(app) as c:
    start(c,codes[0],token())
    if work.tasks:
        async def finish():
            import asyncio
            await asyncio.gather(*list(work.tasks.values()))
        c.portal.call(finish)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), stage],
        cwd=ROOT,
        timeout=45,
        capture_output=True,
        check=False,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(str(ROOT / d) for d in ("src", "tests")),
            "CURIOTREE_DATA": str(root),
            "HOME": str(tmp_path),
            "USERPROFILE": str(tmp_path),
        },
    )
    assert result.returncode == 84
    assert not result.stdout
    status(root)
    app = application(tmp_path)
    with browser(app) as c:
        assert not bootstrap(c)["setup_required"]
        db = app.state.identity.db
        (owner,) = db.execute(
            "SELECT id FROM users WHERE role='admin' AND state='active'"
        ).fetchall()
        assert not db.execute("SELECT 1 FROM maintenance_jobs").fetchone()
        assert verify_owner(paths.home(root, owner[0]) / SOURCE, owner[0])


def test_status_never_initializes_or_prints_account_material(tmp_path, capsys):
    from identity.storage import StorageError
    from manage_identity import status

    root = tmp_path / "state"
    with pytest.raises(Fault):
        status(root)
    assert not root.exists()
    codes = []
    app = application(
        tmp_path,
        settings=Settings(data=root, disk_reserve_bytes=10**18),
        display_setup=codes.append,
    )
    with browser(app) as c:
        ok(start(c, codes[0], token()), 202)
        with pytest.raises(StorageError):
            status(root)
    status(root)
    message = capsys.readouterr().out
    assert "snapshot" in message and "STORAGE_LIMIT" in message
    assert not any(value in message for value in (str(root), codes[0], ADMIN))


def test_restart_completes_install_from_smaller_registry(tmp_path, monkeypatch):
    from personal_credentials import setup

    root = tmp_path / "state"
    codes = []
    password = token()
    app = application(tmp_path, display_setup=codes.append)
    work = app.state.workspaces
    advance = work._advance

    async def interrupt(row, *args):
        if row["stage"] == "installed":
            raise OSError(errno.ENOSPC, "interrupted before activation")
        await advance(row, *args)

    with monkeypatch.context() as patch:
        patch.setattr(work, "_advance", interrupt)
        patch.setattr(setup, "HARNESSES", ("codex",))
        with browser(app) as client:
            assert ok(start(client, codes[0], password), 202) == {
                "state": "provisioning"
            }
            owner = app.state.identity.db.execute("SELECT id FROM users").fetchone()[0]
            home = paths.home(root, owner)
            assert not (home / "connections/dsh").exists()
            receipt = (home / REPORT).read_bytes()
    revived = application(tmp_path)
    with browser(revived) as client:
        assert login(client, ADMIN, password)["user"]["id"] == owner
        assert not revived.state.workspaces.registry.blocked
        manifest = Vault(root, owner).list("dsh")
        assert not manifest.enabled and not manifest.connections
        assert (home / REPORT).read_bytes() == receipt


def test_pending_enrollment_retries_only_frozen_policy_and_id(tmp_path, monkeypatch):
    clock = Clock()
    codes = []
    app = application(tmp_path, display_setup=codes.append, clock=clock)
    root = tmp_path / "state"
    with browser(app) as c:
        admin, _ = first(c, codes)
        auth = app.state.identity
        # A pre-existing, enabled program is a personal default. There is
        # no running adapter here or authority to use a credential.
        with auth.store.transaction() as db:
            db.execute("UPDATE harness_policy SET enabled=1 WHERE harness_id='codex'")
        code = ok(call(c, admin, "POST", "/admin/invitations"), 201)["code"]
        password = token()
        guest = browser(app)
        registration = cred(EMAIL, password, invite_code=code)
        with monkeypatch.context() as blocked:

            def no_space(*args):
                raise OSError(errno.ENOSPC, "injected")

            blocked.setattr(Install, "stage", no_space)
            assert (
                ok(
                    call(
                        guest, bootstrap(guest), "POST", "/auth/register", registration
                    ),
                    202,
                )["state"]
                == "provisioning"
            )
        record = auth.db.execute(
            "SELECT id,state FROM users WHERE role='user'"
        ).fetchone()
        assert record["state"] == "provisioning"
        who = record["id"]
        policy = ok(call(c, admin, "GET", "/admin/policy"))
        policy = ok(
            call(
                c,
                admin,
                "PATCH",
                "/admin/harnesses/codex",
                {"enabled": False},
                version=policy["revision"],
            )
        )
        closed = ok(
            call(
                c,
                admin,
                "PATCH",
                "/admin/policy",
                {"user_access_enabled": False},
                version=policy["revision"],
            )
        )
        clock.value += 2
        portal(c, app.state.workspaces.scan)
        assert not app.state.workspaces.record(who)
        assert Vault(root, who).list("codex").enabled
        assert not Vault(root, who).list("opencode").enabled
        assert not Vault(root, who).list("codex").connections
        denied(
            call(
                guest,
                bootstrap(guest),
                "POST",
                "/auth/login",
                {"email": EMAIL, "password": password, "remember": True},
            ),
            401,
            "LOGIN_FAILED",
        )
        ok(
            call(
                c,
                admin,
                "PATCH",
                "/admin/policy",
                {"user_access_enabled": True},
                version=closed["revision"],
            )
        )
        denied(
            call(
                guest,
                bootstrap(guest),
                "POST",
                "/auth/register",
                dict(registration, email="other@example.org"),
            ),
            422,
            "REGISTRATION_FAILED",
        )
        assert login(guest, EMAIL, password)["user"]["id"] == who
        assert len(list((root / "users").iterdir())) == 2
