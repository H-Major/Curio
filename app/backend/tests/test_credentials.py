import asyncio
import json
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

import codex
import credentials


def write_auth(path, token="old", last="2020-01-01T00:00:00Z"):
    path.write_text(
        json.dumps(
            {
                "tokens": {"refresh_token": token, "access_token": "access"},
                "last_refresh": last,
            }
        )
    )


def test_snapshot_and_due(tmp_path, monkeypatch):
    source = tmp_path / "auth.json"
    target = tmp_path / "copy"
    write_auth(source)
    credentials.snapshot(source, target)
    assert json.loads(target.read_bytes())["tokens"] == {
        "access_token": "access",
        "refresh_token": "",
    }
    assert credentials.refresh_due(source)
    assert not credentials.refresh_due(target, force=True)
    write_auth(source, last=datetime.now(UTC).isoformat())
    assert not credentials.refresh_due(source)
    assert credentials.refresh_due(source, force=True)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    assert not credentials.refresh_due(source, force=True)


async def test_cli_refresh_persists_once(tmp_path, monkeypatch, verified_programs):
    provider = codex.CodexAcpProvider()
    provider.selection = verified_programs
    path = tmp_path / "auth.json"
    provider.app_auth_file = provider.auth_file = path
    write_auth(path)
    revision = credentials.auth_revision(path)
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    script = """
import os,sys,json,pathlib
assert 'OPENAI_API_KEY' not in os.environ
auth = pathlib.Path(os.environ['CODEX_HOME'])/'auth.json'
assert pathlib.Path.cwd() != auth.parent
for method in ['initialize','account/read']:
    req = json.loads(input())
    assert req['method'] == method
    if method == 'account/read':
        assert req['params']['refreshToken']
        with (auth.parent/'calls').open('a') as f:
            f.write('1')
        auth.write_text('{"tokens":{"refresh_token":"rotated"}}')
    print('{"method":"event"}')
    print(json.dumps({'id':req['id'],'result':{}}),flush=True)
"""
    monkeypatch.setattr(
        type(verified_programs), "command", lambda self: [sys.executable, "-c", script]
    )
    assert all(await asyncio.gather(*(provider.rotate(revision) for _ in range(3))))
    assert (tmp_path / "calls").read_text() == "1"
    assert "rotated" in path.read_text()
    assert not await provider.rotate(credentials.auth_revision(path), force=True)


async def test_unauthorized_recovers_with_new_snapshot(
    tmp_path, monkeypatch, verified_programs
):
    provider = codex.CodexAcpProvider()
    provider.selection = verified_programs
    path = tmp_path / "auth.json"
    provider.app_auth_file = provider.auth_file = path
    write_auth(path, last=datetime.now(UTC).isoformat())
    attempts = []

    async def start(self, prefs):
        self.revision = credentials.auth_revision(path)
        self.cwd = tmp_path
        self.proc = SimpleNamespace(returncode=None)
        self.conn = SimpleNamespace(new_session=new_session)
        attempts.append(self.revision)

    async def new_session(**kwargs):
        if len(attempts) == 1:
            raise RuntimeError("workspace routing discovery unauthorized (401)")
        return SimpleNamespace(session_id="ok", model_dump=lambda **_: {})

    async def rotate(home, selection):
        assert selection is verified_programs
        write_auth(home / "auth.json", "updated", datetime.now(UTC).isoformat())

    async def close(self):
        self.proc.returncode = 0

    monkeypatch.setattr(codex.Client, "start", start)
    monkeypatch.setattr(codex.Client, "close", close)
    monkeypatch.setattr(codex, "refresh_account", rotate)
    assert await provider.open(True) == "ok"
    assert len(attempts) == 2 and attempts[0] != attempts[1]
    assert provider.valid("ok")


@pytest.mark.parametrize("host", [True, False])
async def test_rejected_login_preserves_credentials(
    tmp_path, monkeypatch, verified_programs, host
):
    provider = codex.CodexAcpProvider()
    provider.selection = verified_programs
    path = tmp_path / "auth.json"
    provider.auth_file = path
    if not host:
        provider.app_auth_file = path
    write_auth(path, last=datetime.now(UTC).isoformat())
    original = path.read_bytes()
    calls = []

    async def failed(home, selection):
        assert selection is verified_programs
        calls.append(home)
        raise TimeoutError

    async def reject(**kwargs):
        raise RuntimeError("Authentication required: unauthorized (401)")

    async def status():
        return SimpleNamespace(state="authenticated")

    async def client(search):
        return SimpleNamespace(
            search=search,
            cwd=tmp_path,
            revision=credentials.auth_revision(path),
            conn=SimpleNamespace(auth_status=status, new_session=reject),
        )

    monkeypatch.setattr(codex, "refresh_account", failed)
    monkeypatch.setattr(provider, "client", client)
    caps = await provider.check({"search_enabled": False})
    assert caps["auth_status"] == "unauthenticated"
    assert calls == ([] if host else [tmp_path])
    assert path.read_bytes() == original


async def test_refresh_after_dispatch_never_replays(
    tmp_path, monkeypatch, verified_programs
):
    provider = codex.CodexAcpProvider()
    provider.selection = verified_programs
    path = tmp_path / "auth.json"
    provider.app_auth_file = provider.auth_file = path
    write_auth(path)
    calls = []
    opts = [{"id": "model", "currentValue": "test"}]

    async def switch(*args):
        return opts

    async def prompt(**kwargs):
        calls.append("sent")
        raise RuntimeError("401 unauthorized")

    async def rotate(home, selection):
        assert selection is verified_programs
        write_auth(home / "auth.json", "rotated")

    client = codex.Client(False, provider)
    client.revision = credentials.auth_revision(path)
    client.conn = SimpleNamespace(prompt=prompt)
    provider.clients[False] = client
    provider.bindings["sid"] = (client, opts)
    monkeypatch.setattr(provider, "validate", lambda *args: None)
    monkeypatch.setattr(provider, "switch", switch)
    monkeypatch.setattr(codex, "refresh_account", rotate)
    with pytest.raises(codex.Fault) as error:
        await provider.generate("sid", "test", None, "hello", None, None, None)
    assert error.value.code == "CODEX_UNREACHABLE"
    assert calls == ["sent"]
    assert "rotated" in path.read_text()


async def test_timeout_backoff_retries_fresh_but_rejected_token(
    tmp_path, monkeypatch, verified_programs
):
    provider = codex.CodexAcpProvider()
    provider.selection = verified_programs
    path = tmp_path / "auth.json"
    provider.auth_file = provider.app_auth_file = path
    write_auth(path, last=datetime.now(UTC).isoformat())
    revision = credentials.auth_revision(path)

    async def timeout(home, selection):
        assert selection is verified_programs
        raise TimeoutError

    monkeypatch.setattr(codex, "refresh_account", timeout)
    assert not provider.rotation_due()
    assert not await provider.rotate(revision, force=True)
    assert not provider.rotation_due()
    provider.rotation_attempt = (revision, 0)
    assert provider.rotation_due()
    assert not await provider.rotate(revision)
    assert provider.rotation_retry == (revision, 120)
