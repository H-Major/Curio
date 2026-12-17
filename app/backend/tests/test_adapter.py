import os

import codex
from codex_programs import discovery, probe
from codex_programs.manager import Programs
from codex_programs.models import Paths
from codex_programs.paths import CLI, PACKAGE, TRIPLE


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"stub")
    path.chmod(0o755)
    return path


async def test_adapter_priority(tmp_path, monkeypatch):
    async def validate(path):
        return "2.14.1", None

    monkeypatch.setattr(probe, "check_adapter", validate)
    monkeypatch.setattr(discovery, "EXPERIMENT", tmp_path / "experiment")
    monkeypatch.setattr(discovery, "LEGACY", tmp_path / "legacy")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".")
    name = "codex-acp.exe" if os.name == "nt" else "codex-acp"
    executable(tmp_path / name)
    prefs = discovery.Preferences()

    async def detected():
        result = await discovery.discover(tmp_path, prefs, "adapter")
        return result.selected.path if result.selected else None

    assert not await detected()
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    for path in [
        discovery.EXPERIMENT / discovery.NPM_ADAPTER,
        discovery.LEGACY / discovery.NPM_ADAPTER,
        tmp_path / "bin" / name,
    ]:
        executable(path)
        assert await detected() == path.resolve()
    path = executable(tmp_path / "custom/adapter")
    prefs.adapter = (await discovery.inspect(path, "adapter", "manual")).pin()
    assert await detected() == path.resolve()
    path.unlink()
    assert not await detected()


async def test_missing_adapter_recheck(verified_programs):
    provider = codex.CodexAcpProvider()
    prefs = {"acp_adapter_path": "", "search_enabled": True}
    result = await provider.check(prefs)
    assert result["connection_status"] == "disconnected"
    assert "codex-acp" in result["connection_message"]
    assert not provider.needs_restart(prefs)
    provider.selection = verified_programs
    assert provider.needs_restart(prefs)
    assert prefs["acp_adapter_path"] == ""


async def test_codex_open_evicts_broken_client_and_retries_once(monkeypatch):
    provider = codex.CodexAcpProvider()
    created = []

    class FakeConn:
        def __init__(self, fail_first):
            self.fail_first = fail_first
            self.closed = False

        async def new_session(self, cwd, mcp_servers):
            if self.fail_first:
                raise BrokenPipeError("stale acp transport")

            class _Resp:
                session_id = "sid-recovered"

                def model_dump(self, by_alias=True, mode="json"):
                    return {"configOptions": []}

            return _Resp()

        async def close(self):
            self.closed = True

    class FakeProc:
        returncode: int | None = None
        pid = 999999

    class FakeClient:
        def __init__(self, search, prov, fail_first):
            self.search = search
            self.provider = prov
            self.cwd = "/tmp"
            self.proc = FakeProc()
            self.conn = FakeConn(fail_first)
            self.close_called = False

        async def close(self):
            self.close_called = True
            self.proc.returncode = 1

    stale = FakeClient(True, provider, fail_first=True)
    provider.clients[True] = stale

    async def fake_client(search):
        key = bool(search)
        c = provider.clients.get(key)
        if c and c.proc.returncode is None:
            return c
        fresh = FakeClient(key, provider, fail_first=False)
        created.append(fresh)
        provider.clients[key] = fresh
        return fresh

    monkeypatch.setattr(provider, "client", fake_client)
    sid = await provider.open(1)
    assert sid == "sid-recovered"
    assert stale.close_called is True
    assert len(created) == 1
    assert provider.clients[True] is created[0]


async def test_codex_prefers_manual_then_path_then_app_then_desktop_then_legacy(
    tmp_path, monkeypatch
):
    async def validate(path):
        return "1.2.3"

    async def desktop():
        return [tmp_path / "desktop"]

    async def check_signature(path):
        return None

    monkeypatch.setattr(discovery, "LEGACY", tmp_path / "legacy")
    monkeypatch.setattr(discovery, "desktops", desktop)
    monkeypatch.setattr(discovery, "verify_desktop", check_signature)
    monkeypatch.setattr(probe, "check_cli", validate)
    monkeypatch.setattr(discovery, "cli_locations", lambda: [tmp_path / CLI])
    executable(discovery.LEGACY / "@openai/codex/bin/codex.js")
    executable(
        discovery.LEGACY / f"@openai/codex-{PACKAGE}/vendor" / TRIPLE / "bin" / CLI
    )
    service = Programs(tmp_path)
    await service.check()
    assert service.program.source == "legacy"
    executable(next(discovery.desktop_entries(tmp_path / "desktop")))
    await service.check()
    assert service.program.source == "desktop"
    service.prefs.cli_release = "a" * 32
    executable(discovery.release_entry(service.root, "cli", service.prefs.cli_release))
    await service.check()
    assert service.program.source == "app"
    executable(tmp_path / CLI)
    await service.check()
    assert service.program.source == "path"
    manual = executable(tmp_path / "手动 安装" / CLI)
    await service.set_paths(Paths(codex_path=str(manual)))
    assert service.program.source == "manual"
    await service.set_paths(Paths(codex_path=""))
    assert service.program.source == "path" and not service.prefs.cli


def test_environment_preserves_windows_temp_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path / "temp"))
    monkeypatch.setenv("TMP", str(tmp_path / "tmp"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "profile"))
    monkeypatch.setenv("SECRET_SHOULD_NOT_LEAK", "1")
    env = codex.environment(
        tmp_path / "home", False, str(tmp_path / "codex"), tmp_path / "missing.json"
    )
    assert "SECRET_SHOULD_NOT_LEAK" not in env
    if os.name == "nt":
        assert env["TEMP"] == str(tmp_path / "temp")
        assert env["TMP"] == str(tmp_path / "tmp")
        assert env["USERPROFILE"] == str(tmp_path / "profile")
