"""Managed localhost certificates. No test can write the real browser trust store."""

import asyncio
import base64
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI, Response, WebSocket
from test_listeners import issue
from websockets.asyncio.client import connect

import listeners
import local_https
import local_trust
import main
from identity.storage import StorageError
from listeners import LaunchError, bind, serve
from local_https import ManagedHTTPS


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("CURIOTREE_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(
        local_trust, "_run", lambda *_a, **_k: pytest.fail("real trust command")
    )
    monkeypatch.setattr(sys, "argv", ["main.py"])


@pytest.fixture
def managed(tmp_path, monkeypatch):
    store = set()
    events = []

    def trust(action, folder, der):
        issuer = x509.load_pem_x509_certificate((folder / "issuer.pem").read_bytes())
        assert issuer.public_bytes(serialization.Encoding.DER) == der
        events.append(action)
        if action == "add":
            store.add(der)
        elif action == "remove":
            store.discard(der)
        return der in store

    monkeypatch.setattr(local_https, "trust", trust)
    return ManagedHTTPS(tmp_path / "separate"), store, events


def current(manager):
    return manager.root / json.loads(manager.state.read_bytes())["slot"].split(":")[0]


def test_empty_shell_and_stop(tmp_path, monkeypatch, managed):
    legacy = tmp_path / "old"
    legacy.write_bytes(b"old")
    captured = []
    monkeypatch.setattr(main, "run_service", lambda *a, **k: captured.append((a, k)))
    main.main()
    (settings, control, _), options = captured[0]
    assert settings.data == tmp_path / ".curiotree-local/instance"
    assert control == settings.data / ".launcher"
    assert options["managed"].root.parent == settings.data.parent / "https"
    assert managed[2] == ["add"]
    monkeypatch.delenv("CURIOTREE_DATA")
    monkeypatch.setattr(sys, "argv", ["main.py", "--stop"])
    main.main()
    assert managed[2] == ["add"] and legacy.read_bytes() == b"old"


@pytest.mark.parametrize(
    "key,value",
    [
        ("CURIOTREE_UPGRADE_LEGACY", "true"),
        ("CURIOTREE_TUNNEL_PORT", "9000"),
        ("CURIOTREE_DATA", "relative"),
    ],
)
def test_no_implicit_migration_tunnel_or_relative_directory(
    monkeypatch, managed, key, value
):
    monkeypatch.setenv(key, value)
    with pytest.raises(LaunchError, match="CURIOTREE_DATA"):
        main.main()
    assert managed[2] == []


@pytest.mark.parametrize("key", ["CERT", "KEY", "CA"])
@pytest.mark.parametrize("value", ["", "/invalid"])
def test_partial_manual_never_triggers_auto(monkeypatch, managed, key, value):
    monkeypatch.setenv("CURIOTREE_TLS_" + key, value)
    with pytest.raises(LaunchError, match="手动 HTTPS"):
        main.main()
    assert not managed[2]


def test_manual_takes_priority_even_when_managed_exists(monkeypatch, tmp_path, managed):
    manager, _, events = managed
    manager.load()
    monkeypatch.setenv("CURIOTREE_DATA", str(tmp_path / "separate"))
    for key, value in issue(tmp_path).items():
        monkeypatch.setenv(key, value)
    captured = []
    monkeypatch.setattr(
        main, "run_service", lambda *a, **k: captured.append(k["managed"])
    )
    main.main()
    assert captured == [None]
    issue(tmp_path, expired=True)
    with pytest.raises(LaunchError):
        main.main()
    assert events == ["add"]


def test_scoped_lifetime_and_private_material(managed):
    manager, store, events = managed
    manager.load()
    folder = current(manager)
    assert {p.name for p in folder.iterdir()} == {
        "localhost-key.pem",
        "localhost.pem",
        "issuer.pem",
    }
    if os.name != "nt":
        for path in (manager.root, manager.state, folder, *folder.iterdir()):
            assert path.stat().st_mode & 0o077 == 0
    issuer = x509.load_der_x509_certificate(next(iter(store)))
    assert (
        issuer.extensions.get_extension_for_class(
            x509.BasicConstraints
        ).value.path_length
        == 0
    )
    assert issuer.extensions.get_extension_for_class(
        x509.NameConstraints
    ).value.permitted_subtrees == [x509.DNSName("localhost")]
    leaf = x509.load_pem_x509_certificate((folder / "localhost.pem").read_bytes())
    leaf.verify_directly_issued_by(issuer)
    assert not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert list(
        leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ) == [x509.DNSName("localhost")]
    assert (
        timedelta(days=364)
        < leaf.not_valid_after_utc - datetime.now(UTC)
        <= timedelta(days=365)
    )
    manager.load(active_only=True)
    manager.renew()
    assert events == ["add"]
    manager.load()
    assert current(manager) == folder and events == ["add", "check"]
    store.clear()
    manager.load()
    assert current(manager) != folder and not folder.exists()
    assert (
        len(store) == 1 and issuer.public_bytes(serialization.Encoding.DER) not in store
    )


def test_broken_private_key_or_state_never_imported(managed, tmp_path):
    manager, _, events = managed
    manager.load()
    key = current(manager) / "localhost-key.pem"
    os.link(key, tmp_path / "alias")
    with pytest.raises((LaunchError, StorageError)):
        manager.load()
    manager.state.write_text('{"slot":"../../outside"}')
    with pytest.raises(LaunchError):
        manager.load()
    assert events == ["add"]


def test_issuer_replaced_on_disk_is_not_trusted(managed, tmp_path):
    manager, _, events = managed
    manager.load()
    folder = current(manager)
    issue(tmp_path)
    (folder / "issuer.pem").write_bytes((tmp_path / "ca").read_bytes())
    with pytest.raises(LaunchError):
        manager.load()
    assert events == ["add"]


def test_rejected_trust_and_failed_publish_are_retryable(managed, monkeypatch):
    manager, store, _ = managed
    with monkeypatch.context() as patch:
        patch.setattr(
            local_https,
            "trust",
            lambda *_: (_ for _ in ()).throw(LaunchError("denied")),
        )
        with pytest.raises(LaunchError, match="denied"):
            manager.load()
    assert not list(manager.root.iterdir())
    manager.load()
    folder = current(manager)
    original = store.copy()
    with monkeypatch.context() as patch:
        patch.setattr(local_https, "RENEW_BEFORE", timedelta(days=370))
        patch.setattr(
            local_https, "write_private", lambda *_: (_ for _ in ()).throw(OSError())
        )
        manager.renew()
        assert current(manager) == folder and store == original
        assert list(manager.root.glob("site-*")) == [folder]
    manager.load()


def test_expired_automatic_identity_renews_before_handshake(managed, monkeypatch):
    manager, store, _ = managed
    manager.load()
    original = current(manager)
    old_clock = datetime.now(UTC) - timedelta(days=367)
    for path in original.iterdir():
        path.unlink()
    issuer = local_https._issue(original, old_clock)
    digest = issuer.fingerprint(local_https.hashes.SHA256()).hex()
    manager.state.write_text(json.dumps({"slot": original.name + ":" + digest}))
    store.clear()
    store.add(issuer.public_bytes(serialization.Encoding.DER))
    manager.load()
    assert not original.exists() and len(store) == 1


async def test_live_renewal_keeps_wss_and_switches_new_handshakes(
    managed, monkeypatch, unused_tcp_port
):
    manager, _, events = managed
    tls = manager.load()
    manager.attach(tls)
    app = FastAPI()
    started = asyncio.Event()
    stop = asyncio.Event()

    @app.get("/api/v1/health/ready")
    def ready():
        return Response(status_code=204)

    @app.websocket("/socket")
    async def echo(ws: WebSocket):
        await ws.accept()
        await ws.send_text(await ws.receive_text())
        await ws.close()

    monkeypatch.setattr(listeners, "RENEWAL_CHECK_SECONDS", 0.1)
    with bind(unused_tcp_port) as local:
        task = asyncio.create_task(
            serve(app, local, None, tls, started.set, stop.is_set, renew=manager.renew)
        )
        try:
            await asyncio.wait_for(started.wait(), 10)
            async with connect(
                f"wss://localhost:{unused_tcp_port}/socket", ssl=tls.client, proxy=None
            ) as ws:
                monkeypatch.setattr(local_https, "RENEW_BEFORE", timedelta(days=370))
                async with asyncio.timeout(5):
                    while "remove" not in events:
                        await asyncio.sleep(0.01)
                monkeypatch.setattr(local_https, "RENEW_BEFORE", timedelta(days=30))
                new = manager.load(active_only=True)
                assert await asyncio.to_thread(new.ready, unused_tcp_port)
                assert not await asyncio.to_thread(tls.ready, unused_tcp_port)
                await ws.send("still open")
                assert await ws.recv() == "still open"
        finally:
            stop.set()
            await task


def test_windows_wsl_only_public_der_in_current_user_store(monkeypatch, tmp_path):
    monkeypatch.setattr(local_trust, "windows_shell", lambda: "powershell.exe")

    def run(args, *, content):
        assert "CurrentUser" in args[-1] and "LocalMachine" not in args[-1]
        assert "-NonInteractive" in args and "-NoProfile" in args
        assert base64.b64decode(content) == b"public"
        assert str(tmp_path) not in str(args)
        return subprocess.CompletedProcess(args, 0, b"present")

    monkeypatch.setattr(local_trust, "_run", run)
    assert local_trust.trust("add", tmp_path, b"public")
    with pytest.raises(LaunchError):
        local_trust.trust("remove", tmp_path, b"public")


def test_macos_limited_to_login_keychain_and_localhost(monkeypatch, tmp_path):
    calls = []

    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b'"/private/login.keychain-db"')

    monkeypatch.setattr(local_trust, "_run", run)
    assert local_trust._mac("add", tmp_path)
    assert all(
        "-d" not in args and "-s" in args and "localhost" in args and "ssl" in args
        for args in calls[1:]
    )
    assert "/private/login.keychain-db" in calls[1]
    assert "-L" in calls[2]


def test_probe_only_reads_current_public_issuer(tmp_path, managed, monkeypatch):
    manager, store, events = managed
    monkeypatch.setenv("CURIOTREE_DATA", str(tmp_path / "separate"))
    with pytest.raises(LaunchError):
        manager.load(active_only=True)
    assert not manager.state.exists()
    manager.load()
    assert local_https.probe_context().get_ca_certs(binary_form=True) == list(store)
    assert events == ["add"]


def test_isolated_directories_and_no_trust_for_overlapping_roots(tmp_path, managed):
    manager, store, events = managed
    other = ManagedHTTPS(tmp_path / "another")
    manager.load()
    other.load()
    assert current(manager) != current(other)
    assert len(store) == 2
    with pytest.raises(LaunchError):
        ManagedHTTPS(tmp_path)
    with pytest.raises(LaunchError):
        ManagedHTTPS(manager.root / "instance")
    assert events == ["add", "add"]


def test_nss_exact_identity_and_ssl_only(tmp_path, monkeypatch):
    db = tmp_path / ".local/share/pki/nssdb"
    db.mkdir(parents=True)
    (db / "cert9.db").touch()
    calls = []
    material = b"fresh"

    def run(args, *, content=b""):
        assert args[1:3] == ["-d", "sql:" + str(db)]
        calls.append(args)
        answer = b""
        if "-A" in args:
            assert args[-2:] == ["-t", "C,,"] and content == b"fresh"
        if "-L" in args:
            answer = material if "-r" in args else calls[0][5].encode() + b" C,,\n"
        return subprocess.CompletedProcess(args, 0, answer)

    monkeypatch.setattr(local_trust.shutil, "which", lambda _name: "certutil")
    monkeypatch.setattr(local_trust, "_run", run)
    assert local_trust._nss("add", b"fresh")
    material = b"unexpected"
    with pytest.raises(LaunchError):
        local_trust._nss("remove", b"fresh")
    assert not any("-D" in command for command in calls)
    material = b"fresh"
    assert not local_trust._nss("remove", b"fresh")
    assert "-D" in calls[-1] and calls[-1][-1] == calls[0][5]
