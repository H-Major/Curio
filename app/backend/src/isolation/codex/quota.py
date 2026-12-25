"""Reduce the provider response and ACP meters to the selected account's known windows."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime

from codex import WINDOW_FIELDS
from personal_credentials.safe import decode, encode

from ..egress import allow

PERIOD = {18_000: "PT5H", 604_800: "P7D"}


def usage(status, raw, account):
    """Only permit the subscription windows. Strip identity, balances and other pools."""
    allow(status == 200)
    payload = decode(raw)
    allow(isinstance(payload, dict) and payload.get("account_id", account) == account)
    rate = payload.get("rate_limit", {})
    allow(isinstance(rate, dict))
    ok, limited = rate.get("allowed"), rate.get("limit_reached")
    allow(type(ok) is bool and limited is (not ok))
    plan = payload.get("plan_type")
    allow(isinstance(plan, str) and re.fullmatch("[a-zA-Z0-9_-]{1,48}", plan))
    selected = {"allowed": ok, "limit_reached": limited}
    windows = {}
    for field in ("primary_window", "secondary_window"):
        item = rate.get(field)
        if item is None:
            continue
        allow(isinstance(item, dict))
        period = item.get("limit_window_seconds")
        allow(type(period) is int)
        if period not in PERIOD:
            continue
        name = PERIOD[period]
        percent, epoch = item.get("used_percent"), item.get("reset_at")
        left = item.get("reset_after_seconds")
        allow(
            name not in windows
            and type(epoch) is int
            and time.time() < epoch <= time.time() + period + 60
            and type(left) is int
            and 0 <= left <= period
            and isinstance(percent, (int, float))
            and not isinstance(percent, bool)
            and 0 <= percent <= 100
        )
        selected[field] = {
            "used_percent": percent,
            "limit_window_seconds": period,
            "reset_after_seconds": left,
            "reset_at": epoch,
        }
        windows[name] = (percent, epoch)
    allow(windows)
    return (
        "available" if ok else "exhausted",
        windows,
        encode({"plan_type": plan, "rate_limit": selected}),
    )


def snapshot(status, raw, account):
    """Validate a direct usage response and project it into public meters."""
    state, windows, _ = usage(status, raw, account)
    meters = [
        {
            "window": name,
            "usedPercent": percent,
            "resetsAt": datetime.fromtimestamp(epoch, UTC).isoformat(),
        }
        for name, (percent, epoch) in windows.items()
    ]
    return {"pools": [{"poolId": "codex", "state": state, "meters": meters}]}


def project(data, state, *, expected=None):
    """Full reports must agree with this invocation's fresh account-bound read.

    Incremental notifications can arrive after a prompt has changed a percentage.
    No native identifiers, messages or unknown metadata cross this boundary.
    """
    pools = data.get("pools") if isinstance(data, dict) else None
    if not isinstance(pools, list):
        return None
    primary = [p for p in pools if isinstance(p, dict) and p.get("poolId") == "codex"]
    if len(primary) != 1:
        return None
    pool = primary[0]
    raw_state = pool.get("state", state)
    value = "available" if raw_state is None and expected is None else raw_state
    meters = pool.get("meters")
    if value not in ("available", "exhausted") or not isinstance(meters, list):
        return None
    if expected is not None and (value != state or not expected):
        return None
    result = []
    seen = set()
    for meter in meters:
        if not isinstance(meter, dict) or not isinstance(meter.get("window"), str):
            return None
        name = meter["window"]
        if name not in WINDOW_FIELDS:
            continue
        if name in seen:
            return None
        seen.add(name)
        item = {"window": name}
        percent = meter.get("usedPercent")
        reset = meter.get("resetsAt")
        epoch = None
        if reset is not None:
            try:
                if not isinstance(reset, str):
                    return None
                end = datetime.fromisoformat(reset)
                if end.tzinfo is None:
                    return None
                end = end.astimezone(UTC)
                epoch = end.timestamp()
            except (OverflowError, ValueError):
                return None
            if epoch <= time.time():
                return None
            item["resetsAt"] = end.isoformat()
        valid = (
            isinstance(percent, (int, float))
            and not isinstance(percent, bool)
            and 0 <= percent <= 100
        )
        if expected is not None and (
            not valid or expected.get(name) != (percent, epoch)
        ):
            return None
        if valid:
            item["usedPercent"] = percent
        result.append(item)
    if not result or (expected is not None and seen != expected.keys()):
        return None
    if raw_state is None and expected is None:
        value = (
            "exhausted"
            if any(item.get("usedPercent") == 100 for item in result)
            else "available"
        )
    return {"pools": [{"poolId": "codex", "state": value, "meters": result}]}
