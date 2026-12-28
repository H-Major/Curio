"""macOS desktop integration, using only local fixtures and no real accounts."""

import asyncio
import ssl
import sys
from importlib import import_module
from unittest.mock import AsyncMock, Mock

import pytest

from account_programs import codex_bundle, inventory, local_copy
from account_programs.models import Program
from codex_programs import discovery
from db import Fault
from identity import policy
from isolation import antigravity, proxy, proxy_dns
from isolation.antigravity import google
from isolation.platforms.native import processes
from isolation.proxy import _system_proxy
from personal_connections import native, native_sources
from personal_connections.policy import CatalogOwner
from personal_connections.refresh import RefreshQueue
from personal_credentials import Profile

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="native macOS")


@pytest.mark.parametrize(
    "states, failed, expected",
    [
        ([], 0, "NATIVE_EMPTY"),
        ([], 1, "NATIVE_SCAN_INCOMPLETE"),
        (["network_error", "login_required"], 0, "NATIVE_UNCONFIRMED"),
        (["network_exhausted"], 0, "NATIVE_NETWORK_UNAVAILABLE"),
        (["login_required"], 0, "NATIVE_AUTH_REQUIRED"),
        (["off"], 0, "NATIVE_DISABLED"),
        (["ready", "check_failed"], 0, None),
    ],
)
def test_native_scan_outcome(states, failed, expected):
    assert native.scan_reason([Mock(state=s) for s in states], failed) == expected


@pytest.mark.parametrize(
    "case", ["recover", "last", "logout", "disabled", "denied", "exhausted", "helper"]
)
async def test_native_catalog_retry_is_scoped_to_one_unchanged_source(
    monkeypatch, case
):
    manager = native.Native(Mock())
    owner = CatalogOwner("admin", "admin", 1, "library")
    actions = Mock(who=owner)
    grant = Mock(owner=owner.user_id, h="dsh", expected=1)
    actions.grant.return_value = Mock(owner=owner.user_id, h="dsh", expected=1)
    item = Mock(origin="source", purpose="api_key")
    source = Mock(helper=("command",) if case == "helper" else ())
    current = {} if case == "logout" else {item.origin: source}
    monkeypatch.setattr(native, "scan", lambda *_: (current, 0))
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    error = "LOGIN_REQUIRED" if case == "denied" else "CATALOG_TRANSPORT_INTERRUPTED"
    failures = {"exhausted": 5, "last": 4}.get(case, 1)
    inspect = AsyncMock(side_effect=[Fault(error) for _ in range(failures)] + [item])
    monkeypatch.setattr(manager, "inspect", inspect)
    guard = Mock(side_effect=Fault("PERMISSION_DENIED") if case == "disabled" else None)
    attempt = manager.inspect_for_catalog(actions, grant, source, item, guard)
    if case in {"recover", "last"}:
        assert await attempt == (actions.grant.return_value, item)
    else:
        with pytest.raises(Fault) as failure:
            await attempt
        assert failure.value.code == {
            "logout": "LOCAL_CONNECTION_CHANGED",
            "disabled": "PERMISSION_DENIED",
            "exhausted": "CATALOG_RETRIES_EXHAUSTED",
        }.get(case, error)
    assert inspect.await_count == {"recover": 2, "last": 5, "exhausted": 5}.get(case, 1)
    assert not manager.attempts


async def test_another_harness_can_finish_while_one_is_retrying():
    service = Mock(closed=False)
    service.directory.return_value.entries = {}
    refresh = RefreshQueue(service)
    started, release = asyncio.Event(), asyncio.Event()

    async def inspect(work, *_):
        if work.h == "dsh":
            started.set()
            await release.wait()

    service.native.refresh = AsyncMock(side_effect=inspect)
    refresh._add("admin", "dsh", None, Mock(h="dsh"), 1, False)
    worker = refresh.draining["admin"]
    try:
        async with asyncio.timeout(2):
            await started.wait()
            refresh._add("admin", "dsh", None, Mock(h="dsh"), 1, False)
            refresh._add("admin", "codex", None, Mock(h="codex"), 1, False)
            assert await refresh.join("admin", "codex", None)
            assert ("admin", "dsh", None) in refresh.pending
    finally:
        release.set()
        await worker
    assert service.native.refresh.await_count == 2
    assert not refresh.pending and not refresh.wake


async def test_mapped_login_dns_precedes_agy_status_without_credentials(monkeypatch):
    profile = Profile(alias="test", provider="google", kind="google", purpose="oauth")
    item = native_sources.Candidate(profile, None, "host-agy", host_login=True)
    ctx = Mock(profile=item.connection("owner", "antigravity"), discovery=None)
    ctx.discovery = Mock(identify=None)
    events = []

    async def mapped(host, port, relay, check, *, retry_probe):
        check()
        assert host == "oauth2.googleapis.com" and port == 443 and retry_probe
        events.append("dns")

    async def status(ctx, secret):
        assert secret is None
        events.append("status")
        return "verified", None, None

    monkeypatch.setattr(antigravity, "supports", lambda *_: True)
    monkeypatch.setattr(google, "status", status)
    monkeypatch.setattr(antigravity, "catalog", AsyncMock(return_value=[]))
    monkeypatch.setattr(proxy, "select", lambda *_: proxy.Proxy("localhost", 8080, False, None))
    monkeypatch.setattr(policy, "resolve_public", AsyncMock(side_effect=policy.ProxyMapping))
    monkeypatch.setattr(proxy_dns, "mapped_pin", mapped)
    ctx.denied_hosts.return_value = frozenset()
    await antigravity.inspect(ctx, None)
    assert events == ["dns", "status"]
    ctx.denied_hosts.return_value = {proxy_dns.RESOLVER}
    with pytest.raises(Fault):
        await antigravity.inspect(ctx, None)
    assert events == ["dns", "status"]


def test_group_shutdown_signals_once_after_success(monkeypatch):
    child = Mock(pid=123)
    signal_group = Mock(side_effect=[PermissionError, None, PermissionError])
    monkeypatch.setattr(processes.os, "killpg", signal_group)
    with pytest.raises(PermissionError):
        processes.kill(child)
    processes.kill(child)
    processes.kill(child)
    assert signal_group.call_count == 2


@pytest.mark.parametrize("reset", [True, False])
async def test_tls_reset_is_retryable_but_invalid_certificate_is_not(
    monkeypatch, reset
):
    writer = Mock()
    error = ConnectionResetError() if reset else ssl.SSLCertVerificationError()
    writer.start_tls = AsyncMock(side_effect=error)
    monkeypatch.setattr(
        asyncio, "open_connection", AsyncMock(return_value=(Mock(), writer))
    )
    monkeypatch.setattr(proxy, "_connect", AsyncMock())
    relay = proxy.Proxy("localhost", 8080, False, None)
    with pytest.raises(proxy.OriginHandshakeError) as failure:
        await proxy.tunnel(
            relay, "1.1.1.1", 443, "example.org", Mock(), lambda: None, 4096
        )
    assert isinstance(failure.value, proxy.TemporaryProxyError) is reset
    writer.transport.abort.assert_called_once()


def test_manual_https_proxy_and_exceptions(monkeypatch):
    system = import_module("_scproxy")
    settings = {"exclude_simple": True, "exceptions": ("*.internal", "direct.test")}
    monkeypatch.setattr(system, "_get_proxy_settings", lambda: settings)
    monkeypatch.setattr(
        system, "_get_proxies", lambda: {"https": "http://localhost:8080"}
    )
    monkeypatch.setattr(proxy, "_system_proxy", _system_proxy)
    monkeypatch.setattr(proxy, "getproxies_environment", dict)
    assert proxy.select("direct.test", 443) is None
    assert proxy.select("a.internal", 443) is None
    assert proxy.select("printer", 443) is None
    selected = proxy.select("example.org", 443)
    assert selected and selected.port == 8080
    monkeypatch.setattr(
        proxy, "getproxies_environment", lambda: {"https": "localhost:9999"}
    )
    selected = proxy.select("example.org", 443)
    assert selected and selected.port == 9999


def test_signed_cli_layout_survives_capture_and_runner_transfer(tmp_path, monkeypatch):
    app = tmp_path.resolve() / "ChatGPT.app"
    cli = app / "Contents/Resources/codex-cli" / discovery.MACOS_CLI
    for role, path in codex_bundle.members(cli).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(role.encode())
        path.chmod(0o700 if role == "cli" else 0o600)
    monkeypatch.setattr(inventory.probe, "native", lambda path: None)
    checked = []

    async def verify(path):
        checked.append(path)

    monkeypatch.setattr(discovery, "verify_desktop", verify)
    instance = tmp_path.resolve() / "instance"
    root = instance / "codex"
    root.mkdir(parents=True)
    pin = inventory.capture(root, instance, app, "cli", None)
    imported = inventory.validate_pin(root, instance, "cli", pin, None)
    assert checked == [cli, imported]
    assert imported.is_relative_to(root)
    adapter, node = root / "index.js", root / "node"
    adapter.write_bytes(b"adapter")
    node.write_bytes(b"node")
    program = Program(
        "codex",
        imported,
        version="0.180.0",
        artifact_digest=pin.digest,
        acp=adapter,
        acp_version="2.14.1",
        adapter_digest=inventory.digest(adapter),
        node=node,
        runtime_digest=inventory.digest(node),
    )
    machine = "macos-arm64"
    folder = instance / "runner"
    data = local_copy.description(program, machine)
    destinations = local_copy.paths(folder, data)
    for role, _, path in local_copy.entries(program):
        inventory.copied(path, destinations[role], role in {"cli", "runtime"})
    restored = local_copy.restore(folder, data, machine)
    assert restored.artifact_digest == pin.digest and checked[-1] == restored.executable
    info = destinations["info"]
    info.chmod(0o600)
    info.write_bytes(b"changed")
    info.chmod(0o400)
    with pytest.raises(Fault):
        local_copy.restore(folder, data, machine)
    extra = imported.with_name("extra")
    extra.symlink_to(cli)
    with pytest.raises(Fault):
        inventory.validate_pin(root, instance, "cli", pin, None)
