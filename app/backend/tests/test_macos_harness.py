"""macOS desktop integration, using only local fixtures and no real accounts."""

import json
import sys
from dataclasses import replace
from importlib import import_module
from unittest.mock import Mock

import pytest

from account_programs import codex_bundle, inventory, local_copy
from account_programs.models import Program
from codex_programs import discovery
from db import Fault
from harness_plugins.codex.spec import CODE_MODE_HOST
from harness_plugins.registry import BUILTINS
from isolation import proxy
from isolation.platforms.native import processes
from isolation.proxy import _system_proxy
from personal_connections import native_sources
from personal_credentials import Profile
from workspaces.provider import use_personal_tools

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="native macOS")


@pytest.mark.parametrize("h", ["codex", "antigravity"])
def test_macos_host_subscriptions_choose_their_chat_route(h):
    ticket = Mock(run=True, grant=Mock(role="admin"))
    entry = Mock(
        private=False,
        target=Mock(
            purpose="answer",
            execution=True,
            demo_versions=None,
            development=None,
        ),
    )
    spec = BUILTINS.require(h)
    profile = Profile(alias="test", provider="google", kind="google", purpose="oauth")
    native = native_sources.Candidate(profile, None, "host-agy", host_login=True)
    assert use_personal_tools(ticket, entry, spec, native.connection("owner", h)) == (
        h == "antigravity"
    )
    assert use_personal_tools(ticket, entry, spec, profile)


def test_group_shutdown_signals_once_after_success(monkeypatch):
    child = Mock(pid=123)
    signal_group = Mock(side_effect=[PermissionError, None, PermissionError])
    monkeypatch.setattr(processes.os, "killpg", signal_group)
    with pytest.raises(PermissionError):
        processes.kill(child)
    processes.kill(child)
    processes.kill(child)
    assert signal_group.call_count == 2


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


def test_code_mode_host_is_imported_outside_signed_cli(tmp_path, monkeypatch):
    app = tmp_path.resolve() / "ChatGPT.app"
    cli = app / "Contents/Resources/codex-cli" / discovery.MACOS_CLI
    for role, path in codex_bundle.members(cli).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(role.encode())
        path.chmod(0o700 if role == "cli" else 0o600)
    monkeypatch.setattr(inventory.probe, "native", lambda *args: None)
    monkeypatch.setattr(inventory, "verify_desktop", lambda *args: True)
    instance = tmp_path.resolve() / "instance"
    root = instance / "codex"
    root.mkdir(parents=True)
    host, manifest = codex_bundle.helper_files(cli, CODE_MODE_HOST.name)
    host.parent.mkdir()
    host.write_bytes(b"host")
    host.chmod(0o700)
    package = {
        "layoutVersion": 1,
        "version": "0.180.0",
        "target": "aarch64-apple-darwin",
        "variant": "codex",
        "entrypoint": "bin/codex",
        "resourcesDir": "codex-resources",
        "pathDir": "codex-path",
    }
    manifest.write_text(json.dumps(package))
    pin = inventory.capture(root, instance, app, "cli", None, with_helper=True)
    imported = inventory.validate_pin(root, instance, "cli", pin, None)
    target, marker = codex_bundle.helper_files(imported, CODE_MODE_HOST.name)
    assert pin.development_digest and not imported.with_name(host.name).exists()
    assert (
        target.read_bytes() == host.read_bytes() and not target.stat().st_mode & 0o222
    )
    assert marker.read_bytes() == manifest.read_bytes()
    inventory.prepare_development_helper(root, "cli", pin, CODE_MODE_HOST)

    old = inventory.capture(root, instance, app, "cli", None)
    approved = replace(CODE_MODE_HOST, legacy=((old.digest, pin.development_digest),))
    inventory.prepare_development_helper(root, "cli", old, approved)
    recovered = inventory.validate_pin(root, instance, "cli", old, None)
    for src, dest in zip(
        (host, manifest), codex_bundle.helper_files(recovered, host.name)
    ):
        assert dest.read_bytes() == src.read_bytes()
    marker.chmod(0o600)
    marker.write_bytes(b"{}")
    marker.chmod(0o400)
    with pytest.raises(Fault):
        inventory.prepare_development_helper(root, "cli", pin, CODE_MODE_HOST)
    manifest.write_text(json.dumps(dict(package, entrypoint="../other")))
    assert inventory.development_digest("cli", cli) is None
