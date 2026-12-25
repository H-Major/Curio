"""Translate agy usage groups into remaining percentages, never credit balances."""

from datetime import datetime

GROUPS = {"gemini models": "gemini", "claude and gpt models": "other"}
WINDOWS = {"weekly limit remaining": "week", "five hour limit remaining": "five_hour"}


def quota_group(native: str) -> str | None:
    family = native.casefold().partition("-")[0]
    if family in {"gemini", "orchestrator"}:
        return "gemini"
    if family in {"claude", "gpt"}:
        return "other"
    return None


def _name(row):
    name = row.get("name") if isinstance(row, dict) else None
    return " ".join(name.casefold().split()) if isinstance(name, str) else ""


def _reading(bucket):
    fraction = bucket.get("remaining_fraction")
    if type(fraction) not in (int, float) or not 0 <= fraction <= 1:
        return None
    stamp = bucket.get("reset_time")
    reset = None
    if stamp is not None:
        try:
            instant = datetime.fromisoformat(stamp)
            if instant.tzinfo is None:
                return None
            reset = round(instant.timestamp() * 1000)
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    # Keep the unrounded percentage for comparing windows in the composer.
    return fraction * 100, reset


def quota_windows(groups) -> dict[str, dict[str, tuple[float, int | None]]]:
    """Ignore unknown groups and ambiguous buckets without losing siblings."""
    result = {}
    seen = set()
    if not isinstance(groups, list):
        return result
    for group in groups:
        name = GROUPS.get(_name(group))
        if not name or not isinstance(group.get("buckets"), list):
            continue
        for bucket in group["buckets"]:
            window = WINDOWS.get(_name(bucket))
            if not window:
                continue
            if (name, window) in seen:
                result.get(name, {}).pop(window, None)
                continue
            seen.add((name, window))
            if reading := _reading(bucket):
                result.setdefault(name, {})[window] = reading
    return {name: windows for name, windows in result.items() if windows}
