"""A single typed Responses channel. No shell, generic HTTP, account switch or replay."""

import hashlib
import re

from db import require
from personal_credentials.safe import decode, encode

from .. import egress
from ..egress import Forward, Network, Service, allow
from . import quota
from .authorization import API, CHAT, CHECK, account_check, headers, routing, upstream

OAUTH_MODELS = "/backend-api/codex/models?client_version="
USAGE = "/backend-api/wham/usage"
OAUTH_PATH = "/backend-api/codex/responses"
API_PATH = "/v1/responses"
READER = "mcp__curiotree_attachments"


async def directory(ctx, auth):
    ctx.authorize()
    oauth = ctx.profile.purpose == "oauth"
    request = Forward(
        OAUTH_MODELS + ctx.program.version if oauth else "/v1/models", headers(auth)
    )
    service = upstream(CHAT if oauth else API, lambda _: egress.Local(403, b"{}"))
    async with egress.exchange(ctx, service, "GET", request) as response:
        require(
            response.status_code == 200,
            "LOGIN_REQUIRED"
            if response.status_code in {401, 403}
            else "MODEL_UNAVAILABLE",
            503,
        )
        data = decode(await egress.bounded(response, 4 * 1024**2))
    ctx.authorize()
    result = set()
    for item in data["models" if oauth else "data"]:
        name = item["slug" if oauth else "id"]
        if (
            re.fullmatch(r"[a-zA-Z0-9.-]{1,128}", name)
            and item.get("visibility", "list") == "list"
        ):
            result.add(name)
    require(result, "MODEL_UNAVAILABLE", 503)
    return result


def project(tools, read, search):
    result = []
    for tool in tools:
        kind = tool.get("type")
        if kind == "web_search" and search:
            result.append({"type": "web_search", "external_web_access": True})
        if not read:
            continue
        if kind == "tool_search":
            allow(tool.get("execution") == "client")
            result.append(tool)
        if kind == "namespace" and tool.get("name") == READER:
            allow(all(part.get("name") == "read_attachment" for part in tool["tools"]))
            result.append(tool)
        if kind == "function" and tool.get("name") == READER + "__read_attachment":
            result.append(tool)
    return result


def native_context(items):
    """Codex can add one environment envelope before the actual user message."""
    envelope = False
    for item in items:
        allow(item["type"] == "message")
        parts = item["content"]
        allow(not envelope and all(p["type"] == "input_text" for p in parts))
        if item.get("role") in ("system", "developer"):
            continue
        allow(item.get("role") == "user" and len(parts) == 1)
        value = parts[0].get("text", "")
        allow(isinstance(value, str))
        value = value.strip()
        allow(
            value.startswith("<environment_context>")
            and value.endswith("</environment_context>")
            and value.count("<environment_context>") == 1
            and value.count("</environment_context>") == 1
        )
        envelope = True


def content(items, read, search, vision):
    allow(isinstance(items, list) and items)
    for item in items:
        kind = item.get("type")
        if kind == "tool_search_output":
            allow(read)
            item["tools"] = project(item["tools"], read, search)
        elif kind in ("tool_search_call", "function_call_output"):
            allow(read)
        elif kind == "function_call":
            allow(
                read
                and item.get("namespace") == READER
                and item.get("name") == "read_attachment"
            )
        elif kind == "web_search_call":
            allow(search)
        elif kind == "message":
            for part in item["content"]:
                if part["type"] == "input_image":
                    allow(
                        vision and part.get("image_url", "").startswith("data:image/")
                    )
                else:
                    allow(part["type"] in ("input_text", "output_text"))
        else:
            allow(kind in ("reasoning", "compaction"))


class Channel:
    def __init__(self, ctx, auth, turn, *, reporting=False):
        self.ctx = ctx
        self.reporting = reporting
        self.auth = auth
        self.turn = turn
        self.oauth = ctx.profile.purpose == "oauth"
        self.ready = False
        self.hashes = set()
        self.prefix = ()
        self.quota_requested = False
        self.usage_state = None
        self.windows = {}
        self.check_requested = self.checked = False

    @property
    def quota_available(self):
        return self.oauth and (
            self.reporting or bool(getattr(self.turn, "quota", None))
        )

    def routed(self, status, raw):
        selected = routing(self.auth, status, raw)
        self.checked = True
        return selected

    def usage(self, status, raw):
        self.usage_state, self.windows, result = quota.usage(
            status, raw, self.auth["tokens"]["account_id"]
        )
        return result

    def dispatch(self, req):
        self.ctx.authorize()
        if req.path == CHECK and self.oauth:
            message = account_check(req, self.auth)
            if not self.reporting:
                return message
            allow(not self.check_requested)
            self.check_requested = True
            return Forward(CHECK, message.headers, transform=self.routed)
        if req.path == USAGE:
            allow(
                self.quota_available
                and not self.quota_requested
                and (not self.reporting or self.checked)
                and req.method == "GET"
                and not req.body
                and not req.query
            )
            self.quota_requested = True
            return Forward(USAGE, headers(self.auth), transform=self.usage)
        allow(
            not self.reporting
            and self.ready
            and self.turn
            and req.method == "POST"
            and not req.query
            and req.path == (OAUTH_PATH if self.oauth else API_PATH)
        )
        body = decode(req.body)
        turn = self.turn
        read = bool(turn.reader)
        allow(
            body["model"] == turn.model.id
            and body["store"] is False
            and body["stream"] is True
            and body.get("tool_choice", "auto") == "auto"
            and set(body)
            <= {
                "model",
                "instructions",
                "input",
                "tools",
                "tool_choice",
                "parallel_tool_calls",
                "reasoning",
                "store",
                "stream",
                "stream_options",
                "text",
                "include",
                "prompt_cache_key",
                "client_metadata",
            }
        )
        allow(body.get("reasoning", {}).get("effort") == turn.effort)
        content(body["input"], read, turn.search, bool(turn.images))
        tools = project(body.pop("tools", []), read, turn.search)
        if tools:
            body["tools"] = tools
        # Do not persist native installation, workspace or turn identifiers
        # upstream, or allow the CLI to switch caches between users.
        body.pop("client_metadata", None)
        body.pop("prompt_cache_key", None)
        key = hashlib.sha256(encode(body["input"])).digest()
        allow(key not in self.hashes and len(self.hashes) < 64)
        self.bind_input(body["input"])
        self.hashes.add(key)
        return Forward(
            req.path,
            headers(self.auth)
            | {"accept": "text/event-stream", "content-type": "application/json"},
            encode(body),
        )

    def bind_input(self, items):
        """Only one authorized user message and the newly paired reader calls."""
        # The two pinned CLIs add ephemeral IDs and timestamps to messages.
        prefix = tuple(
            hashlib.sha256(
                encode(
                    {
                        k: v
                        for k, v in item.items()
                        if k not in ("id", "internal_chat_message_metadata_passthrough")
                    }
                )
            ).digest()
            for item in items
        )
        if not self.prefix:
            native_context(items[:-1])
            allow(
                items[-1]["type"] == "message"
                and items[-1].get("role") == "user"
                and isinstance(self.turn.prompt, str)
                and self.turn.prompt.strip()
            )
            parts = items[-1]["content"]
            images = self.turn.images or []
            allow(
                len(parts) == 1 + len(images)
                and parts[0]["type"] == "input_text"
                and parts[0].get("text") == self.turn.prompt
            )
            for part, img in zip(parts[1:], images, strict=True):
                allow(
                    part["type"] == "input_image"
                    and part["image_url"]
                    == "data:" + img["mime_type"] + ";base64," + img["data"]
                )
        else:
            size = len(self.prefix)
            allow(
                self.turn.reader
                and len(prefix) > size
                and prefix[:size] == self.prefix
                and items[-1]["type"] in ("function_call_output", "tool_search_output")
            )
            seen = {i.get("call_id") for i in items[:size] if i.get("call_id")}
            pending = {}
            for item in items[size:]:
                kind = item["type"]
                if kind in ("reasoning", "compaction", "web_search_call"):
                    continue
                if kind == "message":
                    allow(
                        item.get("role") == "assistant"
                        and all(p["type"] == "output_text" for p in item["content"])
                    )
                    continue
                cid = item.get("call_id")
                allow(isinstance(cid, str) and 0 < len(cid) <= 512)
                if kind in ("function_call", "tool_search_call"):
                    allow(cid not in seen)
                    if kind == "tool_search_call":
                        allow(item.get("execution") == "client")
                    seen.add(cid)
                    pending[cid] = (
                        "tool_search_output"
                        if kind == "tool_search_call"
                        else "function_call_output"
                    )
                else:
                    allow(pending.pop(cid, None) == kind)
                    if kind == "tool_search_output":
                        allow(item.get("execution") == "client")
                    else:
                        allow("output" in item)
            allow(not pending)
        self.prefix = prefix

    def network(self):
        origin = CHAT if self.oauth else API
        routes = {origin: upstream(origin, self.dispatch)}
        if not self.oauth:
            # API-key mode must never contact ChatGPT for OAuth or catalog
            # discovery. Keep the CLI from retrying an inaccessible host.
            routes[CHAT] = Service(CHAT, lambda _: egress.Local(404, b"{}"))
        return Network(self.ctx, routes)
