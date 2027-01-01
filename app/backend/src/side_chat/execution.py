"""Use normal job admission and native execution, without branch events or sessions."""

import asyncio
import json
import logging
from contextlib import suppress
from contextvars import Context
from hashlib import blake2s

import answer_files
from attachments import VIDEO_EXTENSIONS
from context import format_materials_block
from db import Fault, require
from development import host, worker
from development.sessions import Trace
from harness_plugins import activity as clock
from reader_broker import AuthorizedBlob
from timeline.reducer import Execution, current
from workspaces.tasks import Ticket, _terminal

from . import history

log = logging.getLogger(__name__)


class SideRun:
    def __init__(self, jobs, grant, target, chat, run, project):
        self.jobs = jobs
        self.chat = chat["id"]
        self.branch = chat["branch_id"]
        self.project = project
        self.ticket = Ticket(jobs.authority, jobs, grant, run, (target,))
        self.ticket.side_chat = self.chat
        self.ticket.run = run
        self.execution = Execution(self.ticket, self.branch, target.harness_id)
        self.trace = Trace(project)
        self.trace.execution = self.execution
        self.trace.approval_timeout = jobs.cfg.approval_timeout
        self.execution.trace = self.trace
        self.changed = asyncio.Event()
        self.stopping = False
        self.revision = 0
        self.status = "running"
        self.error = None

    def steps(self):
        return [
            history.step(v["body"])
            for v in self.execution.items.values()
            if v["kind"] == "tool"
        ][-24:]

    def update(self, text, replace=False):
        if not self.stopping:
            assert self.ticket.output is not None
            self.ticket.output.consume(text, replace=replace)
            if replace:
                self.revision += 1
                self.execution.replace(text)
            else:
                self.execution.append(text)
            self.changed.set()

    def stop(self):
        if not self.stopping:
            self.stopping = True
            assert self.ticket.handle is not None
            self.ticket.handle.cancel()

    def start(self, *args):
        self.jobs.side_runs[self.chat] = self
        task = self.ticket.start(self.run(*args))
        # Cancellation can happen before the first instruction of run().
        task.add_done_callback(self.retire, context=Context())

    def retire(self, task):
        if task.cancelled() or self.stopping or self.ticket.revoked:
            self.status = "cancelled"
        elif task.exception():
            self.status = "failed"
            self.error = "HARNESS_UNAVAILABLE"
        self.jobs.authority.retire(self.jobs, self.finish(), self.ticket.scope)

    async def finish(self):
        self.trace.finish()
        try:
            await _terminal(self.jobs.db, self.persist)
        finally:
            if self.jobs.side_runs.get(self.chat) is self:
                self.jobs.side_runs.pop(self.chat)
            self.changed.set()

    def persist(self, d):
        d.execute(
            """UPDATE side_turns SET answer=?,steps=?,status=?,error=?
        WHERE id=? AND chat_id=? AND status='running'""",
            self.execution.text,
            json.dumps(self.steps()),
            self.status,
            self.error,
            self.ticket.run,
            self.chat,
        )

    async def approve(self, *_):
        return (
            await self.trace.ask(
                "允许这次工具请求？",
                [{"id": "yes", "label": "允许一次"}, {"id": "no", "label": "拒绝"}],
            )
            == "yes"
        )

    async def checkpoints(self):
        # Save only changed progress. A process restart never sends the question again.
        previous = None
        while True:
            await asyncio.sleep(1)
            state = (self.execution.text, self.steps())
            if state != previous:
                await self.jobs.db.call(self.persist)
                previous = state

    async def run(self, provider, data, turns, materials, directory):
        target = self.ticket.targets[0]
        token = current.set(self.execution)
        try:
            async with (
                self.ticket.slot(target.harness_id),
                clock.watch(clock.IDLE, "RUN_IDLE_TIMEOUT"),
                answer_files.Workspace(self.jobs, self.ticket) as workspace,
            ):
                self.execution.move("starting")
                workspace.private = False
                workspace.make()
                if directory:
                    await host.call("check", directory=directory)
                self.execution.directory = directory or {
                    "id": self.chat,
                    "project_id": self.project,
                    "path": str(workspace.work),
                    "identity": worker.identity(workspace.work),
                    "environment": "Curio",
                }
                await workspace.add_inputs(materials)
                saving = asyncio.create_task(self.checkpoints())
                try:
                    await self.generate(provider, data, turns, materials, target)
                finally:
                    saving.cancel()
                    await asyncio.gather(saving, return_exceptions=True)
                require(self.execution.text.strip(), "EMPTY_RESPONSE", 503)
                self.status = "completed"
        except Fault as exc:
            self.status = "failed"
            self.error = exc.code
        except Exception:  # noqa: BLE001 - do not expose untrusted process details
            self.status = "failed"
            self.error = "HARNESS_UNAVAILABLE"
            log.error("Side chat execution failed for %s", self.ticket.run)
        finally:
            current.reset(token)

    async def generate(self, provider, data, turns, materials, target):
        jobs = self.jobs
        reader = bool(
            jobs.broker.ready
            and target.read
            and any(m["extension"] not in VIDEO_EXTENSIONS for m in materials.values())
        )
        from commands import MAX_NATIVE_IMAGE_TOTAL_BYTES, MAX_NATIVE_IMAGES_PER_TURN

        images = set()
        size = 0
        if target.vision:
            for key, info in materials.items():
                if (
                    info["media_type"] in ("image/png", "image/jpeg", "image/webp")
                    and len(images) < MAX_NATIVE_IMAGES_PER_TURN
                    and size + info["size_bytes"] <= MAX_NATIVE_IMAGE_TOTAL_BYTES
                ):
                    images.add(key)
                    size += info["size_bytes"]
        display = [dict(m, availability=m["blob_state"]) for m in materials.values()]
        material = format_materials_block(
            display,
            [],
            native_image_ids=images,
            reader_ready=reader,
            ocr_ready=jobs.tool_env.ocr_ready,
            search_enabled=target.search,
        )
        text = await history.prompt(jobs, provider, data, turns, material)
        self.ticket.check()
        sid, token = await jobs._open_session(
            provider, target.model, target.search, reader
        )
        try:
            if token:
                grants = [
                    AuthorizedBlob(
                        attachment_id=key,
                        blob_id=m["blob_id"],
                        sha256=m["sha256"],
                        extension=m["extension"],
                        state=m["blob_state"],
                    )
                    for key, m in materials.items()
                    if m["extension"] not in VIDEO_EXTENSIONS
                ]
                jobs.broker.register_run(
                    self.ticket.run, self.chat, 1, grants, session_token=token
                )
            options = {}
            if target.harness_id != "fake":
                options["replace"] = lambda text: self.update(text, True)
            if images:
                options["images"] = await jobs._load_native_images(materials, images)
            await provider.generate(
                sid,
                target.model,
                data["effort"],
                text,
                self.update,
                lambda *_: None,
                self.approve,
                **options,
            )
        finally:
            jobs.broker.revoke_run(self.ticket.run)
            jobs.broker.revoke_session_token(token)
            await provider.release(sid)

    async def progress(self, after, offset):
        # Only stream the changing suffix. Corrections invalidate the prefix.
        deadline = asyncio.get_running_loop().time() + 9
        while True:
            if self.jobs.side_runs.get(self.chat) is not self:
                return None
            text = self.execution.text
            steps = self.steps()
            questions = [
                q for q, f in list(self.trace.questions.values()) if not f.done()
            ]
            event = json.dumps([steps, [q["id"] for q in questions]])
            version = f"{self.revision}-{len(text)}-{blake2s(event.encode(), digest_size=8).hexdigest()}"
            if after != version or asyncio.get_running_loop().time() >= deadline:
                break
            self.changed.clear()
            with suppress(TimeoutError):
                await asyncio.wait_for(self.changed.wait(), 0.18)
        if not after or not after.startswith(f"{self.revision}-"):
            offset = 0
        return {
            "after": version,
            "offset": offset,
            "end": len(text),
            "text": text[offset:],
            "steps": steps,
            "questions": questions,
        }
