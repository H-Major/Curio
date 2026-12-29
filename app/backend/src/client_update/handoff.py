"""One-shot install consent and cooperative shutdown of the current service."""

import asyncio
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import app_paths
import owned_library
from db import ACTIVE as RUNNING
from db import Fault, require
from question_queue.storage import PENDING
from workspaces import paths

from .state import ACTIVE, available, operation_view, problem, read, record_step, write

REASONS = {
    "running": "还有任务在运行，请等任务完成后再安装。",
    "queued": "还有排队的问题，请处理后再安装。",
    "approval": "还有审批待处理，请处理后再安装。",
    "transfer": "仍在传输文件，请等传输结束后再安装。",
    "maintenance": "工作区正在维护，请稍后再安装。",
    "terminal": "还有终端在运行，请先关闭终端。",
    "other_instance": "另一个实例也在使用此安装，请先停止那个实例。",
    "unresponsive": "其他页面未响应，请确认已保存后关闭闲置页面。",
    "unsaved": "仍有未保存的内容或正在录音，请完成后再安装。",
}


class Busy(Fault):
    def __init__(self, reason):
        super().__init__("UPDATE_BUSY")
        self.reason = reason
        self.message = REASONS[reason]


def libraries(root, owners, *, preflight=False):
    if not owners:
        raise Busy("maintenance")
    for owner in owners:
        home = paths.home(root, owner)
        if any(
            (home / name).exists()
            for name in (".restore-journal.json", ".restore-stage", ".harness-upgrade")
        ):
            raise Busy("maintenance")
        db_path = home / "learning.sqlite3"
        if preflight:
            owned_library.verify_owner(db_path, owner, allow_legacy=True)
        with closing(
            sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=0.1)
        ) as db:
            for reason, sql in (
                ("running", f"SELECT 1 FROM runs WHERE status IN {RUNNING}"),
                ("queued", f"SELECT 1 FROM queue_items WHERE {PENDING}"),
                ("running", "SELECT 1 FROM requests WHERE state='preparing'"),
                (
                    "transfer",
                    "SELECT 1 FROM draft_uploads WHERE state IN ('reserved','uploading')",
                ),
            ):
                if db.execute(sql + " LIMIT 1").fetchone():
                    raise Busy(reason)


def prepare_worker(folder, op):
    dest = folder / op["operation_id"]
    dest.mkdir(mode=0o700)
    root = app_paths.app_root()
    shutil.copytree(
        root / "python",
        dest / "python",
        symlinks=True,
        ignore=shutil.ignore_patterns("site-packages", "__pycache__"),
    )
    for name in ("worker.py", "state.py", "formats.py"):
        shutil.copy2(Path(__file__).with_name(name), dest / name)
    python = (
        dest / "python" / ("python.exe" if sys.platform == "win32" else "bin/python3")
    )
    flags = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    # The worker only depends on the copied interpreter and its standard library.
    return subprocess.Popen(
        [python, "-E", "-s", "-S", "-B", "-X", "utf8", dest / "worker.py"],
        cwd=dest,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **flags,
    )


class Handoff:
    active = ACTIVE

    def operation_path(self, key):
        return self.folder / f"operation-{key}.json"

    def operation(self, key):
        op = read(self.operation_path(key))
        require(op and op["instance"] == str(self.data), "NOT_FOUND", 404)
        return operation_view(op)

    def idle(self):
        registry = self.workspaces.registry
        if self.workspaces.tasks or registry.closing or registry.blocked:
            raise Busy("maintenance")
        for path in self.folder.glob("running-*.lock"):
            if path != self.presence and not available(path):
                raise Busy("other_instance")
        for slot in registry.slots.values():
            if (
                not slot.future.done()
                or slot.future.cancelled()
                or slot.future.exception()
            ):
                raise Busy("maintenance")
            workspace = slot.future.result()
            if workspace.restoring:
                raise Busy("maintenance")
            if (
                workspace.store.active_upload_count()
                or workspace.store.leases.active_total()
            ):
                raise Busy("transfer")
            runtime = workspace.app.state.runtime
            if runtime.development.busy():
                raise Busy("terminal")
            if (
                runtime.gateway.tasks.busy(runtime.jobs)
                or runtime.jobs.broker.active_reader_count()
                or any(r.template != "/usage/quota" for r in runtime.requests)
            ):
                raise Busy("running")

    def owners(self):
        return [row[0] for row in self.auth.db.execute("SELECT id FROM users")]

    def prepare(self, key, who):
        self.match(key)
        require(self.ready() and not self.checker, "STATE_CONFLICT")
        self.idle()
        token, until = str(uuid4()), time.time() + 120
        self.confirmations = {
            k: v for k, v in self.confirmations.items() if v[2] > time.time()
        }
        self.confirmations[token] = (key, who, until)
        return {
            "candidate_id": key,
            "confirmation_id": token,
            "expires_at": datetime.fromtimestamp(until, UTC).isoformat(),
        }

    def cancel(self, token, who):
        if self.confirmations.get(token, (None, None))[1] == who:
            del self.confirmations[token]

    def install(self, key, body, who):
        path = self.operation_path(key)
        binding = dict(instance=str(self.data), user=who.user_id, **body.model_dump())
        existing = read(path)
        if existing:
            require(
                all(existing.get(k) == v for k, v in binding.items()), "KEY_CONFLICT"
            )
            return operation_view(existing)
        self.match(body.candidate_id)
        confirm = self.confirmations.get(body.confirmation_id)
        require(
            confirm
            and confirm[:2] == (body.candidate_id, who)
            and confirm[2] > time.time(),
            "CONFIRMATION_EXPIRED",
        )
        require(self.ready() and not self.checker, "STATE_CONFLICT")
        self.idle()
        op = dict(
            **binding,
            operation_id=key,
            from_version=self.meta["version"],
            to_version=self.candidate["version"],
            status="preparing",
            error=None,
            entry=str(self.entry),
            asset=str(self.asset_path),
            format=self.meta["format"],
            port=self.session.port,
            https=self.session.https,
            opening="none"
            if os.getenv("CURIO_NO_OPEN") == "1"
            else self.session.opening,
            generation=self.session.id,
            stage="untouched",
        )
        write(path, op)
        self.op = op
        self.confirmations.clear()
        self.s.update(last_operation=key, error=None)
        self.changed()
        self.install_task = asyncio.create_task(self.handoff(path, who))
        return operation_view(op)

    def fail(self, code, text, **details):
        self.guard = False
        if self.acknowledgements is not None:
            self.broadcast(
                {
                    "type": "service.restart_cancelled",
                    "request_id": self.op["operation_id"],
                },
                everyone=True,
            )
            self.acknowledgements = None
        self.s["error"] = problem(code, text, **details)
        record_step(
            self.operation_path(self.op["operation_id"]),
            self.op,
            "failed",
            error=self.s["error"],
        )
        self.changed()

    def ack(self, peer, raw):
        pending = self.acknowledgements
        if (
            pending is not None
            and peer in pending
            and pending[peer] is None
            and raw.get("request_id") == self.op["operation_id"]
            and set(raw) == {"type", "request_id", "safe"}
        ):
            pending[peer] = raw["safe"] is True

    async def protect(self):
        pending = self.acknowledgements = dict.fromkeys(self.peers())
        deadline = time.time() + 10
        self.broadcast(
            {
                "type": "service.restart_prepare",
                "request_id": self.op["operation_id"],
                "expires_at": datetime.fromtimestamp(deadline, UTC).isoformat(),
            },
            everyone=True,
        )
        while pending and not all(pending.values()):
            if False in pending.values():
                raise Busy("unsaved")
            if time.time() >= deadline or set(pending) != self.peers():
                raise Busy("unresponsive")
            await asyncio.sleep(0.05)
        self.guard = True
        if self.peers() != set(pending):
            raise Busy("unresponsive")

    async def handoff(self, path, who):
        dest = self.folder / self.op["operation_id"]
        try:
            result, target, etag = await self.source.latest()
            if result == "unknown":
                self.fail("UPDATE_UNAVAILABLE", "无法确认当前正式版，请稍后再试。")
                return
            if (
                not target
                or target["candidate_id"] != self.op["candidate_id"]
                or (
                    target.get("api_id")
                    and self.candidate.get("api_id") not in (None, target["api_id"])
                )
            ):
                self.select(result, target, etag)
                self.fail("UPDATE_CHANGED", "正式版或安装包已变化，请重新检查。")
                self.resume()
                return
            require(self.ready(), "UPDATE_CHANGED")
            demand = self.candidate["size_bytes"] * 4 + 100 * 1024**2
            missing = demand - shutil.disk_usage(self.entry.parent).free
            if missing > 0:
                self.fail(
                    "STORAGE_LIMIT",
                    "安装空间不足，请释放空间后重试。",
                    required_bytes=missing,
                )
                return
            self.idle()
            worker = await asyncio.to_thread(prepare_worker, self.folder, self.op)
            for _ in range(200):
                if (dest / "waiting").exists():
                    break
                if worker.poll() is not None:
                    raise RuntimeError("worker")
                await asyncio.sleep(0.05)
            else:
                raise RuntimeError("handoff")
            await self.protect()
            await asyncio.to_thread(libraries, self.data, self.owners())
            self.idle()
            if self.peers() != set(self.acknowledgements):
                raise Busy("unresponsive")
            require(
                self.auth.live(who) and self.ready() and not self.session.stopping(),
                "STATE_CONFLICT",
            )
            require(worker.poll() is None, "UPDATE_UNAVAILABLE")
            record_step(path, self.op, "installing")
            self.changed()
            self.session.request_shutdown()
        except Busy as exc:
            self.fail(exc.code, exc.message, reasons=[exc.reason])
        except Exception:  # noqa: BLE001 - never stop a running copy on a failed handoff
            self.fail(
                "UPDATE_UNAVAILABLE", "无法完成安装前检查，请确认网络和磁盘空间后重试。"
            )
