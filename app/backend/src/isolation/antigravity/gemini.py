"""Pinned Gemini API routes. API credentials are never passed to agy."""

import hashlib
import re
from urllib.parse import urlencode

from antigravity_cli.runtime import STEPS
from db import require
from harness_plugins import activity as clock
from harness_plugins import experience
from harness_plugins.catalog import valid
from harness_plugins.protocol import strip_annotations
from personal_connections.incremental import discovery
from personal_credentials.safe import decode, encode
from reader_mcp import TOOL as READER_TOOL

from .. import egress
from ..egress import Forward, Local, Network, Request, Service, allow
from ..platforms import loopback
from ..turn import refusals
from .transcript import Transcript, text

ORIGIN = "https://generativelanguage.googleapis.com"
BRIDGE = "http://127.0.0.1:18081"
# Wire aliases are protocol translations, not a model allowlist. The CLI uses
# this separate route for native titles and approved searches only.
INFERENCE_ALIASES = {"gemini-3.1-pro": "gemini-3.1-pro-preview"}
UTILITY = "/v1beta/models/gemini-3.1-flash-lite:"
# agy attempts to title sessions on a model the user did not select. Satisfy
# that internal UI request locally. Curio schedules its own authorized titles.
NO_TITLE = Local(
    200,
    b'data: {"candidates":[{"content":{"role":"model","parts":[{"text":"Curio"}]},"finishReason":"STOP"}]}\n\n',
    "text/event-stream",
)


def inference_id(native):
    # An ACP option must be a single safe path component. Keep the internal
    # utility endpoint separate from user-selectable generation routes.
    if not isinstance(native, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", native
    ):
        return None
    model = INFERENCE_ALIASES.get(native, native)
    return None if f"/v1beta/models/{model}:" == UTILITY else model


def key(secret):
    require(
        isinstance(secret, str) and re.fullmatch(r"[!-~]{1,512}", secret),
        "LOGIN_REQUIRED",
        403,
    )
    return secret


async def catalog(ctx, secret):
    """Read the authenticated directory, never spend a prompt to check a key."""
    service = Service(ORIGIN, lambda _: NO_TITLE)
    headers = {"x-goog-api-key": key(secret)}
    changes = discovery(ctx)
    conditional = changes.conditional(headers)
    token = None
    seen = set()
    result: dict[str, bool] = {}
    excluded = set()
    # Page tokens are opaque data for this route, never another URL. Bound
    # total bytes even if a service invents new tokens for an empty page.
    remaining = 16 * 1024**2
    while True:
        ctx.authorize()
        params = {"pageSize": "1000"}
        if token:
            headers.pop("if-none-match", None)
            params["pageToken"] = token
        msg = Forward("/v1beta/models?" + urlencode(params), headers)
        async with egress.exchange(ctx, service, "GET", msg) as response:
            if not token and conditional and response.status_code == 304:
                ctx.authorize()
                return changes.unchanged()
            tag = getattr(response, "headers", {}).get("etag")
            require(
                response.status_code == 200,
                "LOGIN_REQUIRED"
                if response.status_code in (400, 401, 403)
                else "MODEL_UNAVAILABLE",
                503,
            )
            raw = await egress.bounded(response, min(remaining, 4 * 1024**2))
            remaining -= len(raw)
            data = decode(raw)
        ctx.authorize()
        require(
            isinstance(data, dict) and isinstance(data.get("models"), list),
            "MODEL_UNAVAILABLE",
            503,
        )
        for entry in data["models"]:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            if not valid(name) or not name.startswith("models/"):
                continue
            native = name.removeprefix("models/")
            changes.source(native, entry)
            methods = entry.get("supportedGenerationMethods")
            if "supportedGenerationMethods" in entry and (
                not isinstance(methods, list) or "generateContent" not in methods
            ):
                excluded.add(native)
                result.pop(native, None)
            elif native not in excluded:
                result[native] = methods is not None or result.get(native, False)
        token = data.get("nextPageToken")
        if token is None or token == "":
            if not seen:
                changes.remember(tag, result)
            return result
        require(
            remaining > 0
            and valid(token)
            and len(token.encode()) <= 4096
            and token not in seen,
            "MODEL_UNAVAILABLE",
            503,
        )
        seen.add(token)


def safe_content(value):
    if isinstance(value, dict):
        for k, v in value.items():
            allow(
                k.replace("_", "").lower()
                not in {
                    "filedata",
                    "fileuri",
                    "inlinedata",
                    "urlcontext",
                    "cachedcontent",
                    "codeexecution",
                }
            )
            safe_content(v)
    elif isinstance(value, list):
        for item in value:
            safe_content(item)


def mcp_catalog(turn, history):
    """The CLI advertises one generic dispatcher, not the individual schemas."""
    servers = {}
    if turn.reader and turn.token:
        servers["curio"] = {READER_TOOL["name"]: READER_TOOL["inputSchema"]}
    if history.operations and turn.operations:
        servers["runtime"] = {
            name: tool["inputSchema"]
            for name, tool in turn.operations.tools.items()
            if name in history.operations
        }
    return servers


def tools(body, turn, history, *, search):
    """Offer only the dispatcher's current resources, never host tool locations."""
    catalog = mcp_catalog(turn, history)
    permitted = {STEPS} if history.checklist else set()
    if catalog:
        permitted.add("call_mcp_tool")
    if search:
        permitted.add("search_web")
    wanted = []
    for group in body.pop("tools", []):
        allow(
            isinstance(group, dict)
            and set(strip_annotations(group)) == {"functionDeclarations"}
        )
        for step in group["functionDeclarations"]:
            name = step["name"]
            # Only registered resources can be offered. Default agents advertise
            # additional local commands even with command execution denied.
            if name not in permitted:
                continue
            if name == "call_mcp_tool":
                # Keep agy's outer function signature. Tool schemas are already
                # public MCP data; do not include launcher commands or env.
                step["description"] = (
                    "Call one authorized MCP tool. Set ServerName and ToolName "
                    "to the outer and inner keys below. Arguments must be a JSON "
                    "object matching that tool's exact input schema. Use only "
                    "the listed fields. No tool discovery is needed. "
                    + encode(catalog).decode("utf-8")
                )
            wanted.append(step)
            permitted.remove(name)
    if wanted:
        body["tools"] = [{"functionDeclarations": wanted}]


def gateway(ctx, secret, turn, history=None):
    history = history or Transcript()
    model = inference_id(turn.model.id)
    require(model, "MODEL_UNAVAILABLE", 503)
    selected = f"/v1beta/models/{model}:streamGenerateContent"
    sent = set()

    def dispatch(req: Request):
        ctx.authorize()
        allow(req.method == "POST")
        if req.path == UTILITY + "streamGenerateContent" and req.query == "alt=sse":
            return NO_TITLE
        body = decode(req.body)
        if isinstance(body, dict):
            strip_annotations(body)
        allow(
            type(body) is dict
            and body.get("contents")
            and set(body)
            <= {"contents", "generationConfig", "systemInstruction", "tools"}
        )
        safe_content(body)
        query = None
        if req.path == UTILITY + "generateContent":
            allow(
                sent
                and turn.search
                and not req.query
                and body.get("tools") == [{"googleSearch": {}}]
            )
            allow(len(body["contents"]) == 1)
            query = text(body["contents"][0])
            path = req.path
        else:
            allow(req.path == selected and req.query == "alt=sse")
            tools(body, turn, history, search=turn.search)
            history.accept(body["contents"], turn)
            path = selected + "?alt=sse"
        key_id = (path, hashlib.sha256(encode(body["contents"])).digest())
        allow(key_id not in sent)
        clock.reserve(len(key_id[1]) + len(path) + 160)
        sent.add(key_id)
        experience.gemini(turn, body)
        message = Forward(
            path,
            {"x-goog-api-key": key(secret), "content-type": "application/json"},
            encode(body),
            generation=query is None,
            on_error=refusals(turn, search="search_web") if query is None else None,
        )
        return history.search(ctx, query, message) if query is not None else message

    return Network(ctx, {loopback(BRIDGE): Service(ORIGIN, dispatch)})


def configure(plan):
    plan.env.update(
        GEMINI_API_KEY="noncredential", GOOGLE_GEMINI_BASE_URL=loopback(BRIDGE)
    )
