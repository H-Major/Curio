"""Short-lived, in-memory quota readings for one private workspace."""

import time
from collections import OrderedDict
from datetime import datetime

from codex import WINDOW_FIELDS, quota_meters, readings
from harness_plugins.registry import BUILTINS
from opencode.models import GoUsage, fields


def pool(h, binding):
    return f"{h}:{binding.id}:{binding.native.source or binding.item.kind}"


def supported(h, binding):
    spec = BUILTINS.get(h)
    meter = spec.features.meter if spec else "none"
    if meter == "windows" and binding.item.purpose == "oauth":
        return {"context": True, "five_hour": True, "week": True, "monthly": False}
    return fields(meter == "go" and binding.native.source == "go")


def empty(name, available=None):
    return {
        "pool_id": name,
        "supported_usage_fields": available or fields(),
        "seq": time.time_ns() // 1_000_000,
        "five_hour_percent": None,
        "week_percent": None,
        "monthly_percent": None,
        "resets_at": {},
        "expires_at": {},
    }


class Windows(GoUsage):
    def __init__(self):
        super().__init__()
        self.declared: set[str] | None = None

    def codex(self, data, complete):
        rows = quota_meters(data)
        declared = {
            item["window"]
            for item in rows
            if isinstance(item, dict) and item.get("window") in tuple(WINDOW_FIELDS)
        }
        if not declared:
            return False
        changed = False
        if complete and all(
            isinstance(item, dict) and isinstance(item.get("window"), str)
            for item in rows
        ):
            changed = self.declared != declared
            self.declared = declared
            for name, field in WINDOW_FIELDS.items():
                if name not in declared:
                    self.values.pop(field, None)
        elif self.declared is not None and not declared <= self.declared:
            self.declared.update(declared)
            changed = True
        for row in rows:
            for window, (value, ttl) in readings([row]).items():
                # readings already validated the reset and bounded its TTL.
                reset = row.get("resetsAt")
                self.values[WINDOW_FIELDS[window]] = (
                    value,
                    round(datetime.fromisoformat(reset).timestamp() * 1000)
                    if reset
                    else None,
                    time.monotonic() + ttl,
                )
                changed = True
        if changed:
            self.seq += 1
        return changed


class Meters:
    def __init__(self, h):
        self.h = h
        self.cache = {}
        self.attempts = OrderedDict()
        self.limits = OrderedDict()

    def clear(self, event=None):
        if event is None:
            self.cache.clear()
            self.attempts.clear()
            self.limits.clear()
            return
        for entries in (self.cache, self.limits):
            for key, (target, _, role) in tuple(entries.items()):
                if (not event.ordinary or role == "user") and target.matches(event):
                    entries.pop(key, None)
                    if entries is self.cache:
                        self.attempts.pop(key, None)

    def observe_window(self, target, size, role):
        # Context limits belong to an exact model, unlike pooled subscriptions.
        self.limits[target.model] = (target, size, role)
        self.limits.move_to_end(target.model)
        if len(self.limits) > 512:
            self.limits.popitem(last=False)

    def window(self, key, binding):
        configured = binding.native.context_window
        measured = self._current(self.limits, key, binding)
        if not configured or not measured:
            return configured or measured
        return min(configured, measured)

    def due(self, binding):
        if (
            binding.item.purpose != "oauth"
            or not supported(self.h, binding)["five_hour"]
        ):
            return False
        key = pool(self.h, binding)
        now = time.monotonic()
        if now < self.attempts.get(key, 0):
            return False
        meter = self.get(binding)
        if meter and now < meter.checked_at + 30:
            view = self.snapshot(binding)
            if all(
                view[window + "_percent"] is not None
                for window in ("five_hour", "week", "monthly")
                if view["supported_usage_fields"][window]
            ):
                return False
        self._tried(key, now)
        return True

    def _tried(self, key, now):
        self.attempts[key] = now + 10
        self.attempts.move_to_end(key)
        if len(self.attempts) > 512:
            self.attempts.popitem(last=False)

    def record(self, binding, target, data, *, role, complete=False):
        if not supported(self.h, binding)["five_hour"]:
            return False
        key = pool(self.h, binding)
        meter = self.get(binding) or Windows()
        if BUILTINS.require(self.h).features.meter == "go":
            meter.update(data)
        elif BUILTINS.require(self.h).features.meter != "windows" or not meter.codex(
            data, complete
        ):
            return False
        meter.checked_at = time.monotonic()
        self._tried(key, meter.checked_at)
        self.cache[key] = (target, meter, role)
        return True

    def get(self, binding):
        return self._current(self.cache, pool(self.h, binding), binding)

    @staticmethod
    def _current(entries, name, binding):
        entry = entries.get(name)
        if not entry:
            return None
        target, meter, _ = entry
        if (
            target.connection_id != binding.id
            or target.identity_version != binding.item.identity_version
            or target.connection_revision != binding.item.execution_revision
            or target.program_fingerprint != binding.program_fingerprint
            or target.endpoint_revision != binding.endpoint_revision
        ):
            entries.pop(name, None)
            return None
        return meter

    def fields(self, binding):
        windows = supported(self.h, binding)
        meter = self.get(binding)
        if meter and meter.declared is not None:
            for code, name in WINDOW_FIELDS.items():
                windows[name] = code in meter.declared
        return windows

    def snapshot(self, binding):
        key = pool(self.h, binding)
        meter = self.get(binding)
        windows = self.fields(binding)
        if not meter:
            return empty(key, windows)
        return meter.windows_snapshot(key, windows)
