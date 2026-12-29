"""OpenCode provider protocols, never a general HTTP proxy."""

import asyncio
import re
import time

from db import require
from harness_plugins import activity as clock
from harness_plugins import experience
from harness_plugins.protocol import strip_annotations
from opencode.runtime import READER, SEARCH
from personal_credentials.safe import decode, encode

from ..egress import Forward, Local, Network, Service, allow
from ..operations import names
from ..platforms import loopback
from ..proxy_dns import Resolver
from ..turn import refusals
from .runtime import INTERNAL, OFFICIAL, native_id, workspace_tools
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
    # Project known generation controls only. Unrecognized destinations,
    # identities, persistent state and executable hooks must never pass through.
    allow(
        data.keys()
        <= {
            "model",
            "messages",
            "input",
            "system",
            "system_instruction",
            "instructions",
            "stream",
            "tools",
            "tool_choice",
            "parallel_tool_calls",
            "stream_options",
            "store",
            "prompt_cache_key",
            "max_tokens",
            "max_output_tokens",
            "max_completion_tokens",
            "stop",
            "stop_sequences",
            "thinking",
            "reasoning",
            "reasoning_effort",
            "text",
            "response_format",
            "include",
            "temperature",
            "seed",
            "top_p",
            "top_k",
            "frequency_penalty",
            "presence_penalty",
            "generation_config",
            "output_config",
            "verbosity",
            "logprobs",
            "top_logprobs",
        }
    )
    permitted = (
        set(workspace_tools(turn))
        | names(turn, "runtime_")
        | ({READER} if turn.token else set())
    ) | ({SEARCH} if turn.search else set())
    tools = data.get("tools", [])
    allow(isinstance(tools, list))
    if workspace_tools(turn):
        # OpenCode also advertises worktree removal with edit permissions.
        # A private invocation has no authority to manage worktrees.
        tools[:] = [
            t
            for t in tools
            if not (
                isinstance(t, dict)
                and isinstance(fn := t.get("function", t), dict)
                and fn.get("name") == "opencode_worktree_remove"
            )
        ]
    allow(len(tools) <= len(permitted))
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


def search_args(data):
    allow(isinstance(data, dict))
    strip_annotations(data)
    allow(
        data.keys() == {"jsonrpc", "method", "id", "params"}
        and data["jsonrpc"] == "2.0"
        and data["method"] == "tools/call"
        and type(data["id"]) in (str, int)
    )
    params = data["params"]
    allow(isinstance(params, dict))
    strip_annotations(params)
    allow(params.keys() == {"name", "arguments"} and params["name"] == "web_search_exa")
    args = params["arguments"]
    allow(isinstance(args, dict))
    strip_annotations(args)
    allow(
        args.keys() <= {"query", "numResults"}
        and isinstance(args.get("query"), str)
        and args["query"].strip()
        and len(args["query"]) <= 2048
    )
    if "numResults" in args:
        count = args["numResults"]
        allow(type(count) is int and 1 <= count <= 50)
    return args


class Inference:
    def __init__(self, ctx, secret, turn):
        self.ctx, self.turn = ctx, turn
        self.active = False
        self.permits = {}
        self.counts = {}
        self.ready = asyncio.Event()
        self.completed = set()
        self.returned = set()
        self.transcript = Transcript()
        self.headers = authentication(ctx.profile, secret)
        self.name, self.model = native_id(ctx.profile, turn.model).split("/", 1)
        self.path = ""
        resolver = None
        profile = ctx.profile
        if profile.kind == "custom":
            allow(
                profile.endpoint_id
                and profile.base_url
                and profile.protocol == "openai_chat"
                and self.name == "ct-custom"
            )
            origin, upstream = loopback(INTERNAL), profile.base_url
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
            if self.name == "openai":
                # Only the fixed API host can use the pre-HTTP TLS fallback.
                resolver = Resolver(name)
        services = {origin: Service(upstream, self.call, resolver=resolver)}
        if turn.search:
            services[EXA] = Service(EXA, self.request_search, search=True)
        self.network = Network(ctx, services)

    def permit(self, key, raw):
        query = raw.get("query")
        count = raw.get("numResults")
        allow(
            isinstance(key, str)
            and 0 < len(key) <= 512
            and isinstance(query, str)
            and query.strip()
            and len(query) <= 2048
            and ("numResults" not in raw or type(count) is int and 1 <= count <= 50)
        )
        if key in self.completed:
            return
        if key in self.permits:
            allow(self.permits[key] == query and self.counts.get(key) == count)
        else:
            clock.reserve(256 + len(query.encode()) + len(key.encode()))
            self.permits[key] = query
            self.counts[key] = count
        self.ready.set()

    def matching(self, args):
        matches = [
            k
            for k, q in self.permits.items()
            if q == args["query"]
            and k not in self.completed
            and (self.counts.get(k) is None or self.counts[k] == args.get("numResults"))
        ]
        allow(len(matches) <= 1)
        return matches[0] if matches else None

    async def request_search(self, req):
        # ACP and MCP can arrive in either order. Do not wait on malformed
        # arguments or spend another query's approval on a concurrent request.
        args = search_args(decode(req.body))
        async with clock.watch(clock.PAIR, "TOOL_AUTH_TIMEOUT"):
            while not self.matching(args):
                self.ctx.authorize()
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
        permit = self.matching(search_args(data))
        allow(permit)
        self.completed.add(permit)
        self.permits.pop(permit, None)
        self.counts.pop(permit, None)
        return Forward(
            "/mcp",
            {
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
            },
            encode(data),
            delivered=lambda: self.returned.add(permit),
            receipt=lambda event: bool(
                event.get("jsonrpc") == "2.0"
                and type(event.get("id")) is type(data["id"])
                and event.get("id") == data["id"]
                and "error" not in event
                and isinstance(event.get("result"), dict)
                and not event["result"].get("isError")
                and isinstance(event["result"].get("content"), list)
            ),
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
            # OpenCode selects Chat Completions for some text-only OpenAI models.
            # Keep the origin, model and transcript checks for either wire format.
            allow(
                req.path == self.path
                or (
                    self.name == "openai"
                    and self.turn.model.function_tools is False
                    and req.path == "/v1/chat/completions"
                )
            )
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
        strip_annotations(data)
        validate_tools(data, self.turn)
        self.transcript.accept(data, req.path, self.turn)
        experience.apply(self.turn, data, req.path)
        headers = {
            "accept": "text/event-stream",
            "content-type": "application/json",
            **self.headers,
        }
        if anthropic:
            headers["anthropic-version"] = "2023-06-01"
        path = "/chat/completions" if self.ctx.profile.kind == "custom" else req.path
        return Forward(
            path + ("?beta=true" if req.query else ""),
            headers,
            encode(data),
            generation=True,
            on_error=refusals(self.turn, read=READER, search=SEARCH),
        )
