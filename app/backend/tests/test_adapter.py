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
