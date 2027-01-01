"""One event-loop writer per invocation. Positions are never derived from clock time."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from development.sessions import Trace

from db import uid

from .lifecycle import FINAL, Lifetime

current: ContextVar[Execution | None] = ContextVar("execution", default=None)


class Execution:
    def __init__(
        self, ticket, branch, harness, purpose="answer", parent=None, run_id=None
    ):
        self.ticket = ticket
        self.purpose = purpose
        self.id = (run_id or ticket.run) if purpose == "answer" else uid()
        self.branch = branch
        self.harness = harness
        self.parent = parent
        self.epoch = uid()
        self.clock = Lifetime()
        self.items = {}
        self.dirty = {}
        self.details = {}
        self.media = {}
        self.children = {}
        self.child_collectors = {}
        self.image_lock = asyncio.Lock()
        self.image_bytes = 0
        self.position = 0
        self.text = ""
        self.segment = None
        self.source = None
        self.questions = set()
        self.pending = set()
        self.changed = True
        self.trace: Trace | None = None
        self.work = None
        self.restore_work = False
        self.directory: dict | None = None
        self.status = "running"
        self.error: str | None = None
        self.task: asyncio.Task | None = None

    def move(self, name):
        if name != self.clock.phase:
            self.clock.move(name)
            self.changed = True

    def put(self, kind, key, body, *, parent=None, agent=None):
        identity = (kind, key)
        prior = self.items.get(identity)
        if prior and body == prior["body"]:
            return prior["item_id"]
        if not prior:
            if kind != "text":
                self.cut()
            self.position += 1
            prior = {
                "kind": kind,
                "item_id": uid(),
                "position": self.position,
                "parent_item_id": parent,
                "agent_id": agent,
            }
        item = dict(prior, body=body)
        self.items[identity] = item
        previous = self.dirty.get(item["item_id"])
        self.dirty[item["item_id"]] = (
            dict(item, corrected=True)
            if previous and previous.get("corrected")
            else item
        )
        self.changed = True
        return item["item_id"]

    def cut(self):
        if self.segment:
            old = self.items["text", self.segment]
            self.put("text", self.segment, dict(old["body"], closed=True))
            self.segment = None

    def message(self, source):
        if source and source != self.source:
            self.cut()
            self.source = source

    def append(self, text):
        if not text or self.purpose != "answer":
            return
        if self.segment is None:
            self.segment = uid()
            start = len(self.text)
        else:
            start = self.items["text", self.segment]["body"]["start_cp"]
        self.text += text
        self.put(
            "text",
            self.segment,
            {
                "channel": "assistant",
                "closed": False,
                "start_cp": start,
                "end_cp": len(self.text),
            },
        )

    def replace(self, text):
        """Rebase a single corrected interval without moving unrelated tool rows."""
        if self.text == text or self.purpose != "answer":
            return
        old = self.text
        if text.startswith(old):
            self.append(text[len(old) :])
            return
        left = 0
        while left < min(len(old), len(text)) and old[left] == text[left]:
            left += 1
        right = len(old)
        diff = len(text) - right
        while (
            right > left
            and right + diff > left
            and old[right - 1] == text[right + diff - 1]
        ):
            right -= 1

        def shift(p):
            if p <= left:
                return p
            return p + diff if p >= right else min(p, right + diff)

        for (kind, key), item in list(self.items.items()):
            if kind == "text":
                body = item["body"]
                self.put(
                    kind,
                    key,
                    dict(
                        body,
                        start_cp=shift(body["start_cp"]),
                        end_cp=shift(body["end_cp"]),
                    ),
                )
                revised = dict(self.items[kind, key], corrected=True)
                self.dirty[item["item_id"]] = revised
                self.changed = True
        self.text = text

    def tool(self, step, *, source=None, parent=None):
        key = (source, step["id"]) if source else step["id"]
        old = self.items.get(("tool", key))
        rev = old["body"]["detail_revision"] if old else 0
        previous = self.details.get(old["item_id"]) if old else None
        detail = (step["command"], step["output"], step["diffs"])
        if previous != detail:
            rev += 1
        code = step["exit_code"]
        kind = step["kind"]
        # Share the execution clock across collectors and freeze the first terminal event.
        point = self.clock.fields()["duration_ms"]
        start = old["body"]["start_ms"] if old else point
        end = old["body"]["end_ms"] if old else None
        if end is None and step["status"] not in ("pending", "in_progress"):
            end = point
        item = self.put(
            "tool",
            key,
            {
                "kind": kind
                if kind
                in ("read", "search", "fetch", "edit", "delete", "move", "execute")
                else "other",
                "label": "运行命令"
                if step["command"] and step["title"] == step["command"]
                else step["title"][:256],
                "state": step["status"],
                "exit_code": code
                if type(code) is int and -(2**31) <= code < 2**31
                else None,
                "duration_ms": step["duration_ms"],
                "start_ms": start,
                "end_ms": end,
                "detail_revision": rev,
                "truncated": step["output_truncated"],
            },
            agent=source,
            parent=parent,
        )
        self.details[item] = detail
        if len(self.details) > 200:
            self.details.pop(next(iter(self.details)))
        return item

    def child(self, session, call, label, state):
        # Only the native parent can establish an association. A different
        # sessionId on its own never constitutes an invitation to subscribe.
        if not session or not call or not isinstance(session, str):
            return
        parent = self.items.get(("tool", call))
        if not parent or (
            session in self.children and self.children[session][0] != call
        ):
            return
        item = self.job(
            ("child", session),
            label,
            kind="agent",
            role="required",
            state=state,
            parent=parent["item_id"],
        )
        self.children[session] = (call, item)

    def observe_child(self, session, update):
        if session not in self.children or self.clock.phase == "ended":
            return
        from development.trace import TraceCollector

        from .media import capture

        _, parent = self.children[session]
        agent = self.items["agent", ("child", session)]["body"]["job_id"]
        if session not in self.child_collectors:
            self.child_collectors[session] = TraceCollector(
                cwd=self.directory["path"] if self.directory else ""
            )
        collector = self.child_collectors[session]
        if update.get("sessionUpdate") in ("tool_call", "tool_call_update"):
            collector.observe_update(update)
            if step := collector._by_id.get(update.get("toolCallId")):
                tool = self.tool(step, source=agent, parent=parent)
                capture(self, update, tool)
        elif update.get("sessionUpdate") == "agent_message_chunk":
            capture(self, update, parent)

    def observe(self, update, collector):
        key = update.get("toolCallId")
        parent = None
        if key and (step := collector._by_id.get(key)):
            parent = self.tool(step)
        if collector.plan:
            self.put(
                "plan",
                "plan",
                {
                    "entries": [
                        {"label": p["content"][:256], "state": p["status"]}
                        for p in collector.plan
                    ]
                },
            )
        from .media import capture

        capture(self, update, parent)

    def job(
        self,
        key,
        label,
        *,
        role="independent",
        state="running",
        parent=None,
        reason=None,
        kind="background",
    ):
        prior = self.items.get((kind, key))
        job_id = (
            prior["body"]["job_id"]
            if prior
            else (key if role == "independent" else uid())
        )
        return self.put(
            kind,
            key,
            {
                "job_id": job_id,
                "label": label[:256],
                "state": state,
                "role": role,
                "reason_code": reason,
            },
            parent=parent,
        )

    def waiting(self, pending, failed=False):
        for key in pending - self.pending:
            self.job(key, "等待任务交付", role="required")
        for key in self.pending - pending:
            self.job(
                key,
                "任务交付",
                role="required",
                state="failed" if failed else "completed",
            )
        self.pending = set(pending)

    def ask(self, question, timeout, kind):
        key = question["id"]
        self.questions.add(key)
        self.put(
            "interaction",
            key,
            {
                "interaction_id": key,
                "kind": kind,
                "title": question["title"][:256],
                "state": "open",
                "expires_at": (
                    datetime.now(UTC) + timedelta(seconds=timeout)
                ).isoformat(),
            },
        )
        if not self.pending and not any(
            i["kind"] == "tool" and i["body"]["state"] == "in_progress"
            for i in self.items.values()
        ):
            self.move("waiting_user")

    def resolve(self, key, state):
        self.questions.discard(key)
        if not self.questions and self.clock.phase == "waiting_user":
            self.move("active")
        item = self.items["interaction", key]
        self.put("interaction", key, dict(item["body"], state=state))

    def finish(self, status):
        self.cut()
        self.status = status
        self.move("ended")
        for (kind, key), item in list(self.items.items()):
            body = item["body"]
            state = body.get("state")
            if kind == "interaction" and state == "open":
                self.resolve(key, "withdrawn")
            elif kind == "image" and state == "pending":
                self.put(kind, key, dict(body, state="missing"))
            elif (kind == "tool" and state in ("pending", "in_progress")) or (
                kind in ("background", "agent")
                and body["role"] != "independent"
                and state not in FINAL
            ):
                state = (
                    status if status in ("cancelled", "interrupted") else "unconfirmed"
                )
                if kind == "tool":
                    body = dict(body, end_ms=self.clock.fields()["duration_ms"])
                self.put(kind, key, dict(body, state=state))

    def freeze(self, row=None):
        """Capture before the first SQLite await. New notifications go to the next batch."""
        status = row["status"] if row else self.status
        if status in FINAL:
            self.finish(status)
        elif status == "cancelling":
            self.move("cancelling")
        visible = "cancelled" if row and row.get("cancelled_by_user") else status
        head = dict(
            branch_id=self.branch,
            request_id=self.ticket.request_id,
            run_id=self.id if row else None,
            parent_execution_id=self.parent,
            purpose=self.purpose,
            harness_id=self.harness,
            run_seq=row["seq"] if row else None,
            status=status,
            visible_status=visible,
            **self.clock.fields(),
            reason_code=row.get("error_code") if row else self.error,
            completed_version_id=row["answer_version_id"]
            if row and visible == "completed"
            else None,
            required_count=0,
            background_count=0,
        )
        items = sorted(self.dirty.values(), key=lambda i: i["position"])
        self.dirty.clear()
        self.changed = False
        return head, items, self.text
