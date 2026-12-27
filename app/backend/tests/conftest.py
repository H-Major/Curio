"""Credential/ACP protocol tests use stable files, never the developer's CLI."""

import pytest

from codex_programs.discovery import Program
from codex_programs.manager import Programs, Selection
from codex_programs.paths import fingerprint


@pytest.fixture(autouse=True)
def explicit_fake_mode(monkeypatch):
    monkeypatch.setenv("CURIO_PROVIDER", "fake")
    # In-memory clients address localhost:8000. Real listener tests set their
    # own port explicitly, independently of any launcher in the parent shell.
    monkeypatch.delenv("CURIO_PORT", raising=False)
    # Offline tests must not depend on the current Windows user's proxy.
    monkeypatch.setattr("isolation.proxy._system_proxy", lambda *_: None)


@pytest.fixture
def verified_programs(tmp_path, monkeypatch):
    def component(name):
        file = tmp_path / ("sample-" + name)
        file.write_bytes(b"stub")
        file.chmod(0o700)
        return Program(file, file.resolve(), "path", "1.2.3", fingerprint(file))

    pair = Selection(component("cli"), component("adapter"))

    async def check(self):
        self.selection = pair

    monkeypatch.setattr(Programs, "check", check)
    return pair


@pytest.fixture
def legacy_program_evidence(monkeypatch):
    """Exercise historical signed fixtures without granting native execution."""
    from account_programs import qualification

    monkeypatch.setenv("CURIO_REQUIRE_HARNESS_ACCEPTANCE", "on")
    monkeypatch.setattr(qualification, "SANDBOX_ABI", 1)


@pytest.fixture
def managed_model_calls(monkeypatch):
    """Account-scope CLI checks have a synthetic egress provider, never a personal model."""
    monkeypatch.setattr("workspaces.provider.use_personal_tools", lambda *_: False)
