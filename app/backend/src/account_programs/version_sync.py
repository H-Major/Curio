"""Record automatic acceptances locally. Only enrolled maintainers may publish."""

import asyncio
import logging
import subprocess
from pathlib import Path

from contracts import Contract
from db import execution_context, file_io
from harness_versions import metadata as md
from private_files import write_private

from . import helpers, repository, version_git
from .execution import Combo

CONFIG = "version-sync.json"
JOURNAL = "version-published.json"
FAILURES = (*helpers.FAILURES, subprocess.SubprocessError)
log = logging.getLogger(__name__)


class Enrollment(Contract):
    publisher: md.Digest
    destination: md.Digest
    since: md.Number


def publisher(runner: str) -> str:
    return md.digest([str(version_git.CHECKOUT), runner])


def enrollment(root: Path, runner: str) -> Enrollment | None:
    path = root / CONFIG
    if not path.is_file() or path.is_symlink():
        return None
    config = Enrollment.model_validate(md.strict_json(path.read_bytes()))
    return config if config.publisher == publisher(runner) else None


class VersionSync:
    def __init__(self, ledger):
        self.ledger = ledger
        self.root = ledger.workers.root
        self.config: Enrollment | None = None
        self.queue: dict[str, str] = {}
        self.states: dict[str, str] = {}
        self.task: asyncio.Task | None = None

    def status(self, key):
        return "included" if key in repository.bundled() else self.states.get(key)

    def verified(self, report_id: str, key: str) -> Combo | None:
        # Recheck the signed evidence from the committed row. Only the portable
        # execution identity may leave the database, never the receipt itself.
        if not self.ledger.trust or self.ledger.resolver.suspended:
            return None
        report = self.ledger.report(report_id)
        record = Combo.model_validate(report["combo"])
        denied = self.ledger.programs.catalog[record.harness_id].denied
        if (
            report["execution_id"] != key
            or report["reason"]
            or any(s.disabled_since(key) for s in self.ledger.resolver.snapshots)
            or any((c.name, c.version) in denied for c in record.components)
        ):
            return None
        return record

    async def record_local(self, report_id: str, key: str):
        try:
            if record := self.verified(report_id, key):
                await file_io(version_git.record_local, record)
        except FAILURES:
            log.warning(
                "本机程序已启用，未能完成版本清单的本地记录，请检查文件和 Git 状态。"
            )

    async def start(self):
        trust = self.ledger.trust
        if not trust:
            return
        try:
            self.config = await file_io(enrollment, self.root, trust.runner)
            if not self.config:
                return
            journal = self.root / JOURNAL
            if journal.is_file():
                state = md.strict_json(await file_io(journal.read_bytes))
                if state["destination"] == self.config.destination:
                    self.states.update(dict.fromkeys(state["published"], "published"))
            # The signed report itself is the durable queue item. This also
            # covers a shutdown between the database commit and task creation.
            for row in self.ledger.db.execute(
                """SELECT r.id,r.execution_id FROM hq_reports r JOIN hq_items i ON i.id=r.item_id
                JOIN hq_jobs j ON j.id=i.job_id WHERE j.entry!='automatic' AND i.stage='passed' AND i.report_id=r.id AND r.created_at>=? ORDER BY r.rowid""",
                (self.config.since,),
            ):
                self.add(row["id"], row["execution_id"])
        except FAILURES:
            log.warning("Harness 仓库同步配置或进度不可用，请检查开发实例的绑定。")

    def add(self, report_id: str, key: str):
        if not self.config or self.status(key) in ("included", "published", "syncing"):
            return
        self.queue[key] = report_id
        self.states[key] = "syncing"
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self.run(), context=execution_context())

    async def run(self):
        assert self.config
        while self.queue:
            key = next(iter(self.queue))
            report_id = self.queue.pop(key)
            try:
                if (
                    not self.ledger.trust
                    or self.ledger.resolver.suspended
                    or await file_io(enrollment, self.root, self.ledger.trust.runner)
                    != self.config
                ):
                    raise ValueError("publisher unavailable")
                record = self.verified(report_id, key)
                if not record:
                    self.states[key] = "blocked"
                    continue
                await file_io(version_git.publish, record, self.config.destination)
            except FAILURES:
                self.states[key] = "failed"
                log.warning("Harness 版本清单未确认同步，请检查 Git 远端和写权限。")
                continue
            self.states[key] = "published"
            try:
                await file_io(
                    write_private,
                    self.root / JOURNAL,
                    {
                        "destination": self.config.destination,
                        "published": sorted(
                            k
                            for k, state in self.states.items()
                            if state == "published"
                        ),
                    },
                )
            except FAILURES:
                log.warning("版本清单已推送，未能保存本机进度。下次启动将重新核对。")
