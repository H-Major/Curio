"""Pinned Gemini API routes. API credentials are never passed to agy."""

import hashlib
import re

from db import require
from personal_credentials.safe import decode, encode

from .. import egress
from ..egress import Forward, Local, Network, Request, Service, allow
from .transcript import Transcript, text

ORIGIN = "https://generativelanguage.googleapis.com"
BRIDGE = "http://127.0.0.1:18081"
# Wire aliases are protocol translations, not a model allowlist. The CLI uses
# this separate route for native titles and approved searches only.
INFERENCE_ALIASES = {"gemini-3.1-pro": "gemini-3.1-pro-preview"}
UTILITY = "/v1beta/models/gemini-3.1-flash-lite:"
# agy attempts to title sessions on a model the user did not select. Satisfy
# that internal UI request locally. CurioTree schedules its own authorized titles.
NO_TITLE = Local(
    200,
    b'data: {"candidates":[{"content":{"role":"model","parts":[{"text":"CurioTree"}]},"finishReason":"STOP"}]}\n\n',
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
    ctx.authorize()
    msg = Forward("/v1beta/models?pageSize=1000", {"x-goog-api-key": key(secret)})
    service = Service(ORIGIN, lambda _: NO_TITLE)
    async with egress.exchange(ctx, service, "GET", msg) as response:
        require(
            response.status_code == 200,
            "LOGIN_REQUIRED"
            if response.status_code in (400, 401, 403)
            else "MODEL_UNAVAILABLE",
            503,
        )
        entries = decode(await egress.bounded(response, 4 * 1024**2))["models"]
    ctx.authorize()
    return {
        entry["name"].removeprefix("models/")
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get("name"), str)
        and isinstance(entry.get("supportedGenerationMethods"), list)
        and "generateContent" in entry["supportedGenerationMethods"]
        and entry["name"].startswith("models/")
    }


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


def tools(body, read, search):
    """Remove the CLI's built-in task and resource tools before model exposure."""
    permitted = set()
    if read:
        permitted.add("call_mcp_tool")
    if search:
        permitted.add("search_web")
    wanted = []
    for group in body.pop("tools", []):
        allow(set(group) == {"functionDeclarations"})
        for step in group["functionDeclarations"]:
            name = step["name"]
            if name in {"manage_task", "list_resources", "read_resource"}:
                continue
            allow(name in permitted)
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
            tools(body, bool(turn.reader), turn.search)
            history.accept(body["contents"], turn)
            path = selected + "?alt=sse"
        key_id = (path, hashlib.sha256(encode(body["contents"])).digest())
        allow(key_id not in sent and len(sent) < 64)
        sent.add(key_id)
        message = Forward(
            path,
            {"x-goog-api-key": key(secret), "content-type": "application/json"},
            encode(body),
        )
        return history.search(ctx, query, message) if query is not None else message

    return Network(ctx, {BRIDGE: Service(ORIGIN, dispatch)})


def configure(plan):
    plan.env.update(GEMINI_API_KEY="noncredential", GOOGLE_GEMINI_BASE_URL=BRIDGE)
