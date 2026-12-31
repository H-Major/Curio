"""Bounded output and device-independent ownership of native interactions."""

from __future__ import annotations

import asyncio
import codecs
from collections import OrderedDict, deque
from contextlib import suppress
from contextvars import Context

from db import Fault, now, require, uid
from harness_plugins import activity
from timeline.reducer import Execution

from . import host
from .trace import TraceCollector


class Stream:
    def __init__(self):
        self.chunks: deque[tuple[int, str]] = deque()
        self.first = 0
        self.cursor = 0
        self.changed = asyncio.Event()
        self.closed = False

    def wake(self):
        self.changed.set()
        self.changed = asyncio.Event()

    def write(self, chunk):
        if not chunk:
            return
        if self.chunks and len(self.chunks[-1][1]) + len(chunk) <= 8192:
            offset, tail = self.chunks.pop()
            self.chunks.append((offset, tail + chunk))
        else:
            self.chunks.append((self.cursor, chunk))
        self.cursor += len(chunk)
        self.first = max(0, self.cursor - 1024 * 1024)
        while self.chunks and self.chunks[0][0] + len(self.chunks[0][1]) <= self.first:
            self.chunks.popleft()
        if self.chunks and self.chunks[0][0] < self.first:
            offset, part = self.chunks.popleft()
            self.chunks.appendleft((self.first, part[self.first - offset :]))
        self.wake()

    async def read(self, cursor, wait):
        if wait and cursor == self.cursor and not self.closed:
            with suppress(TimeoutError):
                await asyncio.wait_for(self.changed.wait(), 12)
        start = max(cursor, self.first) if cursor <= self.cursor else self.first
        end = start + 64 * 1024
        data = "".join(
            part[max(start - offset, 0) : end - offset]
            for offset, part in self.chunks
            if offset < end and offset + len(part) > start
        )
        return {
            "data": data,
            "cursor": start + len(data),
            "lost": start != cursor,
            "done": self.closed and start + len(data) == self.cursor,
        }


class Trace(Stream):
    def __init__(self, project_id):
        super().__init__()
        self.project_id = project_id
        self.execution: Execution | None = None
        self.questions = {}
        self.approval_timeout = 30
        self.form_timeout = 300
        self.collector = TraceCollector()

    def configure(self, *, harness=None, cwd=None, adapter=None):
        before = self.collector.version
        self.collector.configure(harness=harness, cwd=cwd, adapter=adapter)
        if self.collector.version != before:
            self.wake()

    def set_model(self, model):
        if self.collector.set_model(model):
            self.wake()
            return True
        return False

    def observe_update(self, update):
        before = self.collector.version
        self.collector.observe_update(update)
        if self.execution:
            self.execution.observe(update, self.collector)
        if self.collector.version != before:
            activity.progress("trace")
            self.wake()

    def clear_notice(self, key):
        self.collector.clear_notice(key)
        self.wake()

    def add_notice(self, text, *, level="info", code=None, key=None):
        before = self.collector.version
        self.collector.add_notice(text, level=level, code=code, key=key)
        if self.collector.version != before:
            self.wake()

    def add_background(self, command):
        before = self.collector.version
        self.collector.add_background(command)
        if self.collector.version != before:
            self.wake()

    def persistent_summary(self):
        return self.collector.persistent_summary()

    def finish(self):
        if self.closed:
            return
        self.collector.finish()
        if self.execution:
            for step in self.collector.steps:
                self.execution.tool(step)
        self.closed = True
        for _, future in self.questions.values():
            future.cancel()
        self.wake()

    async def ask(
        self,
        title,
        options,
        *,
        text=False,
        detail=None,
        command=None,
        warning=None,
        fields=None,
    ):
        key = uid()
        question = {
            "id": key,
            "title": title,
            "options": options,
            "text": text,
            "detail": detail,
            "command": command,
            "warning": warning,
        }
        if fields:
            question["fields"] = fields
        answer = asyncio.get_running_loop().create_future()
        self.questions[key] = (question, answer)
        timeout = self.form_timeout if text or fields else self.approval_timeout
        result = "withdrawn"
        if self.execution:
            self.execution.ask(
                question,
                timeout,
                "form" if fields else "question" if text else "permission",
            )
        self.wake()
        try:
            async with asyncio.timeout(timeout):
                with activity.waiting():
                    value = await answer
                    result = "answered"
                    return value
        except TimeoutError:
            result = "expired"
            return None
        finally:
            if self.execution:
                self.execution.resolve(key, result)
            self.questions.pop(key, None)
            self.wake()

    def validate_answers(self, key, answers):
        question = self.questions[key][0]
        fields = question.get("fields")
        if fields:
            require(set(answers) <= {f["id"] for f in fields}, "VALIDATION_ERROR", 422)
            for field in fields:
                value = answers.get(field["id"])
                if not value:
                    require(not field["required"], "VALIDATION_ERROR", 422)
                    continue
                choices = {o["id"] for o in field["choices"]}
                if field["kind"] == "multiple":
                    require(
                        isinstance(value, list) and set(value) <= choices,
                        "VALIDATION_ERROR",
                        422,
                    )
                else:
                    require(
                        isinstance(value, str) and (not choices or value in choices),
                        "VALIDATION_ERROR",
                        422,
                    )
            return answers
        value = answers.get("value")
        require(
            set(answers) == {"value"}
            and isinstance(value, str)
            and (question["text"] or value in {o["id"] for o in question["options"]}),
            "VALIDATION_ERROR",
            422,
        )
        return value

    def reply(self, key, value):
        entry = self.questions.get(key)
        if not entry or entry[1].done():
            raise Fault("REQUEST_RESOLVED")
        question, future = entry
        require(
            (
                isinstance(value, dict)
                if question.get("fields")
                else question["text"] or value in {o["id"] for o in question["options"]}
            ),
            "VALIDATION_ERROR",
            422,
        )
        future.set_result(value)


class Terminal(Stream):
    def __init__(self, project_id, directory, command, run_id=None):
        super().__init__()
        self.id = uid()
        self.project_id = project_id
        self.directory = directory
        self.command = command
        self.run_id = run_id
        self.created = now()
        self.exit_code = None
        self.stopping = False
        self.input_lock = asyncio.Lock()
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.device: host.Terminal

    def summary(self):
        return {
            "id": self.id,
            "project_id": self.project_id,
            "path": self.directory["path"],
            "command": self.command,
            "run_id": self.run_id,
            "created": self.created,
            "exit_code": self.exit_code,
        }

    async def start(self, cols, rows):
        self.device = await host.backend().terminal(
            self.directory, self.command, cols, rows, self.receive
        )
        self.monitor = asyncio.create_task(self.watch(), context=Context())

    def receive(self, data):
        self.write(self.decoder.decode(data))

    async def watch(self):
        try:
            self.exit_code = await self.device.wait()
        finally:
            self.write(self.decoder.decode(b"", final=True))
            self.closed = True
            self.wake()

    async def send(self, text, cols, rows):
        async with self.input_lock:
            if self.closed:
                require(not text, "TERMINAL_EXITED")
                return
            await self.device.send(text.encode(), cols, rows)

    async def stop(self):
        if not self.closed:
            self.stopping = True
            await self.device.stop()
            await asyncio.shield(self.monitor)


class Development:
    """One runtime, one workspace generation. No host-global task lookup."""

    def __init__(self):
        self.traces: OrderedDict[str, Trace] = OrderedDict()
        self.terminals: dict[str, Terminal] = {}
        self.keys = {}
        self.lock = asyncio.Lock()
        self.removed = {}
        self.generation = 0

    def trace(self, run_id, project_id):
        self.traces[run_id] = trace = Trace(project_id)
        for key, prior in tuple(self.traces.items()):
            if len(self.traces) > 64 and prior.closed:
                del self.traces[key]
        return trace

    def busy(self):
        return any(not t.closed for t in self.terminals.values())

    async def start(
        self, directory, command, key, cols=100, rows=26, run_id=None, authorize=None
    ):
        epoch = self.generation
        pid = directory["project_id"]
        revision = self.removed.get(pid)
        async with self.lock:
            if authorize:
                authorize()
            require(
                epoch == self.generation and self.removed.get(pid) == revision,
                "PERMISSION_DENIED",
                403,
            )
            if key in self.keys:
                prior = self.terminals.get(self.keys[key])
                require(
                    prior and prior.directory == directory and prior.command == command,
                    "KEY_CONFLICT",
                )
                return prior
            job = Terminal(pid, directory, command, run_id)
            await job.start(cols, rows)
            try:
                if authorize:
                    authorize()
                require(
                    epoch == self.generation and self.removed.get(pid) == revision,
                    "PERMISSION_DENIED",
                    403,
                )
            except BaseException:
                await job.stop()
                raise
            for old in list(self.terminals.values()):
                if len(self.terminals) >= 32 and old.closed:
                    del self.terminals[old.id]
            self.terminals[job.id] = job
            self.keys[key] = job.id
            return job

    def revoke(self):
        self.generation += 1
        for terminal in self.terminals.values():
            if not terminal.closed:
                asyncio.create_task(terminal.stop(), context=Context())

    def remove(self, pid):
        self.removed[pid] = uid()
        for terminal in self.terminals.values():
            if terminal.project_id == pid and not terminal.closed:
                asyncio.create_task(terminal.stop(), context=Context())
        for run, trace in list(self.traces.items()):
            if trace.project_id == pid:
                trace.finish()
                del self.traces[run]

    async def close(self):
        self.generation += 1
        for trace in self.traces.values():
            trace.finish()
        await asyncio.gather(
            *(item.stop() for item in self.terminals.values()), return_exceptions=True
        )
        self.terminals.clear()
        self.keys.clear()
        self.traces.clear()
        self.removed.clear()
