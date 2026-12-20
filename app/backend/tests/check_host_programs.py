"""Opt-in sandbox smoke. Run with an empty HOME and explicit read-only program paths."""

import argparse
import asyncio
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from account_client import application, browser, call, initialize

from account_programs import approved
from isolation.probe import probe_program
from isolation.process import machine


def check(tmp, options):
    codes = []
    app = application(tmp, display_setup=codes.append)
    paths = {}
    if options.codex:
        if not options.acp:
            raise ValueError("Codex requires --acp")
        paths["codex"] = {"codex_path": options.codex, "acp_adapter_path": options.acp}
    for h in ("opencode", "antigravity", "dsh"):
        if getattr(options, h):
            paths[h] = {"path": getattr(options, h)}
    if not paths:
        raise ValueError("Pass an explicit path")
    failures = []
    with browser(app) as client:
        service = app.state.gateway.programs
        service.probe = probe_program
        view = initialize(client, codes.pop(), secrets.token_urlsafe(30))
        for h, body in paths.items():
            res = call(client, view, "PATCH", "/connection/" + h + "/program", body)
            if res.status_code != 200:
                print(
                    h,
                    "rejected",
                    res.status_code,
                    res.json().get("code"),
                )
                failures.append(h)
                continue
            p = service.get(h)
            assert p and p.executable.is_relative_to(tmp)
            assert asyncio.run(service.verify(h)) == p
            print(
                h,
                p.version,
                p.acp_version or "",
                "qualified" if approved(p, machine()) else "candidate",
                flush=True,
            )
            if options.require_approved:
                assert approved(p, machine())
    restored = application(tmp)
    with browser(restored):
        service = restored.state.gateway.programs
        for h in paths.keys() - set(failures):
            p = service.get(h)
            assert p and asyncio.run(service.verify(h)) == p
            if options.require_approved:
                assert approved(p, machine())
    assert not failures, failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-approved", action="store_true")
    for key in ("codex", "acp", "opencode", "antigravity", "dsh"):
        parser.add_argument("--" + key)
    with TemporaryDirectory() as folder:
        check(Path(folder), parser.parse_args())
