"""Offline owner-only maintenance. Never parse, echo or log a password argument."""

import asyncio
import getpass
import os
import sqlite3
import sys
import time
import warnings
from contextlib import closing
from pathlib import Path

from db import Fault, require, uid
from identity.common import audit, revoke_user
from identity.security import Passwords, new_password
from identity.storage import SystemStore
from private_files import is_link


def _change(
    store: SystemStore, account: sqlite3.Row, password_hash: str, request_id: str
):
    with store.transaction() as db:
        now = time.time()
        result = db.execute(
            """UPDATE users SET password_hash=?,password_changed_at=?,
               revision=revision+1
               WHERE id=? AND role='admin' AND state='active' AND email_key<>'' AND revision=?""",
            (password_hash, now, account["id"], account["revision"]),
        )
        require(result.rowcount == 1, "STATE_CONFLICT")
        revoke_user(db, account["id"], now, "password_changed")
        audit(
            db,
            {"curio.request_id": request_id},
            now,
            "admin.offline_reset",
            target=account["id"],
        )


def existing(root: Path):
    # Never let the general startup path provision a new instance during recovery.
    require(root.is_absolute() and not is_link(root), "INVALID_INSTANCE")
    for name in ("system.sqlite3", ".identity.secret", ".identity.lock"):
        path = root / name
        require(
            path.is_file() and not is_link(path) and path.stat().st_nlink == 1,
            "INVALID_INSTANCE",
        )


def status(root: Path):
    """Offline summary only. No user IDs, personal data, raw exception text or paths."""
    existing(root)
    phases = {"snapshot", "stage", "verified", "installed", "draining", "detached"}
    diagnostics = {
        "WORKSPACE_UNAVAILABLE",
        "WORKSPACE_BUSY",
        "INVALID_BACKUP",
        "STORAGE_LIMIT",
    }
    with SystemStore(root).maintenance() as store:
        rows = store.db.execute(
            """SELECT kind,stage,coalesce(error_code,''),count(*),max(attempts) FROM maintenance_jobs
            GROUP BY kind,stage,error_code ORDER BY kind,stage"""
        ).fetchall()
        if not rows:
            print("没有待处理的工作区维护任务。")
        for kind, phase, code, count, attempts in rows:
            label = phase if phase in phases else "unknown"
            result = code if code in diagnostics else "pending"
            print(
                f"{kind} / {label} / {result} · {count} 个任务，当前步骤最多重试 {attempts} 次"
            )


def reset_admin(root: Path):
    require(
        all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)),
        "TERMINAL_REQUIRED",
    )
    existing(root)
    with SystemStore(root).maintenance() as store:
        account = store.db.execute(
            "SELECT id,email_key,revision FROM users WHERE role='admin' AND state='active' AND email_key<>''"
        ).fetchone()
        require(account is not None, "ADMIN_UNAVAILABLE")
        prefix = account["email_key"][:1]
        if (
            input(
                f"重置管理员 {prefix}***@*** 的密码并撤销所有设备和任务？输入 RESET 确认："
            )
            != "RESET"
        ):
            print("已取消。")
            return
        request_id = uid()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = new_password(
                    account["email_key"],
                    getpass.getpass("新密码（8～128 个字符）："),
                    getpass.getpass("再次输入新密码："),
                )
            with closing(Passwords()) as passwords:
                phc = asyncio.run(passwords.hash(value))
            _change(store, account, phc, request_id)
        except (Exception, KeyboardInterrupt):
            with store.transaction() as db:
                audit(
                    db,
                    {"curio.request_id": request_id},
                    time.time(),
                    "admin.offline_reset",
                    target=account["id"],
                    result="failed",
                )
            raise
        print("管理员密码已更改，旧会话已撤销。请启动服务并重新登录。")


def main() -> int:
    if sys.argv[1:] not in (["reset-admin"], ["status"]):
        print(
            "用法：uv run python src/manage_identity.py {reset-admin,status}",
            file=sys.stderr,
        )
        return 2
    try:
        run = status if sys.argv[1] == "status" else reset_admin
        run(Path(os.environ["CURIO_DATA"]))
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - terminal errors must be sanitized
        message = (
            "请检查密码长度、强度与两次输入是否一致。"
            if isinstance(exc, Fault) and exc.code == "VALIDATION_ERROR"
            else "操作未完成。请确认服务已停止，并由实例所有者在交互终端核对数据和权限。"
        )
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
