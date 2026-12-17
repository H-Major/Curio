"""Per-model reasoning controls. Only allowlisted data crosses from the user's config."""

import re
from typing import Any, TypeGuard

DEFAULT_LEVELS = ("default", "low", "medium", "high", "xhigh", "max")
MAX_LEVELS = 32
LEVEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


def valid_level(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and bool(re.fullmatch(LEVEL_PATTERN, value))


def _options(data: Any) -> dict:
    """Copy only reasoning controls, never arbitrary settings, headers or request bodies."""
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    for key in (
        "reasoningEffort",
        "reasoning_effort",
        "effort",
        "thinkingLevel",
        "reasoningSummary",
    ):
        if valid_level(data.get(key)):
            out[key] = data[key]
    for key in ("enableThinking", "enable_thinking", "thinking"):
        if type(data.get(key)) is bool:
            out[key] = data[key]
    for key in ("thinkingBudget", "thinking_budget", "reasoning_budget"):
        if type(data.get(key)) is int and 0 <= data[key] <= 2**31 - 1:
            out[key] = data[key]
    thinking = data.get("thinking")
    if isinstance(thinking, dict) and thinking.get("type") in (
        "enabled",
        "disabled",
        "adaptive",
    ):
        out["thinking"] = {"type": thinking["type"]}
        if valid_level(thinking.get("effort")):
            out["thinking"]["effort"] = thinking["effort"]
        for key in ("budgetTokens", "budget_tokens"):
            if type(thinking.get(key)) is int and 0 < thinking[key] <= 2**31 - 1:
                out["thinking"][key] = thinking[key]
    reasoning = data.get("reasoning")
    if isinstance(reasoning, dict):
        if valid_level(reasoning.get("effort")):
            out["reasoning"] = {"effort": reasoning["effort"]}
        if type(reasoning.get("enabled")) is bool:
            out.setdefault("reasoning", {})["enabled"] = reasoning["enabled"]
    return out


def _overlay(data: dict, compatible: bool) -> dict:
    # OpenCode v1 put provider options directly on the variant or in options.
    settings = (
        _options(data) | _options(data.get("options")) | _options(data.get("settings"))
    )
    body = _options(data.get("body"))
    if compatible:
        # Custom connections use Chat Completions. Use a single spelling so a
        # variant can override the model default, including on older gateways.
        for key in ("reasoningEffort", "reasoning_effort", "effort"):
            if key in settings:
                body.setdefault("reasoning_effort", settings.pop(key))
        if "enableThinking" in settings:
            body.setdefault("enable_thinking", settings.pop("enableThinking"))
        for key in (
            "thinking",
            "enable_thinking",
            "thinking_budget",
            "reasoning_budget",
        ):
            if key in settings:
                body.setdefault(key, settings.pop(key))
    return {k: v for k, v in (("settings", settings), ("body", body)) if v}


def _level(name: str, compatible: bool) -> dict:
    if compatible:
        return {"body": {"reasoning_effort": name}}
    return {"settings": {"reasoningEffort": name}}


def imported_options(spec: dict, *, compatible: bool) -> dict:
    """Normalize v1 maps, v2 lists and explicit reasoning capability levels."""
    result = _overlay(spec, compatible)
    variants: dict[str, dict] = {}
    caps = spec.get("capabilities")
    reasoning = caps.get("reasoning") if isinstance(caps, dict) else None
    if isinstance(reasoning, dict) and reasoning.get("supported") is not False:
        levels = reasoning.get("effort")
        if isinstance(levels, list):
            for name in levels:
                if valid_level(name) and name != "default":
                    variants[name] = _level(name, compatible)
    choices = spec.get("variants")
    if isinstance(choices, dict):
        entries = choices.items()
    elif isinstance(choices, list):
        entries = [
            (v.get("id"), v) if isinstance(v, dict) else (v, {}) for v in choices
        ]
    else:
        entries = []
    for name, variant in entries:
        if not valid_level(name) or not isinstance(variant, dict):
            continue
        if variant.get("disabled") is True:
            variants.pop(name, None)
            continue
        overlay = _overlay(variant, compatible)
        if name == "default":
            # ACP reserves this ID for the base model, ignoring variant overlays.
            for key, values in overlay.items():
                result.setdefault(key, {}).update(values)
        else:
            variants[name] = overlay or _level(name, compatible)
    if variants:
        result["variants"] = dict(list(variants.items())[: MAX_LEVELS - 1])
    return result


def options(names) -> list[dict[str, str]]:
    return [
        {"value": name, "label": "模型默认" if name == "default" else name}
        for name in names
    ]


def catalog_efforts(profile: dict, native: str, item: dict) -> dict:
    imported = profile.get("imported_efforts", {}).get(native, {}).get("variants")
    native_ids = [
        v["id"]
        for v in item.get("variants") or []
        if isinstance(v, dict) and valid_level(v.get("id")) and v["id"] != "default"
    ]
    if imported:
        names, source = ["default", *imported], "imported"
    elif native_ids:
        names, source = list(dict.fromkeys(["default", *native_ids])), "native"
    else:
        names, source = DEFAULT_LEVELS, "fallback"
    return {"efforts": options(names), "effort_source": source}


def selected_levels(profile: dict, model: dict) -> list[str]:
    override = profile.get("effort_overrides", {}).get(model["native_id"])
    return override or [e["value"] for e in model["efforts"]]


def model_overlay(profile: dict, native: str, model: dict | None = None) -> dict:
    """Build the managed provider config for the actual ACP process."""
    compatible = bool(profile.get("base_url"))
    config = profile.get("imported_efforts", {}).get(native, {}).copy()
    mappings = config.pop("variants", {})
    if model is None:
        # Discovery must see actual provider presets, never our generated ones.
        names = list(mappings)
    else:
        names = selected_levels(profile, model)
        if model["effort_source"] == "native":
            # Native presets already carry provider-specific reasoning settings.
            existing = {e["value"] for e in model["efforts"]}
            names = [name for name in names if name not in existing]
    variants = [
        {"id": name, **(mappings.get(name) or _level(name, compatible))}
        for name in names
        if name != "default"
    ]
    if variants or compatible:
        config["variants"] = variants
    if variants and not compatible and model and model["effort_source"] == "fallback":
        # Have OpenCode resolve vendor-specific parameters such as Gemini's
        # thinkingLevel while retaining all selectable IDs for generic providers.
        config["capabilities"] = {"reasoning": {"supported": True, "effort": names}}
    return config
