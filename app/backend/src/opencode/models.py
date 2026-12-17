"""Project OpenCode metadata onto a fixed set of public fields. Never return settings."""

import math
import re
import time
from urllib.parse import urlsplit

from db import Fault, require

PROVIDERS = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google": "Google Gemini",
    "deepseek": "DeepSeek",
    "alibaba-cn": "通义千问",
    "zhipuai": "智谱",
    "moonshotai-cn": "月之暗面",
    "alibaba": "通义千问（国际）",
    "moonshotai": "Moonshot AI（国际）",
    "zai": "Z.AI（国际）",
}
SAFE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._@:/+\-]{0,255}")
WINDOWS = {"rolling": "five_hour", "weekly": "week", "monthly": "monthly"}


def endpoint(value: str):
    try:
        parts = urlsplit(value)
        valid = (
            parts.hostname
            and not parts.username
            and not parts.password
            and not parts.query
            and not parts.fragment
            and (parts.port is None or 0 < parts.port < 65536)
            and (
                parts.scheme == "https"
                or (
                    parts.scheme == "http"
                    and parts.hostname in ("127.0.0.1", "localhost", "::1")
                )
            )
            and re.fullmatch(r"[A-Za-z0-9.\[\]:_-]+", parts.netloc)
            and re.fullmatch(r"[A-Za-z0-9._~+/-]*", parts.path)
            and ".." not in parts.path
            and value.isascii()
            and all(ord(c) > 32 for c in value)
        )
    except ValueError:
        raise Fault("OPENCODE_ENDPOINT", 422) from None
    require(valid, "OPENCODE_ENDPOINT", 422)
    # Treat casing and an explicit default port as the same destination.
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    if parts.port and parts.port != (443 if parts.scheme == "https" else 80):
        host += f":{parts.port}"
    return f"{parts.scheme}://{host}{parts.path.rstrip('/')}"


def number(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def price(costs):
    """Do not treat a missing price or a promotional model ID as free."""
    if not isinstance(costs, list) or not costs:
        return "unknown"
    for price in costs:
        if not isinstance(price, dict):
            return "unknown"
        values = [price.get("input"), price.get("output")]
        if isinstance(price.get("cache"), dict):
            values.extend(price["cache"].values())
        if not all(number(v) for v in values):
            return "unknown"
        if any(values):
            return "paid"
    return "free"


def fields(go=False):
    return {"context": True, "five_hour": go, "week": go, "monthly": go}


def catalog(profile, raw):
    """Model identity includes a non-reusable connection version and pricing class.

    Existing branch, draft, request and run model fields can then round-trip this
    exact selection. Only native_id is ever passed to the ACP model selector.
    """
    connection = profile["id"]
    official = profile["provider"] == "opencode"
    public = official and profile["method"] == "anonymous"
    allowed = (
        {"opencode", "opencode-go"}
        if official and not public
        else {profile["provider"]}
    )
    result = {}
    for item in raw:
        provider, mid = item.get("providerID"), item.get("id", "")
        caps = item.get("capabilities", {})
        if (
            provider not in allowed
            or not SAFE_ID.fullmatch(mid)
            or item.get("enabled") is not True
            or item.get("type") != "chat"
            or "text" not in caps.get("input", [])
            or "text" not in caps.get("output", [])
        ):
            continue
        if profile.get("model_id") and mid not in profile.get(
            "model_ids", [profile["model_id"]]
        ):
            continue
        rate = price(item.get("cost")) if official else "provider"
        if public and rate != "free":
            continue
        if provider == "opencode-go":
            source = "go"
            label = "Go"
        elif official:
            source = "free" if rate == "free" else "zen"
            label = "免费" if source == "free" else "Zen"
        else:
            source = "custom" if profile.get("base_url") else "provider"
            label = profile["alias"]
        if rate == "unknown":
            label += " · 费用待核实"
        elif rate == "free" and source == "go":
            label += " · 免费"
        native = f"{provider}/{mid}"
        key = f"oc:{connection}:{source}:{rate}:{native}"
        variants = [
            x["id"]
            for x in item.get("variants", [])
            if SAFE_ID.fullmatch(x.get("id", ""))
        ]
        efforts = list(dict.fromkeys([*variants, "default"])) if variants else []
        limit = item.get("limit") or {}
        size = limit.get("input") or limit.get("context")
        if profile.get("base_url") or type(size) != int or size <= 0:
            size = None
        name = " ".join((item.get("name") or mid).split())[:120]
        result[key] = {
            "id": key,
            "label": f"{name}（{label}）",
            "native_id": native,
            "source": source,
            "billing": rate,
            "connection_id": connection,
            "connection_label": profile["alias"],
            "lan_enabled": profile["lan_enabled"],
            "pool_id": f"opencode:{connection}:{source}",
            "context_window": size,
            "supported_usage_fields": fields(source == "go"),
            "supports_effort": bool(efforts),
            "available": True,
            "supports_tools": caps.get("tools") is True,
            "effort_disabled_reason": None if efforts else "模型不支持调整",
            "efforts": [
                {"value": e, "label": "模型默认" if e == "default" else e}
                for e in efforts
            ],
            "files": {
                "vision": False,
                "native_image_extensions": [],
                "readable_extensions": [],
            },
        }
    return result


class GoUsage:
    """Cache only validated remaining percentages, expiring each window separately."""

    def __init__(self):
        self.values = {}
        self.seq = time.time_ns() // 1_000_000
        self.entitlement = "unknown"
        self.budgets = []
        self.checked_at = 0

    def update(self, info):
        if not isinstance(info, dict):
            return
        go = info.get("go")
        if go is None and info.get("workspace"):
            self.entitlement = "absent"
            self.values.clear()
        if isinstance(go, dict):
            self.entitlement = "present"
            for name, field in WINDOWS.items():
                data = go.get(name) or {}
                value = data.get("percent")
                reset = data.get("resetsAt")
                if value is None or not number(value) or value > 100:
                    continue
                if reset is not None and (
                    type(reset) != int or reset <= time.time() * 1000
                ):
                    self.values.pop(field, None)
                    continue
                self.values[field] = (100 - value, reset, time.monotonic() + 180)
        self.budgets = [
            {
                "limit": b["limit"],
                "spent": b["spent"],
                "shared": b.get("shared") is True,
                "per_model": b.get("per") == "model",
                "resets_at": b.get("resetsAt")
                if type(b.get("resetsAt")) is int
                else None,
                "coverage": b.get("coverage")
                if b.get("coverage") in ("models", "all")
                else "models",
            }
            for b in info.get("budgets", [])
            if number(b.get("limit")) and number(b.get("spent"))
        ]
        self.seq += 1
        self.checked_at = time.monotonic()

    def current_budgets(self):
        if time.monotonic() - self.checked_at >= 180:
            return []
        now = time.time() * 1000
        return [
            b for b in self.budgets if b["resets_at"] is None or b["resets_at"] > now
        ]

    def snapshot(self, pool):
        go = pool.endswith(":go")
        result: dict = {
            "pool_id": pool,
            "supported_usage_fields": fields(go),
            "resets_at": {},
            "expires_at": {},
        }
        for field in WINDOWS.values():
            value, reset, expires = self.values.get(field, (None, None, 0))
            if value is not None and (
                time.monotonic() >= expires or (reset and reset <= time.time() * 1000)
            ):
                self.values.pop(field)
                self.seq += 1
                value = None
            if go and value is not None:
                result["expires_at"][field] = round(
                    (time.time() + expires - time.monotonic()) * 1000
                )
                if reset:
                    result["resets_at"][field] = reset
            result[field + "_percent"] = value if go else None
        result["seq"] = self.seq
        return result
