"""Core identity material, bounded work, fake-clock limits and offline reset."""

import asyncio
import hashlib
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
from contextlib import ExitStack, closing

import pytest
from argon2 import PasswordHasher, Type, extract_parameters

from db import ROOT, Fault, uid
from identity.security import (
    Limiter,
    Passwords,
    RateLimit,
    digest,
    new_password,
    normalize_email,
    token,
)


def test_normalization_limits_and_aliases():
    assert normalize_email("  A.e+1@Sub.Example.TEST\n") == (
        "A.e+1@Sub.Example.TEST",
        "a.e+1@sub.example.test",
    )
    longest = "u" * 64 + "@" + "a" * 63 + "." + "b" * 63 + "." + "c" * 61
    assert len(longest) == 254
    assert normalize_email(longest) == (longest, longest)
    for invalid in (
        longest + "x",
        "",
        "a",
        "@example.test",
        ".a@example.test",
        "a.@example.test",
        "a..b@example.test",
        "a@a@a.test",
        "a b@example.test",
        "a@.test",
        "a@a-.test",
        "a@-b.test",
        "a@" + "x" * 64 + ".test",
        "a@a_b.test",
        "a@a.test.",
        "名@example.test",
        "u" * 65 + "@example.test",
    ):
        with pytest.raises(Fault) as exc:
            normalize_email(invalid)
        assert (exc.value.code, exc.value.status) == ("VALIDATION_ERROR", 422)


def test_nfc_password_bounds_and_offline_list(tmp_path, monkeypatch):
    email = "client+test@example.test"
    monkeypatch.delenv("CURIO_PASSWORD_BLOCKLIST", raising=False)
    short = "🧩ü" * 4
    assert new_password(email, short, short, registration=True) == short
    with pytest.raises(Fault):
        new_password(email, short[:-1], short[:-1], registration=True)
    for count in [15, 128]:
        raw = "🧩" * (count - 3) + " e\u0301 "
        normalized = "🧩" * (count - 3) + " é "
        assert new_password(email, raw, normalized) == normalized
    for invalid in [
        "🧩ü" * 7,
        "😁z" * 64 + "!",
        email.upper(),
        "Password12345678",
        "123456789012345",
        " " * 30,
    ]:
        with pytest.raises(Fault) as exc:
            new_password(email, invalid, invalid)
        assert (exc.value.code, exc.value.status) == ("VALIDATION_ERROR", 422)
    with pytest.raises(Fault):
        new_password(email, "a" * 14 + "b", "a" * 14 + "B")
    path = tmp_path / "blocklist"
    sample = token()
    path.write_text(hashlib.sha256(sample.encode()).hexdigest() + "\n")
    monkeypatch.setenv("CURIO_PASSWORD_BLOCKLIST", str(path))
    with pytest.raises(Fault) as invalid:
        new_password(email, sample, sample)
    assert invalid.value.code == "VALIDATION_ERROR"
    assert new_password(email, sample + " ", sample + " ") == sample + " "
    path.write_text("invalid")
    with pytest.raises(Fault) as unavailable:
        new_password(email, sample, sample)
    assert unavailable.value.status == 503


def test_secret_shapes_are_canonical_and_purpose_bound():
    values = [token() for _ in range(1024)]
    assert len(set(values)) == 1024
    assert all(len(v) == 43 and len(digest("invite", v)) == 32 for v in values)
    value = values[0]
    assert digest("invite", value) != digest("setup", value)
    for invalid in ["", value[:-1], value + "=", value[:-1] + "B", "+" + value[1:]]:
        assert digest("setup", invalid) == b""


async def test_password_hash_and_unknown_verify():
    value = " e\u0301" + token()
    normalized = new_password("a@example.test", value, value)
    with closing(Passwords()) as pool:
        phc = await pool.hash(normalized)
        assert await pool.hash(normalized) != phc
        params = extract_parameters(phc)
        assert (
            params.type,
            params.memory_cost,
            params.time_cost,
            params.parallelism,
        ) == (Type.ID, 65536, 3, 1)
        assert await pool.verify(phc, value) == (True, None)
        assert await pool.verify(phc, value.strip()) == (False, None)
        assert await pool.verify(None, value) == (False, None)
        assert await pool.verify("malformed", value) == (False, None)
        old = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1).hash(
            normalized
        )
        valid, newer = await pool.verify(old, value)
        assert valid and newer and newer != phc and extract_parameters(newer) == params


async def test_cancelled_waiter_does_not_free_hash_slot(monkeypatch):
    released = threading.Event()
    entered = threading.Barrier(3)
    workers = set()

    def stalled(self, value):
        ident = threading.get_ident()
        if ident not in workers:
            workers.add(ident)
            entered.wait(timeout=10)
        assert released.wait(timeout=10)
        return "done"

    with closing(Passwords()) as pool:
        monkeypatch.setattr(PasswordHasher, "hash", stalled)
        jobs = [asyncio.create_task(pool.hash("test")) for _ in range(10)]
        try:
            await asyncio.to_thread(entered.wait, 10)
            assert len(workers) == 2
            with pytest.raises(RateLimit):
                await pool.hash("overflow")
            jobs[0].cancel()
            jobs[-1].cancel()
            await asyncio.gather(jobs[0], jobs[-1], return_exceptions=True)
            with pytest.raises(RateLimit):
                await pool.hash("overflow")
        finally:
            released.set()
            await asyncio.gather(*jobs, return_exceptions=True)
        assert await pool.hash("again") == "done"


def test_sliding_limits_and_control_reserve():
    now = 1.0
    limiter = Limiter(secrets.token_bytes(32), lambda: now)
    for i in range(30):
        limiter.auth("local", "trusted")
    for i in range(100):
        with pytest.raises(RateLimit):
            limiter.auth("local", "trusted")
    for i in range(90):
        limiter.auth("public")
    with pytest.raises(RateLimit) as error:
        limiter.auth("other")
    assert (error.value.code, error.value.status, error.value.retry_after) == (
        "RATE_LIMITED",
        429,
        60,
    )
    now += 59.5
    with pytest.raises(RateLimit) as near:
        limiter.auth("local")
    assert near.value.retry_after == 1
    now += 0.5
    limiter.auth("local")
    for count, span, check in [
        (2400, 60, lambda: limiter.probe("local")),
        (30, 3600, lambda: limiter.issue("m", "invite")),
        (30, 3600, lambda: limiter.issue("m", "recovery")),
        (10, 1, lambda: limiter.request("c", "ws")),
    ]:
        for _ in range(count):
            check()
        with pytest.raises(RateLimit) as exc:
            check()
        assert exc.value.retry_after == span
        now += span
        check()
    for _ in range(600):
        limiter.request("u", "read")
    for _ in range(120):
        limiter.request("u", "write")
    for kind in ("read", "write"):
        with pytest.raises(RateLimit):
            limiter.request("u", kind)
    limiter.request("other", "write")
    limiter.request("u", "control")


def test_failure_windows_and_concurrency():
    now = 10.0
    limiter = Limiter(secrets.token_bytes(32), lambda: now)
    email = "nonexistent@example.test"

    def fail(email):
        with pytest.raises(Fault) as exc, limiter.attempt(email):
            raise Fault("LOGIN_FAILED", 401)
        assert exc.value.status == 401

    with ExitStack() as held:
        for _ in range(5):
            held.enter_context(limiter.attempt(email))
        with pytest.raises(RateLimit), limiter.attempt(email):
            pytest.fail()
    for _ in range(5):
        fail(email)
        fail(None)
    assert email not in repr(limiter._windows)
    with pytest.raises(RateLimit) as e, limiter.attempt(None):
        pytest.fail()
    assert e.value.retry_after == 600
    for delay in (30, 60, 120, 240):
        with pytest.raises(RateLimit) as e, limiter.attempt(email):
            pytest.fail()
        assert e.value.retry_after == delay
        now += delay
        fail(email)
    now = 610
    with limiter.attempt(None):
        pass
    with limiter.attempt("a@example.test"):
        pass
    now += 900
    with limiter.attempt(email):
        pass


def test_window_bound_and_control_recovery():
    now = 1.0
    limiter = Limiter(secrets.token_bytes(32), lambda: now)
    for index in range(15360):
        limiter.request(str(index), "write")
    with pytest.raises(RateLimit):
        limiter.request("unseen", "write")
    limiter.request("unseen", "control")
    now += 60
    limiter.request("unseen", "write")
    assert len(limiter._windows) == 1


def _seed(root):
    from identity.storage import SystemStore

    with closing(SystemStore(root).open()) as store, store.transaction() as db:
        for role in ("admin", "user"):
            email = role + "@example.test"
            db.execute(
                """INSERT INTO users(id,email,email_key,password_hash,role,state,created_at,password_changed_at)
                    VALUES(?,?,?,'old',?,'active',1,1)""",
                (role, email, email, role),
            )
            db.execute(
                """INSERT INTO web_sessions(id,user_id,access_digest,refresh_digest,auth_epoch,
                    access_epoch,remember,entry,site,device,created_at,last_active_at,reauth_at,
                    access_expires_at,idle_expires_at,absolute_expires_at)
                    VALUES(?,?,?,?,1,1,1,'local','localhost','desktop',1,1,1,9999999999,9999999999,9999999999)""",
                (uid(), role, secrets.token_bytes(32), secrets.token_bytes(32)),
            )


def test_reset_admin_no_noninteractive_or_missing_instances(tmp_path, monkeypatch):
    import manage_identity

    env = {**os.environ, "CURIO_DATA": str(tmp_path)}
    for args in [[], ["unacceptable-argument"]]:
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "src/manage_identity.py"),
                "reset-admin",
                *args,
            ],
            env=env,
            input="RESET\n",
            text=True,
            capture_output=True,
            check=False,
            timeout=10,
        )
        assert result.returncode != 0
        assert "unacceptable-argument" not in result.stderr
        assert str(tmp_path) not in result.stderr
    for handle in [sys.stdin, sys.stdout, sys.stderr]:
        monkeypatch.setattr(handle, "isatty", lambda: True)
    with pytest.raises(Fault) as failure:
        manage_identity.reset_admin(tmp_path)
    assert failure.value.code == "INVALID_INSTANCE"
    assert not list(tmp_path.iterdir())


def test_reset_admin_lock_cancel_and_audit_rollback(tmp_path, monkeypatch):
    import manage_identity
    from identity.storage import StorageError, SystemStore

    root = tmp_path / "isolated"
    _seed(root)
    for handle in (sys.stdin, sys.stdout, sys.stderr):
        monkeypatch.setattr(handle, "isatty", lambda: True)
    with closing(SystemStore(root).open()), pytest.raises(StorageError):
        manage_identity.reset_admin(root)

    original = manage_identity.audit

    def reject_success(db, *args, **kwargs):
        if "result" not in kwargs:
            db.execute("""CREATE TEMP TRIGGER refuse_success BEFORE INSERT ON audit_events
                WHEN NEW.result='ok' BEGIN SELECT RAISE(ABORT, 'unwritable'); END""")
        original(db, *args, **kwargs)

    monkeypatch.setattr(manage_identity, "audit", reject_success)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    manage_identity.reset_admin(root)
    monkeypatch.setattr("builtins.input", lambda _: "RESET")
    value = token()
    monkeypatch.setattr(manage_identity.getpass, "getpass", lambda _: value)
    with pytest.raises(sqlite3.IntegrityError):
        manage_identity.reset_admin(root)
    with closing(SystemStore(root).open()) as store:
        size = store.db.execute(
            "SELECT COUNT(*) FROM users WHERE password_hash='old' AND auth_epoch=1"
        ).fetchone()
        assert size[0] == 2
        assert not store.db.execute(
            "SELECT * FROM web_sessions WHERE revoked_at IS NOT NULL"
        ).fetchall()
        assert (
            store.db.execute("SELECT result FROM audit_events").fetchone()[0]
            == "failed"
        )


def _pty_reset(root, password):
    import pty
    import select

    master, slave = pty.openpty()
    env = {**os.environ, "CURIO_DATA": str(root), "PYTHONIOENCODING": "utf-8"}
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "src/manage_identity.py"), "reset-admin"],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        start_new_session=True,
    )
    try:
        output = b""
        for prompt, answer in (
            ("RESET", "RESET"),
            ("15～128", password),
            ("再次输入", password),
        ):
            while prompt.encode() not in output:
                assert select.select([master], [], [], 10)[0], (
                    "maintenance prompt absent"
                )
                output += os.read(master, 4096)
            os.write(master, answer.encode() + b"\n")
        assert process.wait(timeout=10) == 0
        while select.select([master], [], [], 0)[0]:
            output += os.read(master, 4096)
        assert "旧会话已撤销" in output.decode()
        assert password.encode() not in output
        assert b"admin@example.test" not in output
    finally:
        os.close(slave)
        os.close(master)
        if process.poll() is None:
            process.kill()
            process.wait()


def test_reset_admin_interactive_changes_only_admin(tmp_path, monkeypatch):
    from identity.storage import SystemStore

    root = tmp_path / "isolated"
    _seed(root)
    password = token()
    if sys.platform == "win32":
        import manage_identity

        for handle in (sys.stdin, sys.stdout, sys.stderr):
            monkeypatch.setattr(handle, "isatty", lambda: True)
        monkeypatch.setattr("builtins.input", lambda _: "RESET")
        monkeypatch.setattr(manage_identity.getpass, "getpass", lambda _: password)
        manage_identity.reset_admin(root)
    else:
        _pty_reset(root, password)
    with closing(SystemStore(root).open()) as store:

        def state(role):
            return store.db.execute(
                """SELECT password_hash, users.auth_epoch, task_epoch, revision, revoked_at
                   FROM users JOIN web_sessions ON web_sessions.user_id=users.id WHERE role=?""",
                (role,),
            ).fetchone()

        account = state("admin")
        assert PasswordHasher().verify(account[0], password)
        assert tuple(account[1:4]) == (2, 2, 2) and account[4] is not None
        assert tuple(state("user")) == ("old", 1, 1, 1, None)
        audit = store.db.execute(
            "SELECT event,result,target_id FROM audit_events"
        ).fetchall()
        assert [tuple(row) for row in audit] == [("admin.offline_reset", "ok", "admin")]
