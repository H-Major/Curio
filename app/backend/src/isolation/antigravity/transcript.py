"""Gemini RPCs must belong to the active ACP turn and observed tool calls."""

import asyncio
import hashlib
from dataclasses import replace

from antigravity_cli.client import allowed_operation, allowed_read
from antigravity_cli.runtime import READ, SEARCH, STEPS
from harness_plugins import activity as clock
from harness_plugins import agent
from personal_credentials.safe import encode

from ..egress import Forward, allow


def digest(value):
    return hashlib.sha256(encode(value)).digest()


def text(content):
    allow(isinstance(content, dict) and content.get("role", "user") == "user")
    parts = content.get("parts", [])
    allow(
        isinstance(parts, list)
        and len(parts) == 1
        and isinstance(parts[0], dict)
        and set(parts[0]) == {"text"}
    )
    value = parts[0]["text"]
    allow(isinstance(value, str) and value)
    return value


def search_result(event, wrapped):
    if "error" in event:
        return False
    if wrapped:
        event = event.get("response")
    return (
        isinstance(event, dict)
        and "error" not in event
        and isinstance(event.get("candidates"), list)
        and any(
            isinstance(row, dict)
            and isinstance(row.get("content"), dict)
            and row["content"].get("parts")
            and row.get("finishReason") in (None, "STOP")
            for row in event["candidates"]
        )
    )


class Transcript:
    def __init__(
        self, operations: set[str] | frozenset[str] = frozenset(), *, checklist=False
    ):
        self.checklist = checklist
        self.operations = operations
        self.returned = set()
        self.reads = set()
        self.prefix = ()
        self.events = {}
        self.completed = set()
        self.searched = set()
        self.ready = asyncio.Event()

    def observe(self, item, turn=None):
        name = item.get("name")
        key = item.get("toolCallId")
        raw = item.get("rawInput")
        if turn and item.get("status") == "completed":
            if key in self.returned:
                turn.delivered("search")
            if key in self.reads:
                turn.read_receipt()
        if (
            name not in (READ, SEARCH, STEPS)
            or not isinstance(key, str)
            or not 0 < len(key) <= 512
            or key in self.completed
            or not isinstance(raw, dict)
        ):
            return
        if allowed_read(item):
            self.reads.add(key)
        elif not (
            allowed_operation(item, self.operations)
            or name == SEARCH
            and set(raw) == {"query"}
            or self.checklist
            and name == STEPS
            and agent.checklist(raw, "steps", "title")
        ):
            return
        evidence = (name, digest(raw))
        allow(self.events.get(key, evidence) == evidence)
        if key not in self.events:
            clock.reserve(320 + len(key.encode()))
        self.events[key] = evidence
        self.ready.set()

    async def search(self, ctx, query, message, *, wrapped=False):
        # ACP notifications and the local HTTP request may arrive in either order.
        expected = (SEARCH, digest({"query": query}))
        async with clock.watch(clock.PAIR, "TOOL_AUTH_TIMEOUT"):
            while True:
                ctx.authorize()
                self.ready.clear()
                matches = [
                    k
                    for k, v in self.events.items()
                    if v == expected and k not in self.searched
                ]
                allow(len(matches) <= 1)
                if matches:
                    key = matches[0]
                    self.searched.add(key)
                    if isinstance(message, Forward):
                        return replace(
                            message,
                            delivered=lambda key=key: self.returned.add(key),
                            receipt=lambda event: search_result(event, wrapped),
                        )
                    return message
                await self.ready.wait()

    def accept(self, contents, turn):
        allow(isinstance(contents, list) and contents)
        history = tuple(digest(row) for row in contents)
        if not self.prefix:
            allow(len(contents) == 1)
            check_input(contents[0], turn.prompt)
        else:
            offset = len(self.prefix)
            allow(history[:offset] == self.prefix and len(history) > offset)
            added = contents[offset:]
            window = getattr(turn, "steering", None)
            if added[-1].get("role") == "user" and window and window.pending:
                check_input(added[-1], window.pending[0]["text"])
                prior = added[:-1]
                while (
                    prior
                    and prior[-1].get("role") == "model"
                    and all(
                        p and set(p) <= {"text", "thought", "thoughtSignature"}
                        for p in prior[-1]["parts"]
                    )
                ):
                    prior.pop()
                if prior:
                    self.continuation(prior, turn)
                window.consume()
            else:
                self.continuation(added, turn)
        self.prefix = history

    def continuation(self, rows, turn):
        pending = {}
        operations = []
        used = set()
        for row in rows:
            allow(
                isinstance(row, dict)
                and row.get("role") in ("model", "function")
                and isinstance(row.get("parts"), list)
                and row["parts"]
            )
            for part in row["parts"]:
                allow(isinstance(part, dict))
                if "functionCall" in part:
                    allow(set(part) <= {"functionCall", "thoughtSignature"})
                    action = part["functionCall"]
                    key, name = action["id"], action["name"]
                    allow(
                        key not in used
                        and self.events.get(key) == (name, digest(action["args"]))
                        and (
                            (
                                name == READ
                                and (
                                    (key in self.reads and turn.reader and turn.token)
                                    or allowed_operation(
                                        {"name": name, "rawInput": action["args"]},
                                        self.operations,
                                    )
                                )
                            )
                            or (name == SEARCH and turn.search and key in self.searched)
                            or (name == STEPS and self.checklist)
                        )
                    )
                    if name == READ and key not in self.reads:
                        args = action["args"]
                        operations.append((key, args["ToolName"], args["Arguments"]))
                    pending[key] = name
                    used.add(key)
                elif "functionResponse" in part:
                    allow(set(part) <= {"functionResponse", "thoughtSignature"})
                    reply = part["functionResponse"]
                    key = reply["id"]
                    allow(
                        key in pending
                        and pending.pop(key) == reply["name"]
                        and "response" in reply
                    )
                else:
                    allow(part and set(part) <= {"text", "thought", "thoughtSignature"})
        allow(not pending and "functionResponse" in rows[-1]["parts"][-1])
        # Each authorized native tool ID can extend the transcript once.
        if operations:
            turn.operations.confirm(operations)
        self.completed.update(used)
        for key in used:
            del self.events[key]


def check_input(content, prompt):
    value = text(content)
    allow(isinstance(prompt, str) and prompt.strip())
    if prompt.lstrip().startswith("/"):
        prompt = "用户输入（按原文处理）\n" + prompt
    # agy wraps the user message with environment metadata.
    opening = "<USER_REQUEST>\n" + prompt + "\n</USER_REQUEST>"
    tail = value[len(opening) :].strip()
    allow(
        value == prompt
        or (
            value.startswith(opening)
            and tail.startswith("<ADDITIONAL_METADATA>")
            and tail.endswith(("</USER_SETTINGS_CHANGE>", "</ADDITIONAL_METADATA>"))
            and "<USER_REQUEST>" not in tail
        )
    )
