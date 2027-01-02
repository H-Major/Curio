"""One-shot install consent and cooperative shutdown of the current service."""

import asyncio
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import dataclass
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

REQUEST_WAIT_SECONDS = 10

REASONS = {
    "running": "AI 正在生成回答，请等回答完成后再安装。",
    "run_queued": "AI 回答正在排队，请等回答完成或取消后再安装。",
    "cancelling": "正在取消 AI 回答，请稍后安装。",
    "title": "正在生成对话标题，请稍后安装。",
    "summary": "正在准备对话上下文，请稍后安装。",
    "followup": "正在处理排队的追问，请稍后安装。",
    "cleanup": "AI 会话正在收尾，请稍后安装。",
    "reader": "AI 正在读取文件，请稍后安装。",
    "request": "工作区请求仍未结束，请稍后再安装。",
    "queued": "还有排队的问题，请处理后再安装。",
    "approval": "还有审批待处理，请处理后再安装。",
    "transfer": "仍在传输文件，请等传输结束后再安装。",
    "maintenance": "工作区正在维护，请稍后再安装。",
    "terminal": "还有终端在运行，请先关闭终端。",
    "other_instance": "另一个实例也在使用此安装，请先停止那个实例。",
    "unresponsive": "其他页面未响应，请确认已保存后关闭闲置页面。",
    "unsaved": "仍有未保存的内容或正在录音，请完成后再安装。",
}


def run_reason(status):
    return {"queued": "run_queued", "cancelling": "cancelling"}.get(status, "running")


class Busy(Fault):
    def __init__(self, reason, branch_id=None):
        super().__init__("UPDATE_BUSY")
        self.details = {"reasons": [reason]}
        if branch_id:
            self.details["branch_id"] = branch_id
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
            run = db.execute(
                f"SELECT status FROM runs WHERE status IN {RUNNING} LIMIT 1"
            ).fetchone()
            if run:
                raise Busy(run_reason(run[0]))
            for reason, sql in (
                ("queued", f"SELECT 1 FROM queue_items WHERE {PENDING}"),
                ("summary", "SELECT 1 FROM requests WHERE state='preparing'"),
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


@dataclass(frozen=True)
class Confirmation:
    candidate_id: str
    who: object
    until: float
    automatic: bool


class Handoff:
    active = ACTIVE

    def operation_path(self, key):
        return self.folder / f"operation-{key}.json"

    def operation(self, key):
        op = read(self.operation_path(key))
        require(op and op["instance"] == str(self.data), "NOT_FOUND", 404)
        return operation_view(op)

    def check_activity(self, who):
        """Reject actual work immediately, even if another workspace has HTTP traffic."""
        pending = False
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
            jobs = runtime.jobs
            own = jobs.owner_id == who.user_id
            if jobs.pending:
                info, _ = next(iter(jobs.pending.values()))
                raise Busy("approval", info["branch_id"] if own else None)
            if jobs.jobs:
                run = jobs.runs.get(next(iter(jobs.jobs)), {})
                reason = run_reason(run.get("status", "running"))
                raise Busy(reason, run.get("branch_id") if own else None)
            if jobs.preparing:
                raise Busy("summary")
            if jobs.title_tasks:
                raise Busy("title", next(iter(jobs.title_tasks)) if own else None)
            if jobs.followups.busy:
                raise Busy("followup")
            if jobs.broker.active_reader_count():
                raise Busy("reader")
            if runtime.gateway.tasks.busy(jobs):
                raise Busy("cleanup")
            if any(r.template != "/usage/quota" for r in runtime.requests):
                pending = True
        return pending

    async def idle(self, who):
        deadline = time.monotonic() + REQUEST_WAIT_SECONDS
        while self.check_activity(who):
            if time.monotonic() >= deadline:
                raise Busy("request")
            await asyncio.sleep(0.05)

    def owners(self):
        return [row[0] for row in self.auth.db.execute("SELECT id FROM users")]

    async def prepare(self, key, who, *, automatic=False):
        self.match(key)
        await self.idle(who)
        self.auth.check_live(who)
        self.match(key)
        require(self.ready(), "UPDATE_CHANGED")
        require(not automatic or self.s["auto_install"], "STATE_CONFLICT")
        token, until = str(uuid4()), time.time() + 120
        self.confirmations = {
            k: v for k, v in self.confirmations.items() if v.until > time.time()
        }
        self.confirmations[token] = Confirmation(key, who, until, automatic)
        return {
            "candidate_id": key,
            "confirmation_id": token,
            "expires_at": datetime.fromtimestamp(until, UTC).isoformat(),
        }

    def cancel(self, token, who):
        confirm = self.confirmations.get(token)
        if confirm and confirm.who == who:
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
            and confirm.candidate_id == body.candidate_id
            and confirm.who == who
            and confirm.until > time.time(),
            "CONFIRMATION_EXPIRED",
        )
        require(self.ready(), "UPDATE_CHANGED")
        # Accept consent atomically. Drain ordinary requests during preparation.
        self.check_activity(who)
        no_open = os.getenv("CURIO_NO_OPEN") == "1"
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
            opening="none" if no_open else self.session.opening,
            open_desktop=not no_open and self.session.opening != "browser",
            generation=self.session.id,
            stage="untouched",
        )
        write(path, op)
        self.op = op
        self.confirmations.clear()
        # The handoff rechecks the confirmed release before stopping the service.
        if self.checker:
            self.checker.cancel()
            self.checker = None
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
            await self.idle(who)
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
            # Drain writes admitted before the guard before reading durable state.
            await self.idle(who)
            await asyncio.to_thread(libraries, self.data, self.owners())
            await self.idle(who)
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
            self.fail(exc.code, exc.message, **exc.details)
        except Exception:  # noqa: BLE001 - never stop a running copy on a failed handoff
            self.fail(
                "UPDATE_UNAVAILABLE", "无法完成安装前检查，请确认网络和磁盘空间后重试。"
            )
