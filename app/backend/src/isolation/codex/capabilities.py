"""Intersect the approved CLI's tool formats with each user's model directory."""

from enum import Flag, auto

from db import Fault
from personal_credentials.safe import VaultError, decode

from ..process import FAILURE, Process
from .authorization import plan_for


class Capability(Flag):
    NONE = 0
    READ = auto()
    IMAGE = auto()
    SEARCH = auto()


def supported(item: dict, *, bundled: bool) -> Capability:
    """The account may omit fields. Only the local CLI can grant capabilities."""
    if item.get("tool_mode") not in (None, "code_mode_only"):
        return Capability.NONE
    result = Capability.NONE
    inputs = item.get("input_modalities", [] if bundled else ["text", "image"])
    if not isinstance(inputs, list) or not all(isinstance(v, str) for v in inputs):
        return Capability.NONE
    if "image" in inputs:
        result |= Capability.IMAGE
    # Both reviewed wire formats use client-side tool discovery for MCP.
    if item.get("supports_search_tool", not bundled) is True and "text" in inputs:
        result |= Capability.READ
    if item.get("supports_search_tool", True) is True and (
        (not bundled and "web_search_tool_type" not in item)
        or item.get("web_search_tool_type") in ("text", "text_and_image")
    ):
        result |= Capability.SEARCH
    return result


def model_capabilities(raw: bytes) -> dict[str, Capability]:
    data = decode(raw)
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return {}
    result = {}
    for item in data["models"]:
        if not isinstance(item, dict) or not isinstance(item.get("slug"), str):
            continue
        name = item["slug"]
        if name in result or item.get("visibility") != "list":
            result[name] = Capability.NONE
        else:
            result[name] = supported(item, bundled=True)
    return result


async def bundled_capabilities(ctx) -> dict[str, Capability]:
    # Read once per refresh, without credentials, network access or a prompt.
    with ctx.bootstrap():
        plan = plan_for(ctx)
        plan.command.extend(("debug", "models", "--bundled"))
        plan.outputs = ()
        try:
            raw = await Process(ctx.authorize).output(
                plan, limit=4 * 1024**2, timeout=8
            )
            result = model_capabilities(raw)
        except Fault as exc:
            if exc.code != FAILURE:
                raise
            result = {}
        except (VaultError, ValueError, RecursionError, TimeoutError, OSError):
            result = {}
        ctx.authorize()
        return result
