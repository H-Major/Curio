"""Offline replacement of branch titles for a legacy single-user library only."""

import argparse
import asyncio
import os
import sqlite3
from contextlib import closing

from codex import CodexAcpProvider
from codex_programs.manager import Programs
from db import Database, Fault, Settings, guard
from identity.storage import RECOVERY_HOLD, SOURCE_HOLD, StorageError
from login import has_valid_host_credentials, host_auth_file, initialize_credentials
from main import LaunchError, control_directory, control_lock
from maintenance import Backups, codex_auth_mode, preferences
from titles import apply, generate, source
from workspaces import paths


def check_legacy(cfg: Settings):
    if (
        not os.getenv("CURIOTREE_DATA")
        or not cfg.data.is_absolute()
        or cfg.upgrade_legacy
    ):
        raise LaunchError("请显式指定停服的单用户数据目录，不能在升级时批量命名。")
    paths.directory(cfg.data, private=False, boundary=True)
    for folder in (cfg.data, *cfg.data.parents):
        if any(
            os.path.lexists(folder / name)
            for name in (
                ".identity.lock",
                ".identity.secret",
                "system.sqlite3",
                ".curio-identity-init",
                SOURCE_HOLD,
                RECOVERY_HOLD,
            )
        ):
            raise LaunchError("账号实例及其子目录禁止使用旧版批量命名工具。")
    paths.file(cfg.path)


async def main():
    guard()
    cfg = Settings()
    try:
        check_legacy(cfg)
        run = control_directory(cfg.data)
        if os.path.lexists(run / "lock"):
            paths.file(run / "lock")
    except (Fault, StorageError, OSError):
        raise LaunchError("请检查单用户数据目录、旧库和权限。") from None
    with control_lock(run) as acquired:
        if not acquired:
            raise LaunchError("已有服务或维护任务占用该目录。")
        check_legacy(cfg)
        try:
            with closing(
                sqlite3.connect(cfg.path.as_uri() + "?mode=ro", uri=True)
            ) as db:
                versions = db.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchall()
        except sqlite3.Error:
            raise LaunchError("无法核对旧库版本。") from None
        if versions != [("0012",)]:
            raise LaunchError("仅支持 0012 单用户库。")
        await replace_titles(cfg)


async def replace_titles(cfg: Settings):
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
    try:
        asyncio.run(main())
    except LaunchError as exc:
        parser.exit(1, str(exc) + "\n")
