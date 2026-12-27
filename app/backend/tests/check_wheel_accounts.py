"""Mandatory dsh candidate checks on an empty native test environment.

Use ephemeral trust only for catalog signatures. The execution pins, native
processes, account gateway, program verification and authorization stay real.
"""

import asyncio
import os
from pathlib import Path

import check_account_dsh
import check_isolated_dsh
import check_managed_programs
import pytest
from check_account_dsh import (
    PAGE,
    test_dsh_two_accounts_and_immediate_withdrawal,
)
from check_dsh_subscriptions import (
    test_custom_shared_destination_keyed_and_anonymous,
    test_two_independent_subscriptions_and_loopback_callbacks,
)
from check_managed_offline import archive_transport
from leased_client import accounts
from version_samples import Samples

from account_programs import approved
from db import Fault
from harness_versions import layout
from harness_versions import metadata as md
from isolation import process

__all__ = [
    "test_custom_shared_destination_keyed_and_anonymous",
    "test_dsh_two_accounts_and_immediate_withdrawal",
    "test_two_independent_subscriptions_and_loopback_callbacks",
]


@pytest.fixture(autouse=True)
def wheel(tmp_path, monkeypatch):
    directory = Path(os.environ["CURIO_CANDIDATE"])
    release = md.Release.model_validate_json(
        (directory / "candidate.json").read_bytes()
    )
    assert release.harness == "dsh" and release.platform == md.system()
    assert release.program.wheel and release.program.mirror and process.installed()
    public = bytes.fromhex(md.PUBLIC.read_text().strip())
    sample = Samples(monkeypatch, tmp_path)
    raw = sample.signed([release], dsh=True)
    with pytest.raises(Fault):
        md.verify(raw, public, dsh=True)
    layout.catalog_path("dsh").write_bytes(raw)

    async def select_program(admin):
        service = admin.app.state.gateway.programs
        assert not service.get("dsh")
        await admin.request(
            "PATCH", PAGE + "/download-source", {"download_source": "official"}
        )
        with archive_transport(release, directory, suffix=".official"):
            state = await admin.request("POST", PAGE + "/install")
            async with asyncio.timeout(120):
                while state["busy"]:
                    await asyncio.sleep(0.2)
                    state = await admin.get(PAGE + "/versions")
            assert state["installation"]["stage"] == "completed", state["installation"][
                "error"
            ]
        program = await service.verify("dsh")
        assert program and approved(program, process.machine())
        assert program.source == "managed" and program.wheel_package == release.program
        assert program.executable.is_relative_to(service.base)
        assert state["readiness"] == "ready"
        return program

    # Reuse exactly the two-owner assertions of the npm exercise.
    monkeypatch.setattr(check_account_dsh, "select_program", select_program)
    return release, directory


@pytest.mark.parametrize("route", ["official", "domestic"])
def test_account_wheel_lifecycle(wheel, route, tmp_path, monkeypatch):
    release, directory = wheel
    monkeypatch.setenv(
        "CURIO_VAULT_KEY_FILE", str(tmp_path / "vault" / "master.json")
    )
    (tmp_path / "vault").mkdir(mode=0o700)
    with archive_transport(release, directory, suffix="." + route, route=route):
        check_managed_programs.scenario(
            tmp_path,
            "dsh",
            require_approved=True,
            route="official" if route == "official" else "domestic_first",
        )


async def test_account_wheel_tools_and_integrity(tmp_path, monkeypatch):
    (tmp_path / "vault").mkdir(mode=0o700)
    monkeypatch.setenv(
        "CURIO_VAULT_KEY_FILE", str(tmp_path / "vault" / "master.json")
    )
    async with accounts(tmp_path, members=0) as (admin,):
        program = await check_account_dsh.select_program(admin)
        await check_isolated_dsh.scenario(program)
        (helper,) = program.dependencies
        helper.chmod(0o700)
        helper.write_bytes(b"tampered")
        service = admin.app.state.gateway.programs
        assert await service.verify("dsh") is None
        assert service.get("dsh") is None


pytestmark = pytest.mark.usefixtures("managed_model_calls")
