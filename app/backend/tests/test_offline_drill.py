"""MU-10. From app/backend run uv run --frozen pytest -q tests/test_offline_drill.py.

Only temporary instances and synthetic accounts. The reset exercise needs a POSIX
PTY. Both commands use the current backend interpreter and a private environment.
No provider processes, network listeners, host accounts or deployment keys.
"""

import asyncio
import json
import os
import select
import sqlite3
import subprocess
import sys
import time
from contextlib import AsyncExitStack, closing
from dataclasses import fields
from pathlib import Path

import httpx
import pytest
from account_client import application
from leased_client import Actor
from test_identity_races import ADMIN, MEMBER, devices, pair, visitors
from test_personal_connections import add, condition, key_body, site

from db import ROOT, uid
from identity.security import token
from personal_credentials import Vault, VaultError, keys
from workspaces.tasks import Grant, Target, Ticket


def confidential(data: bytes, forbidden):
    """Keep both the match and the transcript out of assertion diagnostics."""
    __tracebackhide__ = True
    if any(value in data for value in forbidden):
        pytest.fail("Unexpected private material in maintenance evidence")


class Operator:
    def __init__(self, root: Path, monkeypatch):
        self.base = root
        self.state = root / "state"
        self.media = root / "offline"
        self.media.mkdir(mode=0o700)
        home = root / "operator"
        home.mkdir(mode=0o700)
        self.key = home / "key.json"
        self.env = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_CONFIG_HOME": str(home / "config"),
            "APPDATA": str(home / "config"),
            "LOCALAPPDATA": str(home / "data"),
            "CURIO_DATA": str(self.state),
            keys.ENV: str(self.key),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for name in ("SYSTEMROOT", "WINDIR"):
            if name in os.environ:
                self.env[name] = os.environ[name]
        for name in list(os.environ):
            if name.startswith("CURIO_"):
                monkeypatch.delenv(name)
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        self.private = [ADMIN.encode(), MEMBER.encode(), b"$argon2"]
        self.output = bytearray()
        self.arguments = bytearray()

    def record(self, *values):
        self.private.extend(value.encode() for value in values)

    def audit(self):
        with closing(sqlite3.connect(self.state / "system.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            events = [
                dict(row)
                for row in db.execute("SELECT * FROM audit_events ORDER BY rowid")
            ]
        confidential(json.dumps(events).encode(), self.private)
        return events

    def check(self):
        confidential(
            bytes(self.output), [*self.private, os.fsencode(self.base), b"Traceback"]
        )
        confidential(bytes(self.arguments), self.private)
        confidential(json.dumps(self.env).encode(), self.private)

    def observe(self, proc):
        self.arguments.extend(b"\0".join(map(os.fsencode, proc.args)))
        if sys.platform == "linux":
            self.arguments.extend(Path(f"/proc/{proc.pid}/cmdline").read_bytes())

    def command(self, args, *, ok, message):
        with subprocess.Popen(
            [sys.executable, *args],
            cwd=ROOT / "src",
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
        ) as proc:
            try:
                self.observe(proc)
                stdout, stderr = proc.communicate(timeout=30)
            finally:
                if proc.poll() is None:
                    proc.kill()
        self.output.extend(stdout + stderr)
        self.check()
        if proc.returncode != (0 if ok else 1) or message.encode() not in (
            stdout if ok else stderr
        ):
            pytest.fail("Unexpected maintenance command outcome")

    def vault(self, action, backup=None, *, ok=True):
        args = ["-m", "personal_credentials", action, "--instance", str(self.state)]
        if backup:
            args.extend(["--backup", str(backup)])
        self.command(
            args,
            ok=ok,
            message="已核对 2 项加密授权" if ok else "未完成维护",
        )

    def reset(self, answers, *, ok, message):
        import pty
        import termios

        master, slave = pty.openpty()
        cmd = [sys.executable, "src/manage_identity.py", "reset-admin"]
        transcript = bytearray()
        try:
            with subprocess.Popen(
                cmd,
                cwd=ROOT,
                env=self.env,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                start_new_session=True,
            ) as proc:
                try:
                    self.observe(proc)
                    for prompt, answer in zip(
                        ("RESET", "15～128", "再次输入"), answers
                    ):
                        deadline = time.monotonic() + 30
                        while prompt.encode() not in transcript:
                            if select.select([master], [], [], 0.1)[0]:
                                transcript.extend(os.read(master, 4096))
                            elif proc.poll() is not None or time.monotonic() > deadline:
                                pytest.fail("Offline maintenance prompt absent")
                        self.observe(proc)
                        if prompt == "RESET" and answer == "CANCEL":
                            # An interactive operator also excludes another offline reader.
                            self.command(
                                ["manage_identity.py", "status"],
                                ok=False,
                                message="操作未完成",
                            )
                        if (
                            prompt != "RESET"
                            and termios.tcgetattr(slave)[3] & termios.ECHO
                        ):
                            pytest.fail("Password prompt has echo enabled")
                        os.write(master, answer.encode() + b"\n")
                    status = proc.wait(timeout=30)
                    while select.select([master], [], [], 0)[0]:
                        transcript.extend(os.read(master, 4096))
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            os.close(master)
            os.close(slave)
        self.output.extend(transcript)
        self.check()
        if status != (0 if ok else 1) or message.encode() not in transcript:
            pytest.fail("Unexpected reset-admin outcome")


@pytest.fixture
def operator(tmp_path, monkeypatch):
    return Operator(tmp_path, monkeypatch)


async def frozen_task(actor):
    await actor.patch_settings(
        {"confirm_selection": {"harness_id": "fake", **actor.combo}}
    )
    _, branch = await actor.tree()
    key = uid()
    run = await actor.submit(branch, "test", key=key)
    await actor.wait_jobs()
    assert (await actor.get("/runs/" + run["run_id"]))["status"] == "completed"
    row = await actor.jobs.db.read(
        lambda d: d.one("SELECT id,execution_json FROM requests WHERE key=?", key)
    )
    saved = json.loads(row["execution_json"])

    def target(data):
        if saved["role"] == "admin":
            return Target(**data)
        # The demo snapshot omits private binding details.
        picked = actor.app.state.gateway.tasks.target(
            actor.jobs, data["harness_id"], data["model"], data["purpose"]
        )
        assert list(picked.demo_versions) == data["demo_versions"]
        return picked

    return (
        Grant(**{field.name: saved[field.name] for field in fields(Grant)}),
        row["id"],
        tuple(target(item) for item in saved["targets"]),
    )


async def authorized(actor, frozen):
    # Re-check the actual stored task snapshot without re-dispatching a request.
    gateway = actor.app.state.gateway
    request = {
        "method": "POST",
        "path": "/api/v1/branches/example/questions",
        "headers": [],
    }
    async with gateway.capacity.request(request, actor.workspace):
        with closing(Ticket(gateway.tasks, actor.jobs, *frozen)) as ticket:
            ticket.scope()
            return ticket.valid()


@pytest.mark.skipif(
    os.name != "posix", reason="real interactive reset requires POSIX PTY"
)
async def test_offline_admin_reset_excludes_live_service_and_revokes_frozen_work(
    operator,
):
    old, new, different = token(), token(), token()
    codes = []
    app = application(operator.base, display_setup=codes.append)
    async with (
        app.router.lifespan_context(app),
        devices(app, 2) as (owner, tablet),
        AsyncExitStack() as stack,
    ):
        operator.record(old, new, different, codes[0])
        result = await owner.send(
            "/auth/setup", dict(setup_code=codes[0], email=ADMIN, **pair(old))
        )
        assert result.status_code == 201
        for device in (owner, tablet):
            assert (await device.login(ADMIN, old)).status_code == 200
        (guest,) = await stack.enter_async_context(visitors(app, owner, 1, fake=True))
        browsers = (owner, tablet, guest)
        admin = await Actor(app, owner).open()
        user = await Actor(app, guest).open()
        old_task, unaffected = await frozen_task(admin), await frozen_task(user)
        assert await authorized(admin, old_task) and await authorized(user, unaffected)
        saved = [
            (device.view, httpx.Cookies(device.client.cookies)) for device in browsers
        ]
        for view, cookies in saved:
            operator.record(view["csrf_token"], *cookies.values())
        await asyncio.to_thread(operator.reset, [], ok=False, message="操作未完成")
        assert await tablet.check() == "authenticated"
        assert await authorized(admin, old_task)
    operator.command(["manage_identity.py", "status"], ok=True, message="没有待处理")
    operator.command(
        ["manage_identity.py", "reset-admin"], ok=False, message="操作未完成"
    )
    operator.reset(["CANCEL"], ok=True, message="已取消")
    operator.reset(["RESET", new, different], ok=False, message="两次输入")
    operator.reset(["RESET", new, new], ok=True, message="旧会话已撤销")
    operator.audit()
    app = application(operator.base)
    async with (
        app.router.lifespan_context(app),
        devices(app, 2) as (owner, tablet),
        devices(app, 1, public=True) as (guest,),
    ):
        browsers = (owner, tablet, guest)
        for device, (view, cookies) in zip(browsers, saved, strict=True):
            device.view = view
            device.client.cookies.clear()
            device.client.cookies.update(cookies)
        assert (await owner.send("/auth/sessions", method="GET")).status_code == 401
        assert (await tablet.send("/auth/refresh")).status_code == 401
        assert await guest.check() == "authenticated"
        assert await owner.check() == "anonymous"
        assert (await owner.login(ADMIN, old)).status_code == 401
        assert (await owner.login(ADMIN, new)).status_code == 200
        restored = await Actor(app, owner).open()
        assert restored.id == admin.id
        assert not await authorized(restored, old_task)
        assert await authorized(await Actor(app, guest).open(), unaffected)
        new_task = await frozen_task(restored)
        assert new_task[0].task_epoch == old_task[0].task_epoch + 1
        assert await authorized(restored, new_task)
        db = app.state.identity.db
        events = db.execute(
            "SELECT target_id,result FROM audit_events WHERE event='admin.offline_reset' ORDER BY rowid"
        )
        assert [tuple(row) for row in events] == [
            (admin.id, "failed"),
            (admin.id, "ok"),
        ]
        assert (
            db.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]
            == 1
        )
        for view, _ in saved[:2]:
            row = app.state.identity.by_id(view["session"]["id"])
            assert row["revoke_reason"] == "password_changed"
            assert row["current_auth"] == row["auth_epoch"] + 1


def ring_ids(operator, path):
    ring = keys.read_ring(path)
    operator.record(*(keys.b64(value) for value in ring.values()))
    operator.record(*(value.hex() for value in ring.values()))
    operator.private.extend(ring.values())
    operator.check()
    return set(ring)


def reveal(vault, h, item):
    return vault.reveal(
        h,
        item.connection_id,
        expected_revision=item.revision,
        identity_version=item.identity_version,
        authorize=lambda current: current == item,
    )


def credentials(operator, accounts, *, error=None):
    refs = {}
    for owner, h, cid, secret in accounts:
        vault = Vault(operator.state, owner)
        item = next(c for c in vault.list(h).connections if c.connection_id == cid)
        assert item.connection_id == cid
        refs[cid] = item.credential_ref

        if error:
            with pytest.raises(VaultError) as failure:
                reveal(vault, h, item)
            assert failure.value.code == error
        elif reveal(vault, h, item) != (
            {"type": "api", "key": secret} if h == "opencode" else secret
        ):
            pytest.fail("Personal credential changed during maintenance")
    return refs


async def test_offline_cli_rotation_retirement_loss_and_verified_recovery(operator):
    initial, both, current = (
        operator.media / name for name in ("initial", "both", "current")
    )
    accounts = []
    harnesses = ("opencode", "dsh")
    async with site(operator.base, *harnesses, members=0) as (_, actor):
        for h in harnesses:
            secret = token()
            operator.record(
                secret, actor.view["user"]["email"], *actor.client.cookies.values()
            )
            result = await actor.request(
                "POST", add(h), key_body(h, secret), headers=condition(2)
            )
            (item,) = result["connections"]
            accounts.append((actor.id, h, item["id"], secret))
        await asyncio.to_thread(operator.vault, "backup", initial, ok=False)
        assert not initial.exists()
    before = credentials(operator, accounts)
    old_keys = ring_ids(operator, operator.key)
    operator.vault("verify")
    operator.vault("backup", initial)
    operator.vault("backup", initial, ok=False)
    assert ring_ids(operator, initial) == old_keys
    operator.vault("rotate", both)
    dual = ring_ids(operator, both)
    assert dual == ring_ids(operator, operator.key) and len(dual) == 2
    assert old_keys < dual
    after = credentials(operator, accounts)
    assert all(after[cid] != ref for cid, ref in before.items())
    operator.vault("verify")
    operator.vault("retire", initial, ok=False)
    assert ring_ids(operator, operator.key) == dual
    operator.vault("retire", both)
    assert ring_ids(operator, operator.key) == dual - old_keys
    operator.vault("backup", current)
    assert ring_ids(operator, current) == dual - old_keys
    operator.key.rename(operator.media / "held-aside")
    operator.vault("verify", ok=False)
    operator.vault("init", ok=False)
    operator.vault("recover", initial, ok=False)
    assert not operator.key.exists()
    assert credentials(operator, accounts, error="VAULT_UNAVAILABLE") == after
    keys.save_ring(operator.key, keys.read_ring(initial), new=True)
    operator.vault("verify", ok=False)
    operator.vault("recover", current, ok=False)
    assert ring_ids(operator, operator.key) == old_keys
    assert credentials(operator, accounts, error="VAULT_KEY_MISMATCH") == after
    operator.key.rename(operator.media / "wrong")
    operator.vault("recover", current)
    operator.vault("verify")
    assert ring_ids(operator, operator.key) == dual - old_keys
    assert credentials(operator, accounts) == after
    records = [
        (row["event"], row["result"], row["request_id"])
        for row in operator.audit()
        if row["event"].startswith("vault.")
    ]
    for start, finish in zip(records[::2], records[1::2], strict=True):
        assert start[0] == finish[0] and start[1] == "started" and start[2] == finish[2]
    outcomes = [(event, result) for event, result, _ in records[1::2]]
    assert outcomes.count(("vault.recover", "failed")) == 2
    for action in ("backup", "rotate", "retire", "recover", "verify"):
        assert ("vault." + action, "ok") in outcomes
    for file in operator.state.rglob("*"):
        if file.is_file():
            confidential(
                file.read_bytes(), [secret.encode() for _, _, _, secret in accounts]
            )
