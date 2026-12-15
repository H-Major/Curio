import os

import codex


def test_adapter_priority(tmp_path, monkeypatch):
    backend = tmp_path / "app/backend"
    monkeypatch.setattr(codex, "ROOT", backend)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".")
    paths = [
        tmp_path / "experiments/acp-verify/node_modules/.bin/codex-acp",
        backend / "node_modules/.bin/codex-acp",
        tmp_path / "bin/codex-acp",
        tmp_path / "custom/adapter",
    ]
    for path in [tmp_path / "codex-acp", *paths]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert codex.adapter_path({}) is None
    (tmp_path / "codex-acp").chmod(0o755)
    assert codex.adapter_path({}) is None
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    for path in paths[:3]:
        path.chmod(0o755)
        assert codex.adapter_path({"acp_adapter_path": ""}) == str(path)
    manual = {"acp_adapter_path": str(paths[-1])}
    assert codex.adapter_path(manual) is None
    paths[-1].chmod(0o755)
    assert codex.adapter_path(manual) == str(paths[-1])


async def test_missing_adapter_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr(codex, "ROOT", tmp_path / "app/backend")
    monkeypatch.setenv("PATH", str(tmp_path))
    provider = codex.CodexAcpProvider()
    prefs = {"acp_adapter_path": "", "search_enabled": True}
    result = await provider.check(prefs)
    assert result["connection_status"] == "disconnected"
    assert "codex-acp" in result["connection_message"]
    assert not provider.needs_restart(prefs)
    binary = tmp_path / "codex-acp"
    binary.touch(mode=0o755)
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


def test_codex_binary_prefers_backend_local_over_path(tmp_path, monkeypatch):
    backend = tmp_path / "app/backend"
    local_dir = backend / "node_modules/.bin"
    path_dir = tmp_path / "global/bin"
    local_dir.mkdir(parents=True)
    path_dir.mkdir(parents=True)
    suffix = ".cmd" if os.name == "nt" else ""
    local_codex = local_dir / f"codex{suffix}"
    global_codex = path_dir / f"codex{suffix}"
    manual_codex = tmp_path / f"manual/codex{suffix}"
    manual_codex.parent.mkdir(parents=True)
    for item in (local_codex, global_codex, manual_codex):
        item.write_text("echo ok\n")
        item.chmod(0o755)
    monkeypatch.setattr(codex, "ROOT", backend)
    monkeypatch.setenv("PATH", str(path_dir))
    assert os.path.normcase(codex.codex_binary({})) == os.path.normcase(str(local_codex))
    assert os.path.normcase(codex.codex_binary({"codex_path": str(manual_codex)})) == os.path.normcase(
        str(manual_codex)
    )
    local_codex.unlink()
    assert os.path.normcase(codex.codex_binary({})) == os.path.normcase(str(global_codex))


def test_environment_preserves_windows_temp_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMP", str(tmp_path / "temp"))
    monkeypatch.setenv("TMP", str(tmp_path / "tmp"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "profile"))
    monkeypatch.setenv("SECRET_SHOULD_NOT_LEAK", "1")
    env = codex.environment(tmp_path / "home", False, str(tmp_path / "codex"), tmp_path / "missing.json")
    assert "SECRET_SHOULD_NOT_LEAK" not in env
    if os.name == "nt":
        assert env["TEMP"] == str(tmp_path / "temp")
        assert env["TMP"] == str(tmp_path / "tmp")
        assert env["USERPROFILE"] == str(tmp_path / "profile")
