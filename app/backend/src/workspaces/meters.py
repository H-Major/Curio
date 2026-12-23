"""Short-lived, in-memory quota readings for one private workspace."""

import hashlib
import time
from collections import OrderedDict
from datetime import datetime

from codex import WINDOW_FIELDS, quota_meters, readings
from harness_plugins.registry import BUILTINS
from opencode.models import GoUsage, fields

FRESH_SECONDS = 300


def report_key(h, binding):
    # Keep the connection prefix for client-side revocation, but isolate replacements.
    item = binding.item
    version = (
        f"{item.identity_version}:{item.execution_revision}:"
        f"{binding.endpoint_revision}:{binding.program_fingerprint}"
    )
    return f"{_slot(h, binding)}:{hashlib.sha256(version.encode()).hexdigest()[:24]}"


def _slot(h, binding):
    return f"{h}:{binding.id}:{binding.native.source or binding.item.kind}"


def _group(h, binding):
    spec = BUILTINS.get(h)
    if spec and spec.quota_group and binding.item.purpose == "oauth":
        return spec.quota_group(binding.native.id)
    return None


def pool(h, binding):
    key = report_key(h, binding)
    group = _group(h, binding)
    return f"{key}:{group}" if group else key


def supported(h, binding):
    spec = BUILTINS.get(h)
    if not spec or binding.item.purpose != "oauth":
        return fields()
    meter = spec.features.meter
    if meter == "windows" and (not spec.quota_group or _group(h, binding)):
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
        "fresh_until": {},
        "resets_at": {},
        "expires_at": {},
    }


class Windows(GoUsage):
    def __init__(self):
        super().__init__()
        self.declared: set[str] | None = None
        self.fresh: dict[str, float] = {}

    def set_window(self, field, value, reset):
        now = time.monotonic()
        self.fresh[field] = now + FRESH_SECONDS
        # Only a known reset gives us a safe bound for a historical reading.
        ttl = reset / 1000 - time.time() if reset else FRESH_SECONDS
        self.values[field] = (value, reset, now + ttl)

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
            for window, (value, _) in readings([row]).items():
                reset = row.get("resetsAt")
                self.set_window(
                    WINDOW_FIELDS[window],
                    value,
                    round(datetime.fromisoformat(reset).timestamp() * 1000)
                    if reset
                    else None,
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
        if not supported(self.h, binding)["five_hour"]:
            return False
        key = _slot(self.h, binding)
        now = time.monotonic()
        if now < self.attempts.get(key, 0):
            return False
        meter = self.get(binding)
        if meter:
            view = self.snapshot(binding)
            if all(
                view[window + "_percent"] is not None and now < meter.fresh[window]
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

    def record(self, binding, target, data, *, role, complete=False) -> set[str]:
        """Return the public pool IDs changed by this report or turn."""
        if not supported(self.h, binding)["five_hour"]:
            return set()
        spec = BUILTINS.require(self.h)
        if spec.quota_group:
            return self._grouped(binding, target, data, role) if complete else set()
        key = _slot(self.h, binding)
        meter = self.get(binding) or Windows()
        if spec.features.meter == "go":
            meter.update(data)
        elif spec.features.meter != "windows" or not meter.codex(data, complete):
            return set()
        self._store(key, target, meter, role)
        return {pool(self.h, binding)}

    def _store(self, key, target, entry, role):
        self.cache[key] = (target, entry, role)
        now = time.monotonic()
        self._tried(key, now)
        for meter in entry.values() if isinstance(entry, dict) else (entry,):
            for _, _, end in meter.values.values():
                if end > now:
                    self.attempts[key] = min(self.attempts[key], end)

    def _grouped(self, binding, target, data, role):
        # One revision and retry budget cover the report. Each group keeps
        # independent sequences, freshness and reset deadlines.
        key = _slot(self.h, binding)
        groups = self._current(self.cache, key, binding) or {}
        changed = set()
        now = time.time() * 1000
        for name, windows in data.items():
            meter = groups.get(name) or Windows()
            updated = False
            for field, (percent, reset) in windows.items():
                if reset is not None and reset <= now:
                    continue
                meter.set_window(field, percent, reset)
                updated = True
            if updated:
                meter.seq += 1
                groups[name] = meter
                changed.add(f"{report_key(self.h, binding)}:{name}")
        if changed:
            self._store(key, target, groups, role)
        return changed

    def get(self, binding):
        entry = self._current(self.cache, _slot(self.h, binding), binding)
        if isinstance(entry, dict):
            return entry.get(_group(self.h, binding))
        return entry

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
        view = meter.windows_snapshot(key, windows)
        origin = time.time() - time.monotonic()
        view["fresh_until"] = {
            name: min(end, round((origin + meter.fresh[name]) * 1000))
            for name, end in view["expires_at"].items()
        }
        return view
