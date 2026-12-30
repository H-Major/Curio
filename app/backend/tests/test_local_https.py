"""Managed localhost certificates. No test can write the real browser trust store."""

import asyncio
import base64
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi import FastAPI, Request, Response, WebSocket
from test_listeners import issue
from websockets.asyncio.client import connect

import listeners
import local_https
import local_trust
import main
from db import ROOT
from identity.storage import StorageError
from listeners import DEVELOPMENT_HOST, LaunchError, LocalTLS, bind, serve
from local_https import ManagedHTTPS


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("CURIO_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CURIO_HTTPS", "on")
    monkeypatch.setattr(
        local_trust, "_run", lambda *_a, **_k: pytest.fail("real trust command")
    )
    monkeypatch.setattr(sys, "argv", ["main.py"])


@pytest.fixture
def managed(tmp_path, monkeypatch):
    store = set()
    events = []

    def trust(action, folder, der, hostname):
        assert (folder / f"{hostname}.pem").is_file()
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


def test_no_implicit_tunnel_in_either_mode(tmp_path):
    settings = local_https.launch_settings("development")
    assert settings.data == tmp_path / ".curio-local/instance"
    assert local_https.tunnel_port(settings) is None
    assert local_https.tunnel_port(local_https.launch_settings()) is None


def test_saved_tunnel_port_precedence_and_corrupt_fallback(tmp_path, monkeypatch):
    settings = local_https.launch_settings("development")
    path = settings.data / "tunnel-port.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"port": 8001}')
    assert local_https.tunnel_port(settings) == 8001
    # Saved file port works on default instance without requiring CURIO_DATA env.
    monkeypatch.delenv("CURIO_DATA", raising=False)
    assert local_https.tunnel_port(local_https.launch_settings("development")) == 8001
    monkeypatch.setenv("CURIO_TUNNEL_PORT", "8002")
    monkeypatch.setenv("CURIO_DATA", str(settings.data))
    assert local_https.tunnel_port(settings) == 8002
    monkeypatch.setenv("CURIO_TUNNEL_PORT", "off")
    assert local_https.tunnel_port(settings) is None
    monkeypatch.delenv("CURIO_TUNNEL_PORT")
    path.write_text('{"port": "bad"}')
    assert local_https.tunnel_port(settings) is None
    monkeypatch.delenv("CURIO_HTTPS")
    path.write_text('{"port": 8001}')
    assert local_https.tunnel_port(local_https.launch_settings("development")) is None


@pytest.mark.parametrize("mode", ["production", "development"])
def test_default_http_ignores_tls_and_remote_settings(tmp_path, monkeypatch, mode):
    monkeypatch.delenv("CURIO_HTTPS")
    monkeypatch.setenv("CURIO_TUNNEL_PORT", "8001")
    monkeypatch.setenv("CURIO_TLS_CERT", "/unused")
    monkeypatch.setenv("CURIO_DEV_TLS_KEY", "/unused")
    monkeypatch.setattr(sys, "argv", ["main.py", "--launcher", "--mode", mode])
    captured = []
    monkeypatch.setattr(main, "run_service", lambda *a, **k: captured.append((a, k)))
    main.main()
    (settings, _, site), options = captured[0]
    assert not settings.https and not site.https and options["managed"] is None
    assert local_https.tunnel_port(settings) is None
    assert not (tmp_path / ".curio-local/https").exists()


def test_invalid_protocol_does_not_fall_back(monkeypatch):
    monkeypatch.setenv("CURIO_HTTPS", "typo")
    with pytest.raises(LaunchError, match="CURIO_HTTPS"):
        main.main()


def test_empty_shell_and_stop(tmp_path, monkeypatch, managed):
    legacy = tmp_path / "old"
    legacy.write_bytes(b"old")
    captured = []
    monkeypatch.setattr(main, "run_service", lambda *a, **k: captured.append((a, k)))
    main.main()
    (settings, control, _), options = captured[0]
    assert settings.data == tmp_path / ".curio-local/instance"
    assert control == settings.data / ".launcher"
    assert options["managed"].root.parent == settings.data.parent / "https"
    assert managed[2] == ["add"]
    monkeypatch.delenv("CURIO_DATA")
    monkeypatch.setattr(sys, "argv", ["main.py", "--stop"])
    main.main()
    assert managed[2] == ["add"] and legacy.read_bytes() == b"old"


@pytest.mark.parametrize(
    "key,value",
    [
        ("CURIO_TUNNEL_PORT", "9000"),
        ("CURIO_DATA", "relative"),
    ],
)
def test_no_implicit_tunnel_or_relative_directory(
    monkeypatch, managed, key, value
):
    monkeypatch.setenv(key, value)
    with pytest.raises(LaunchError, match="CURIO_DATA"):
        main.main()
    assert managed[2] == []


@pytest.mark.parametrize("key", ["CERT", "KEY", "CA"])
@pytest.mark.parametrize("value", ["", "/invalid"])
def test_partial_manual_never_triggers_auto(monkeypatch, managed, key, value):
    monkeypatch.setenv("CURIO_TLS_" + key, value)
    with pytest.raises(LaunchError, match="手动 HTTPS"):
        main.main()
    assert not managed[2]


def test_manual_takes_priority_even_when_managed_exists(monkeypatch, tmp_path, managed):
    manager, _, events = managed
    manager.load()
    monkeypatch.setenv("CURIO_DATA", str(tmp_path / "separate"))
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
    normal = local_https.trust

    def reject_add(action, *args):
        if action == "add":
            raise LaunchError("denied")
        return normal(action, *args)

    with monkeypatch.context() as patch:
        patch.setattr(local_https, "trust", reject_add)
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


@pytest.mark.parametrize("publish", [False, True])
def test_failed_retirement_keeps_public_evidence_only(managed, monkeypatch, publish):
    manager, store, _ = managed
    manager.load()
    original = current(manager)
    original_issuer = next(iter(store))
    normal = local_https.trust

    def blocked(action, folder, der, hostname):
        if action == "remove":
            raise LaunchError("cancelled")
        return normal(action, folder, der, hostname)

    monkeypatch.setattr(local_https, "trust", blocked)
    monkeypatch.setattr(local_https, "RENEW_BEFORE", timedelta(days=370))
    if not publish:

        def interrupted(*_):
            raise OSError("publication interrupted")

        monkeypatch.setattr(local_https, "write_private", interrupted)
    manager.renew()
    assert len(store) == 2
    active = current(manager)
    assert (active != original) is publish
    assert (active / manager.key).is_file()
    (retired,) = (p for p in manager.root.glob("site-*") if p != active)
    assert not (retired / manager.key).exists()
    issuer = x509.load_pem_x509_certificate((retired / "issuer.pem").read_bytes())
    der = issuer.public_bytes(serialization.Encoding.DER)
    assert der in store and (der == original_issuer) is publish
    assert manager.load(active_only=True).hostname == "localhost"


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


@pytest.mark.parametrize("outcome", [b"absent", b"present"])
def test_windows_remove_timeout_rechecks_without_replaying(monkeypatch, tmp_path, outcome):
    monkeypatch.setattr(local_trust, "windows_shell", lambda: "powershell.exe")
    calls = []

    def run(args, *, content):
        assert base64.b64decode(content) == b"public"
        calls.append(args[-1])
        if len(calls) == 1:
            raise local_trust.LaunchError("timeout") from subprocess.TimeoutExpired(
                "powershell", 90
            )
        return subprocess.CompletedProcess(args, 0, outcome)

    monkeypatch.setattr(local_trust, "_run", run)
    if outcome == b"absent":
        assert not local_trust.trust("remove", tmp_path, b"public")
    else:
        with pytest.raises(LaunchError):
            local_trust.trust("remove", tmp_path, b"public")
    assert len(calls) == 2
    assert "$action = 'remove'" in calls[0] and "$action = 'check'" in calls[1]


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


@pytest.mark.parametrize("hostname", ["localhost", DEVELOPMENT_HOST])
def test_macos_limited_to_login_keychain_and_localhost(monkeypatch, tmp_path, hostname):
    calls = []

    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b'"/private/login.keychain-db"')

    monkeypatch.setattr(local_trust, "_run", run)
    assert local_trust._mac("add", tmp_path, hostname)
    assert all(
        "-d" not in args and "-s" in args and hostname in args and "ssl" in args
        for args in calls[1:]
    )
    assert "/private/login.keychain-db" in calls[1]
    assert "-L" in calls[2] and str(tmp_path / f"{hostname}.pem") in calls[2]


def test_probe_only_reads_current_public_issuer(tmp_path, managed, monkeypatch):
    manager, store, events = managed
    monkeypatch.setenv("CURIO_DATA", str(tmp_path / "separate"))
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


def test_modes_share_instance_and_select_only_their_own_port(tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_PORT", "9200")
    production = local_https.launch_settings()
    monkeypatch.delenv("CURIO_DATA")
    development = local_https.launch_settings("development")
    assert production.data == development.data == tmp_path / ".curio-local/instance"
    assert production.port == 9200 and development.port == 8100

    monkeypatch.setenv("CURIO_DATA", str(tmp_path / "explicit"))
    monkeypatch.setenv("CURIO_TUNNEL_PORT", "9001")
    monkeypatch.setenv("CURIO_DEV_PORT", "9000")
    development = local_https.launch_settings("development")
    production = local_https.launch_settings("production")
    assert production.data == development.data == tmp_path / "explicit"
    assert production.port == 9200 and development.port == 9000
    for bad in ("0", "", "abc", "65536"):
        monkeypatch.setenv("CURIO_DEV_PORT", bad)
        with pytest.raises(LaunchError, match="CURIO_DEV_PORT"):
            local_https.launch_settings("development")
        assert local_https.launch_settings().port == 9200
    with pytest.raises(LaunchError):
        local_https.launch_settings("mock")


def test_mode_specific_manual_tls_is_required_when_configured(tmp_path, monkeypatch):
    for key, value in issue(tmp_path).items():
        monkeypatch.setenv(key, value)
    assert local_https.manual() and not local_https.manual("development")
    monkeypatch.setenv("CURIO_DEV_TLS_CA", "")
    assert local_https.manual("development")
    with pytest.raises(LaunchError, match="CURIO_DEV_TLS_CERT"):
        LocalTLS.load("development")
    folder = tmp_path / "dev"
    folder.mkdir()
    for names in (("localhost",), (DEVELOPMENT_HOST, "localhost"), (DEVELOPMENT_HOST,)):
        for key, value in issue(folder, names=names).items():
            monkeypatch.setenv(key.replace("_TLS_", "_DEV_TLS_"), value)
        if len(names) != 1 or names[0] == "localhost":
            with pytest.raises(LaunchError, match=DEVELOPMENT_HOST):
                LocalTLS.load("development")
        else:
            assert LocalTLS.load("development").hostname == DEVELOPMENT_HOST
        assert LocalTLS.load().hostname == "localhost"


def test_managed_development_cert_and_rotation_leave_production_intact(
    tmp_path, monkeypatch, managed
):
    production, store, _ = managed
    data = tmp_path / "separate"
    monkeypatch.setenv("CURIO_DATA", str(data))
    tls = production.load()
    folder = current(production)
    original = store.copy()
    assert (
        production.root.name
        == hashlib.sha256(os.fsencode(os.path.normcase(data.resolve()))).hexdigest()
    )
    development = ManagedHTTPS(data, "development")
    assert development.root != production.root
    with pytest.raises(LaunchError):
        development.attach(tls)
    assert development.load().hostname == DEVELOPMENT_HOST
    old = current(development)
    issuer = x509.load_der_x509_certificate(next(iter(store - original)))
    assert issuer.extensions.get_extension_for_class(
        x509.NameConstraints
    ).value.permitted_subtrees == [x509.DNSName(DEVELOPMENT_HOST)]
    assert local_https.probe_context("development").get_ca_certs(
        binary_form=True
    ) == list(store - original)
    monkeypatch.setattr(local_https, "RENEW_BEFORE", timedelta(days=370))
    development.renew()
    assert not old.exists() and len(store) == 2
    assert folder == current(production)
    assert local_https.probe_context().get_ca_certs(binary_form=True) == list(original)
    assert original <= store
    assert production.load(active_only=True).hostname == "localhost"


async def test_development_ready_and_smoke_use_real_https_and_wss(
    tmp_path, monkeypatch, managed, unused_tcp_port_factory
):
    data = tmp_path / "separate"
    port = unused_tcp_port_factory()
    monkeypatch.setenv("CURIO_DATA", str(data))
    monkeypatch.setenv("CURIO_DEV_PORT", str(port))
    monkeypatch.setenv("HTTPS_PROXY", "http://unavailable.invalid:8888")
    tls = ManagedHTTPS(data, "development").load()
    app = FastAPI()
    hosts = []
    started, stop = asyncio.Event(), asyncio.Event()

    @app.get("/api/v1/health/ready")
    async def ready(request: Request):
        hosts.append(request.headers["host"])
        return Response(status_code=204)

    @app.get("/api/v1/settings")
    async def private(request: Request):
        hosts.append(request.headers["host"])
        return Response(status_code=401)

    @app.websocket("/api/v1/ws")
    async def reject(ws: WebSocket):
        hosts.append(ws.headers["host"])
        assert ws.headers["origin"] == f"https://{DEVELOPMENT_HOST}:{port}"
        await ws.close()

    with bind(port) as local, bind(unused_tcp_port_factory()) as tunnel:
        task = asyncio.create_task(
            serve(app, local, tunnel, tls, started.set, stop.is_set)
        )
        try:
            await asyncio.wait_for(started.wait(), 10)
            await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "src/smoke.py", "--mode", "development"],
                cwd=ROOT,
                check=True,
                timeout=20,
            )
            assert hosts == [f"{DEVELOPMENT_HOST}:{port}"] * 4
        finally:
            stop.set()
            await task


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


def test_wsl_systemd_detects_windows_without_shell_environment(monkeypatch):
    monkeypatch.setattr(local_trust.sys, "platform", "linux")
    monkeypatch.delenv("WSL_INTEROP", raising=False)
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    shell = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    files = {shell}
    monkeypatch.setattr(local_trust.Path, "is_file", lambda path: str(path) in files)
    assert local_trust.windows_shell() is None
    files.add("/proc/sys/fs/binfmt_misc/WSLInterop")
    assert local_trust.windows_shell() == shell
