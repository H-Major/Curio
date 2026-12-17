"""Explicit one-time replacement of existing branch titles, including manual titles."""

import argparse
import asyncio

from codex import CodexAcpProvider
from codex_programs.manager import Programs
from db import Database, Settings, guard
from login import has_valid_host_credentials, host_auth_file, initialize_credentials
from maintenance import Backups, codex_auth_mode, preferences
from titles import apply, generate, source


async def main():
    guard()
    cfg = Settings()
    db = Database(cfg)
    initialize_credentials(cfg.codex_home)
    provider = CodexAcpProvider()
    programs = Programs(cfg.data)
    await programs.check()
    provider.selection = programs.selection
    if await db.read(codex_auth_mode) == "reuse" and has_valid_host_credentials(
        cfg.codex_home
    ):
        provider.auth_file = host_auth_file()
    try:
        prefs = await db.read(preferences)
        rows = await db.read(
            lambda d: [
                source(d, r["id"])
                for r in d.rows(
                    "select id from branches where parent_id is not null and tree_id in (select t.id from trees t join projects p on t.project_id=p.id where t.state='active' and p.state='active') and exists(select 1 from messages where branch_id=branches.id and role='user')"
                )
            ]
        )
        print("Eligible", len(rows), flush=True)
        await provider.check(prefs)
        combo = prefs["auxiliary_model"], prefs["auxiliary_effort"]
        provider.validate(*combo)
        results = []
        for row in rows:
            results.append((row, await generate(provider, row, *combo)))
            print("Generated", len(results), flush=True)
        Backups(cfg).create()

        def commit(d):
            for row, title in results:
                if not apply(d, row, title):
                    raise RuntimeError("Branch changed; aborting")

        await db.call(commit)
        print("Renamed", len(results))
    finally:
        await provider.close()
        await db.engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replace-all", action="store_true", required=True)
    parser.parse_args()
    asyncio.run(main())
