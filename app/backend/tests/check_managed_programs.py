"""Opt-in signed package check. Never reads the current instance or personal data.

Use a fresh, empty HOME and a reviewed system Node on PATH. The only
external requests are to the official package hosts in the embedded catalog.
"""

import argparse
import asyncio
import secrets
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from account_client import application, browser, call, initialize, login

from account_programs import approved, inventory
from harness_plugins.registry import BUILTINS
from isolation.probe import probe_program
from isolation.process import machine


def check(client, view, h, method, operation, body=None):
    result = call(client, view, method, "/connection/" + h + operation, body)
    assert result.status_code == 200, (
        operation,
        result.status_code,
        result.json().get("code"),
    )
    return result.json()


def install(client, view, h, secret, route="official"):
    check(client, view, h, "PATCH", "/download-source", {"download_source": route})
    initial = check(client, view, h, "GET", "/versions")
    assert initial["install"], initial["unavailable"]
    result = check(
        client, view, h, "POST", "/install", {"target": "cli"} if h == "codex" else {}
    )
    start = time.monotonic()
    verified = start
    last = ""
    while result["busy"]:
        now = time.monotonic()
        assert now - start < 800, "installation timeout"
        if now - verified > 220:
            refresh = call(client, view, "POST", "/auth/reauth", {"password": secret})
            assert refresh.status_code == 200
            view = refresh.json()
            verified = now
        job = result["installation"]
        if last != job["stage"]:
            last = job["stage"]
            print(h, last, flush=True)
        time.sleep(2)
        result = check(client, view, h, "GET", "/versions")
    job = result["installation"]
    assert job["stage"] == "completed" and not job["error"], job["error"]
    return result


def verify(programs, h):
    p = programs.get(h)
    assert p and p.source == "managed" and p.executable.is_relative_to(programs.base)
    assert p == asyncio.run(programs.verify(h))
    assert inventory.digest(p.executable) == p.artifact_digest
    if p.wheel_package:
        wheel = p.wheel_package.wheel
        assert wheel and not p.node and not p.script
        assert {
            dep.name: inventory.digest(dep) for dep in p.dependencies
        } == wheel.helpers
    if h == "codex":
        assert p.node and p.acp
        assert inventory.digest(p.node) == p.runtime_digest
        assert inventory.digest(p.acp) == p.adapter_digest
    return p


def scenario(root, h, *, require_approved=False, route="official"):
    codes = []
    secret = secrets.token_urlsafe(32)
    app = application(root, display_setup=codes.append)
    with browser(app) as client:
        programs = app.state.gateway.programs
        programs.probe = probe_program
        view = initialize(client, codes.pop(), secret)
        status = install(client, view, h, secret, route)
        before = verify(programs, h)
        print(h, before.version, status["readiness"], flush=True)
        if require_approved:
            assert approved(before, machine()) and status["readiness"] == "ready"
    restored = application(root)
    with browser(restored) as client:
        programs = restored.state.gateway.programs
        view = login(client, "admin@example.org", secret)
        after = verify(programs, h)
        assert before == after
        status = check(client, view, h, "GET", "/versions")
        if require_approved:
            assert approved(after, machine()) and status["readiness"] == "ready"
        command = {"action_id": status["uninstall"]["action_id"]}
        check(client, view, h, "POST", "/uninstall", command)
        assert programs.get(h) is None and not after.executable.exists()
        assert not after.acp or not after.acp.exists()
        assert not any(dep.exists() for dep in after.dependencies)
        print(h, "restart and removal passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", choices=BUILTINS.ids, required=True)
    parser.add_argument("--official-download", action="store_true", required=True)
    parser.add_argument("--require-approved", action="store_true")
    with TemporaryDirectory() as folder:
        options = parser.parse_args()
        scenario(
            Path(folder), options.harness, require_approved=options.require_approved
        )
