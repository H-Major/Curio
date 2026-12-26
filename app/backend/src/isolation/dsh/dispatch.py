"""Bind a paid request to the current ACP turn before opening any socket."""

import hashlib
import json

from dsh_cli.client import Client
from dsh_cli.runtime import READ, SEARCH
from harness_plugins import activity as clock

from ..egress import allow
from .account import decode


class TrackedClient(Client):
    """Track individual approved completions, not just names of used tools."""

    def __init__(self, runtime):
        super().__init__(runtime)
        self.results = {}
        self.failures: set[str] = set()

    def update(self, u):
        cid = u.get("toolCallId")
        if (
            u.get("sessionUpdate") == "tool_call_update"
            and u.get("status") == "failed"
            and cid in self.allowed
            and self.allowed[cid] == self.calls[cid][0]
            and (
                cid in self.runtime.admitted_searches
                or self.allowed[cid] in self.runtime.operations
            )
        ):
            # A dispatched search or an execution with a matching bridge
            # receipt may return its local error to the same model. It
            # contributes no positive evidence and cannot be retried.
            self.results[cid] = self.calls[cid]
            self.failures.add(cid)
        if (
            u.get("sessionUpdate") == "tool_call_update"
            and u.get("status") == "completed"
            and cid in self.allowed
            and self.allowed[cid] == self.calls[cid][0]
        ):
            self.results[cid] = self.calls[cid]
            turn = self.runtime.turn
            if self.allowed[cid] == SEARCH and cid in self.runtime.searched:
                turn.delivered("search")
            if self.allowed[cid] == READ and getattr(turn, "broker", None):
                turn.read_receipt()
        super().update(u)


def fingerprint(value):
    raw = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode()).digest()


def content(value):
    if isinstance(value, str):
        return [value]
    allow(isinstance(value, list) and value)
    result = []
    for item in value:
        allow(
            isinstance(item, dict)
            and item.get("type") == "text"
            and isinstance(item.get("text"), str)
            and item.keys() <= {"type", "text"}
        )
        result.append(item["text"])
    return result


def initial(rows, prompt, anthropic):
    if rows[0].get("role") == "system":
        allow(
            not anthropic
            and rows[0].keys() == {"role", "content"}
            and isinstance(rows[0].get("content"), str)
        )
        rows = rows[1:]
    allow(isinstance(prompt, str) and prompt and 0 < len(rows) <= 2)
    texts = []
    for row in rows:
        allow(row.get("role") == "user" and row.keys() == {"role", "content"})
        texts.extend(content(row["content"]))
    if prompt.lstrip().startswith("/"):
        prompt = "用户输入（按原文处理）\n" + prompt
    allow(texts[0] == prompt)
    # The reviewed CLI appends one reminder as a second block or user message.
    if len(texts) != 1:
        allow(
            len(texts) == 2
            and texts[1].startswith("<system-reminder>\n")
            and texts[1].endswith("\n</system-reminder>")
        )


def continuation(rows, anthropic, allowed, completed, failures=frozenset()):
    allow(2 <= len(rows) and rows[0].get("role") == "assistant")
    calls = rows[0].get("content" if anthropic else "tool_calls")
    allow(isinstance(calls, list))
    pending = set()
    for call in calls:
        allow(isinstance(call, dict))
        if anthropic and call.get("type") in {"thinking", "redacted_thinking", "text"}:
            continue
        if anthropic:
            allow(call.get("type") == "tool_use")
            name, args = call.get("name"), call.get("input")
        else:
            fn = call.get("function")
            allow(call.get("type") == "function" and isinstance(fn, dict))
            raw = fn.get("arguments")
            allow(isinstance(raw, str))
            assert isinstance(raw, str)
            name, args = fn.get("name"), decode(raw.encode())
        cid = call.get("id")
        allow(
            isinstance(cid, str)
            and cid
            and cid not in pending
            and isinstance(name, str)
            and name in allowed
            and isinstance(args, dict)
            and completed.get(cid) == (name, args)
        )
        pending.add(cid)
    if anthropic:
        allow(len(rows) == 2 and rows[1].get("role") == "user")
        results = rows[1].get("content")
        allow(isinstance(results, list))
    else:
        results = rows[1:]
    allow(pending and len(results) == len(pending))
    for result in results:
        allow(isinstance(result, dict))
        if anthropic:
            allow(
                result.get("type") == "tool_result"
                and (
                    result.get("is_error", False) is False
                    or (
                        result.get("is_error") is True
                        and result.get("tool_use_id") in failures
                    )
                )
            )
            cid = result.get("tool_use_id")
        else:
            allow(result.get("role") == "tool")
            cid = result.get("tool_call_id")
        allow(isinstance(cid, str) and cid in pending)
        content(result.get("content"))
        pending.remove(cid)


class Dispatch:
    """One non-reusable history per Runtime. Reserve before I/O, never refund."""

    def __init__(self):
        self.sent = set()
        self.length = 0
        self.previous = None

    def reserve(self, kind, digest):
        key = kind, digest
        allow(key not in self.sent)
        clock.reserve(len(digest) + 160)
        self.sent.add(key)

    def search(self, query):
        allow(self.length and query.strip())
        self.reserve("search", fingerprint(query.strip()))

    def model(self, messages, prompt, anthropic, allowed, client):
        allow(messages)
        # Anthropic moves its ephemeral marker to the latest result each round.
        # Only ignore that marker in comparisons, never change the outgoing body.
        rows = []
        for row in messages:
            allow(isinstance(row, dict))
            parts = row.get("content")
            if isinstance(parts, list):
                normalized = []
                for part in parts:
                    allow(isinstance(part, dict))
                    if "cache_control" in part:
                        allow(part["cache_control"] == {"type": "ephemeral"})
                        part = {k: v for k, v in part.items() if k != "cache_control"}
                    normalized.append(part)
                row = {**row, "content": normalized}
            rows.append(row)
        if not self.length:
            initial(rows, prompt, anthropic)
        else:
            allow(
                len(rows) > self.length
                and fingerprint(rows[: self.length]) == self.previous
            )
            runtime = getattr(client, "runtime", None)
            window = getattr(getattr(runtime, "turn", None), "steering", None)
            added = rows[self.length :]
            steering = False
            if window and window.pending and added[-1].get("role") == "user":
                last = added[-1]
                if last.keys() == {"role", "content"} and (
                    isinstance(last["content"], str)
                    or all(p.get("type") == "text" for p in last["content"])
                ):
                    allow(content(last["content"]) == [window.pending[0]["text"]])
                    added.pop()
                    steering = True
                    if (
                        added
                        and added[-1].get("role") == "assistant"
                        and not added[-1].get("tool_calls")
                    ):
                        allow(
                            added[-1].keys() <= {"role", "content", "reasoning_content"}
                        )
                        content(added.pop()["content"])
            if added or not steering:
                continuation(
                    added,
                    anthropic,
                    allowed,
                    client.results,
                    getattr(client, "failures", frozenset()),
                )
            if steering and window is not None:
                window.consume()
            if runtime and runtime.operations:
                runtime.turn.operations.confirm(
                    [
                        (cid, name.removeprefix("mcp__runtime__"), args)
                        for cid, (name, args) in client.results.items()
                        if name in runtime.operations
                    ]
                )
        current = fingerprint(rows)
        self.reserve("model", current)
        self.length = len(rows)
        self.previous = current
        client.results.clear()
        if hasattr(client, "failures"):
            client.failures.clear()
