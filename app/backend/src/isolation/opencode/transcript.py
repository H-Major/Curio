"""Bind native inference to a single prompt and a growing chain of permitted tool results."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from acp_proxy.history import Transcript as Replay
from db import Fault
from harness_plugins import activity as clock
from opencode.runtime import READER, SEARCH
from personal_credentials.safe import encode

from ..egress import allow
from ..operations import names


def rows(value):
    allow(isinstance(value, list) and value and all(isinstance(v, dict) for v in value))
    return value


def user_text(item):
    allow(
        item.get("role") == "user"
        and item.get("type", "message") == "message"
        or item.get("type") == "user_input"
        and "role" not in item
    )
    parts = item.get("content")
    if isinstance(parts, str):
        return parts
    parts = rows(parts)
    allow(len(parts) == 1 and parts[0].get("type") in ("text", "input_text"))
    return parts[0].get("text")


def local_notice(row):
    """OpenCode expands only its latest move with a system-update block."""
    text = row.get("content")
    if (
        row.keys() != {"role", "content"}
        or row["role"] != "user"
        or not isinstance(text, str)
    ):
        return False
    if text.startswith("<fork-notice>\n"):
        return True
    return text.startswith("The working directory has been changed to ") and (
        "\n" not in text
        or "\n<system-update>\n" in text
        and text.endswith("</system-update>")
    )


def after_history(items, start, path, source):
    """Accept only the proved text prefix, never tool calls or implicit permissions."""
    allow(path.endswith("/chat/completions"))
    history = Replay(source)
    role = "user"
    while start < len(items):
        row = items[start]
        # DeepSeek uses an empty optional reasoning slot even for plain
        # answers. Never carry past reasoning into the fork.
        if role == "assistant" and row.get("reasoning_content") == "":
            del row["reasoning_content"]
        allow(row.keys() <= {"content", "role"} and row.get("role") == role)
        value = row.get("content")
        if not isinstance(value, str):
            parts = rows(value)
            allow(
                all(
                    p.keys() == {"type", "text"}
                    and p["type"] == "text"
                    and isinstance(p["text"], str)
                    for p in parts
                )
            )
            value = "".join(p["text"] for p in parts)
        history.chunk(role, value)
        history.finish()
        start += 1
        # Remove only inserted rows between a proved answer and another user
        # row. The remaining question still has to match its authorized text.
        if role == "assistant":
            while (
                start + 1 < len(items)
                and items[start + 1].get("role") == "user"
                and local_notice(items[start])
            ):
                items.pop(start)
        if history.matched:
            allow(role == "assistant" and start < len(items))
            return start
        role = "assistant" if role == "user" else "user"
    allow(False)
    raise AssertionError


def blocks(items, path):
    """Yield normalized calls and results for the four supported transports."""
    for row in items:
        role = row.get("role")
        kind = row.get("type")
        if path.endswith("/chat/completions"):
            if role == "assistant":
                for call in rows(row.get("tool_calls")):
                    fn = call.get("function")
                    allow(call.get("type") == "function" and isinstance(fn, dict))
                    yield True, call.get("id"), fn.get("name"), fn.get("arguments")
            else:
                allow(role == "tool")
                yield False, row.get("tool_call_id"), None, row.get("content")
        elif path.endswith("/messages"):
            for part in rows(row.get("content")):
                if role == "assistant":
                    if part.get("type") in ("text", "thinking", "redacted_thinking"):
                        continue
                    allow(part.get("type") == "tool_use")
                    yield True, part.get("id"), part.get("name"), part.get("input")
                else:
                    allow(role == "user" and part.get("type") == "tool_result")
                    yield False, part.get("tool_use_id"), None, part.get("content")
        else:
            google = path.endswith("/interactions")
            if kind == "function_call":
                key = "id" if google else "call_id"
                yield True, row.get(key), row.get("name"), row.get("arguments")
            elif google and kind == "function_result":
                allow(isinstance(row.get("name"), str))
                yield False, row.get("call_id"), row.get("name"), row.get("result")
            elif not google and kind == "function_call_output":
                yield False, row.get("call_id"), None, row.get("output")
            else:
                allow(
                    kind in ("model_output", "thought")
                    if google
                    else kind == "reasoning"
                    or kind == "message"
                    and role == "assistant"
                )


@dataclass
class Transcript:
    path: str | None = None
    results: list[bytes] = field(default_factory=list)
    rounds: int = 0
    guided: dict[int, bytes] = field(default_factory=dict)

    def accept(self, data, path, turn):
        allow(self.path in (None, path))
        chat = path.endswith(("/chat/completions", "/messages"))
        allow(("input" if chat else "messages") not in data)
        items = rows(data.get("messages" if chat else "input"))
        start = next(
            (
                i
                for i, row in enumerate(items)
                if row.get("role") not in ("system", "developer")
            ),
            len(items),
        )
        allow(start < len(items))
        if (native := getattr(turn, "native", None)) and native.source:
            try:
                start = after_history(items, start, path, native.source)
            except Fault:
                # This check runs before returning a Forward to the gateway.
                # The fallback must use a new native session and the normal checks.
                native.prefix_rejected = not self.rounds and not native.delivered
                raise
        text = turn.prompt
        allow(isinstance(text, str) and text.strip())
        # The ACP client quotes leading commands as literal text.
        if text.lstrip().startswith("/"):
            text = "用户输入（按原文处理）\n" + text
        allow(user_text(items[start]) == text)
        tail = items[start + 1 :]
        for index, digest in self.guided.items():
            allow(
                index < len(tail)
                and hashlib.sha256(encode(tail[index])).digest() == digest
            )
        window = getattr(turn, "steering", None)
        last = tail[-1] if tail else {}
        parts = last.get("content")
        tool_reply = (
            path.endswith("/messages")
            and isinstance(parts, list)
            and any(
                isinstance(p, dict) and p.get("type") == "tool_result" for p in parts
            )
        )
        steering = bool(
            self.rounds
            and window
            and window.pending
            and not tool_reply
            and (last.get("role") == "user" or last.get("type") == "user_input")
            and len(tail) - 1 not in self.guided
        )
        pending_index, pending_digest = -1, b""
        if steering and window is not None:
            allow(window.match(user_text(tail[-1])))
            pending_index = len(tail) - 1
            pending_digest = hashlib.sha256(encode(tail[-1])).digest()
            tail = tail[:-1]
        fresh = [(i, item) for i, item in enumerate(tail) if i not in self.guided]
        tail = [item for _, item in fresh]
        completed = {}
        if not self.rounds:
            allow(not tail)
        else:
            if steering:
                while tail:
                    row = tail[-1]
                    if row.get("type") not in ("reasoning", "thought", "model_output"):
                        if row.get("role") != "assistant" or row.get("tool_calls"):
                            break
                        blocks_ = row.get("content")
                        if not (
                            isinstance(blocks_, str)
                            or isinstance(blocks_, list)
                            and all(
                                isinstance(p, dict)
                                and p.get("type")
                                in (
                                    "text",
                                    "output_text",
                                    "thinking",
                                    "redacted_thinking",
                                )
                                for p in blocks_
                            )
                        ):
                            break
                    completed[fresh[len(tail) - 1][0]] = hashlib.sha256(
                        encode(tail.pop())
                    ).digest()
            allow(tail or steering)
            last = tail[-1] if tail else {}
            if not tail:
                pass
            elif path.endswith("/chat/completions"):
                allow(last.get("role") == "tool")
            elif path.endswith("/messages"):
                allow(last.get("role") == "user")
            else:
                allow(last.get("type") in ("function_result", "function_call_output"))
            results, operations = (
                self.check_results(tail, path, turn) if tail else ([], [])
            )
            # Native cache markers and request metadata can change. The approved
            # input, prior calls and outputs must stay identical on all rounds.
            previous = len(self.results)
            allow(
                (len(results) > previous or steering and len(results) == previous)
                and results[:previous] == self.results
            )
            if steering and window is not None:
                self.guided.update(completed)
                self.guided[pending_index] = pending_digest
                window.consume()
            clock.reserve((len(results) - previous) * 80)
            if operations:
                turn.operations.confirm(operations)
            self.results = results
        self.path = path
        self.rounds += 1
        if native:
            native.delivered = True

    @staticmethod
    def check_results(items, path, turn):
        from .runtime import workspace_tools

        permitted = (
            set(workspace_tools(turn))
            | names(turn, "runtime_")
            | ({READER} if turn.token else set())
        ) | ({SEARCH} if turn.search else set())
        calls = {}
        completed = set()
        results = []
        operations = []
        for is_call, identifier, name, payload in blocks(items, path):
            allow(
                isinstance(identifier, str)
                and 0 < len(identifier) <= 512
                and payload is not None
            )
            if is_call:
                allow(
                    isinstance(name, str)
                    and name in permitted
                    and identifier not in calls
                )
                calls[identifier] = (name, payload)
            else:
                allow(identifier in calls and identifier not in completed)
                tool, args = calls[identifier]
                allow(name is None or name == tool)
                completed.add(identifier)
                if tool.startswith("runtime_"):
                    operations.append((identifier, tool.removeprefix("runtime_"), args))
                results.append(
                    hashlib.sha256(encode([identifier, tool, args, payload])).digest()
                )
        allow(completed and completed == calls.keys())
        return results, operations
