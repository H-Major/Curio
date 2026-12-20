"""Gemini RPCs must belong to the active ACP turn and observed tool calls."""

import asyncio
import hashlib

from antigravity_cli.client import allowed_read
from antigravity_cli.runtime import READ, SEARCH
from personal_credentials.safe import encode

from ..egress import allow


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


class Transcript:
    def __init__(self):
        self.prefix = ()
        self.events = {}
        self.completed = set()
        self.searched = set()
        self.ready = asyncio.Event()

    def observe(self, item):
        name = item.get("name")
        key = item.get("toolCallId")
        raw = item.get("rawInput")
        if (
            name not in (READ, SEARCH)
            or not isinstance(key, str)
            or not 0 < len(key) <= 512
            or key in self.completed
            or not isinstance(raw, dict)
        ):
            return
        if not (allowed_read(item) or name == SEARCH and set(raw) == {"query"}):
            return
        evidence = (name, digest(raw))
        allow(
            self.events.get(key, evidence) == evidence
            and len(self.events) + len(self.completed) < 256
        )
        self.events[key] = evidence
        self.ready.set()

    async def search(self, ctx, query, message):
        # ACP notifications and the local HTTP request may arrive in either order.
        expected = (SEARCH, digest({"query": query}))
        async with asyncio.timeout(2):
            while True:
                ctx.authorize()
                self.ready.clear()
                for key, request in self.events.items():
                    if request == expected and key not in self.searched:
                        self.searched.add(key)
                        return message
                await self.ready.wait()

    def accept(self, contents, turn):
        allow(isinstance(contents, list) and contents)
        history = tuple(digest(row) for row in contents)
        if not self.prefix:
            allow(len(contents) == 1)
            value = text(contents[0])
            prompt = turn.prompt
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
                    and tail.endswith(
                        ("</USER_SETTINGS_CHANGE>", "</ADDITIONAL_METADATA>")
                    )
                    and "<USER_REQUEST>" not in tail
                )
            )
        else:
            offset = len(self.prefix)
            allow(history[:offset] == self.prefix and len(history) > offset)
            self.continuation(contents[offset:], turn)
        self.prefix = history

    def continuation(self, rows, turn):
        pending = {}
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
                            (name == READ and turn.reader and turn.token)
                            or (name == SEARCH and turn.search and key in self.searched)
                        )
                    )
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
        self.completed.update(used)
        for key in used:
            del self.events[key]
