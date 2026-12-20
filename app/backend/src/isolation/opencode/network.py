"""OpenCode provider protocols, never a general HTTP proxy."""

import asyncio
import re
import time

from db import require
from opencode.runtime import READER, SEARCH
from personal_credentials.safe import decode, encode

from ..egress import Forward, Local, Network, Service, allow
from .runtime import INTERNAL, OFFICIAL, native_id
from .transcript import Transcript

DESTINATIONS = {
    "openai": ("api.openai.com", "/v1/responses"),
    "anthropic": ("api.anthropic.com", "/v1/messages"),
    "google": ("generativelanguage.googleapis.com", "/v1beta/interactions"),
    "deepseek": ("api.deepseek.com", "/chat/completions"),
    "alibaba-cn": ("dashscope.aliyuncs.com", "/compatible-mode/v1/chat/completions"),
    "alibaba": ("dashscope-intl.aliyuncs.com", "/compatible-mode/v1/chat/completions"),
    "zhipuai": ("open.bigmodel.cn", "/api/paas/v4/chat/completions"),
    "zai": ("api.z.ai", "/api/paas/v4/chat/completions"),
    "moonshotai-cn": ("api.moonshot.cn", "/v1/chat/completions"),
    "moonshotai": ("api.moonshot.ai", "/v1/chat/completions"),
}
EXA = "https://mcp.exa.ai"


def checked(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[!-~]{1,8192}", value),
        "OPENCODE_AUTH",
        503,
    )
    return value


def authentication(p, secret):
    if p.purpose == "anonymous":
        allow(not secret and p.kind in ("free", "custom"))
        return {}
    allow(isinstance(secret, dict))
    if p.purpose == "oauth":
        allow(p.kind == "console" and secret.get("type") == "oauth")
        require(secret["expires"] > time.time() * 1000, "OPENCODE_AUTH", 503)
        return {
            "authorization": "Bearer " + checked(secret["access"]),
            "x-org-id": checked(secret["orgID"]),
        }
    allow(p.purpose == "api_key" and secret.get("type") in {"key", "api"})
    key = checked(secret["key"])
    if p.provider == "anthropic":
        return {"x-api-key": key}
    if p.provider == "google":
        return {"x-goog-api-key": key}
    return {"authorization": "Bearer " + key}


def validate_tools(data, turn):
    permitted = ({READER} if turn.token else set()) | (
        {SEARCH} if turn.search else set()
    )
    tools = data.get("tools", [])
    allow(isinstance(tools, list) and len(tools) <= len(permitted))
    for tool in tools:
        allow(isinstance(tool, dict) and tool.get("type", "function") == "function")
        name = tool.get("function", tool).get("name")
        allow(name in permitted)
        permitted.remove(name)
    allow(
        not {
            "mcp_servers",
            "previous_response_id",
            "previous_interaction_id",
            "file_ids",
            "background",
            "web_search_options",
            "connectors",
            "conversation",
            "computer_use",
            "response_url",
        }
        & data.keys()
    )
    if "store" in data:
        allow(data["store"] is False)
    data.pop("prompt_cache_key", None)


class Inference:
    def __init__(self, ctx, secret, turn):
        self.ctx, self.turn = ctx, turn
        self.active = False
        self.permits = {}
        self.ready = asyncio.Event()
        self.completed = set()
        self.transcript = Transcript()
        self.headers = authentication(ctx.profile, secret)
        self.name, self.model = native_id(ctx.profile, turn.model).split("/", 1)
        self.path = ""
        profile = ctx.profile
        if profile.kind == "custom":
            allow(
                profile.endpoint_id
                and profile.base_url
                and profile.protocol == "openai_chat"
                and self.name == "ct-custom"
            )
            origin, upstream = INTERNAL, profile.base_url
            self.path = "/v1/chat/completions"
        elif profile.provider == "opencode":
            allow(
                self.name in ("opencode", "opencode-go")
                and (
                    profile.kind != "free"
                    or (
                        self.name == "opencode"
                        and turn.model.billing == "free"
                        and turn.model.source == "free"
                    )
                )
                and (turn.model.source == "go") == (self.name == "opencode-go")
            )
            origin = upstream = OFFICIAL
        else:
            allow(self.name == profile.provider and self.name in DESTINATIONS)
            name, self.path = DESTINATIONS[self.name]
            origin = upstream = "https://" + name
        services = {origin: Service(upstream, self.call)}
        if turn.search:
            services[EXA] = Service(EXA, self.request_search, search=True)
        self.network = Network(ctx, services)

    async def request_search(self, req):
        # ACP events and MCP use different transports. Wait for the matching
        # tool arguments before authorizing one outbound search.
        data = decode(req.body)
        query = data["params"]["arguments"]["query"]
        async with asyncio.timeout(2):
            while not any(
                q == query and key not in self.completed
                for key, q in self.permits.items()
            ):
                self.ready.clear()
                await self.ready.wait()
        return self.search(req)

    def search(self, req):
        self.ctx.authorize()
        allow(
            self.active
            and self.turn.search
            and req.method == "POST"
            and req.path == "/mcp"
            and not req.query
        )
        data = decode(req.body)
        allow(
            data.keys() == {"jsonrpc", "method", "id", "params"}
            and data["jsonrpc"] == "2.0"
            and data["method"] == "tools/call"
        )
        params = data["params"]
        args = params["arguments"]
        allow(
            params.keys() == {"name", "arguments"}
            and params["name"] == "web_search_exa"
            and set(args) == {"query", "numResults"}
            and isinstance(args.get("query"), str)
            and 0 < len(args["query"]) <= 2048
            and args["numResults"] == 8
        )
        permit = next(
            (
                k
                for k, q in self.permits.items()
                if q == args["query"] and k not in self.completed
            ),
            None,
        )
        allow(permit)
        self.completed.add(permit)
        return Forward(
            "/mcp",
            {
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
            },
            encode(data),
        )

    def call(self, req):
        self.ctx.authorize()
        if (
            self.ctx.profile.provider == "opencode"
            and req.method == "GET"
            and req.path == "/console/api/v2/config"
        ):
            # Never allow a workspace configuration to install a remote plugin.
            return Local(200, b"{}")
        allow(self.active and req.method == "POST")
        if self.path:
            allow(req.path == self.path)
        else:
            root = "/inference/" + ("go/" if self.name == "opencode-go" else "")
            allow(
                req.path
                in {
                    root + s
                    for s in (
                        "openai/v1/chat/completions",
                        "openai/v1/responses",
                        "anthropic/v1/messages",
                        "google/v1beta/interactions",
                    )
                }
            )
        anthropic = req.path.endswith("/messages")
        allow(not req.query or anthropic and req.query == "beta=true")
        data = decode(req.body)
        allow(data.get("model") == self.model and data.get("stream") is True)
        validate_tools(data, self.turn)
        self.transcript.accept(data, req.path, self.turn)
        headers = {
            "accept": "text/event-stream",
            "content-type": "application/json",
            **self.headers,
        }
        if anthropic:
            headers["anthropic-version"] = "2023-06-01"
        path = "/chat/completions" if self.ctx.profile.kind == "custom" else req.path
        return Forward(
            path + ("?beta=true" if req.query else ""), headers, encode(data)
        )
