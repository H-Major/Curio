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
    # A missing optional description is distinct from an explicit denial.
    READ_UNSPECIFIED = auto()
    SEARCH_UNSPECIFIED = auto()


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
            confirmed = supported(item, bundled=True)
            possible = supported(item, bundled=False)
            if Capability.READ in possible and Capability.READ not in confirmed:
                confirmed |= Capability.READ_UNSPECIFIED
            if Capability.SEARCH in possible and Capability.SEARCH not in confirmed:
                confirmed |= Capability.SEARCH_UNSPECIFIED
            result[name] = confirmed
    return result


async def bundled_capabilities(ctx) -> dict[str, Capability]:
    # Read once per refresh, without credentials, network access or a prompt.
    with ctx.bootstrap():
        plan = plan_for(ctx)
        plan.command.extend(("debug", "models", "--bundled"))
        plan.outputs = ()
        try:
            # Use the same bounded startup budget as other CLI probes.
            raw = await Process(ctx.authorize).output(
                plan, limit=4 * 1024**2, timeout=12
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
