"""Account settings. No credential, connection catalog or host path is persisted here."""

import json
from copy import deepcopy
from hashlib import sha256

from contracts import PersonalSettingsV2
from db import require

from .registry import BUILTINS

EMPTY = {"default": None, "hidden_models": []}


def combination(old):
    if not old.get("model"):
        return None
    return {"model": old["model"], "effort": old.get("effort")}


def choice(old):
    if not old:
        return None
    return {
        "harness_id": old["harness_id"],
        "model": old["model"],
        "effort": old.get("effort"),
    }


def migrate_settings(
    old: dict,
    directories: dict[str, list[str]] | None = None,
    *,
    legacy_id: str = "codex",
) -> dict:
    """Convert only from the owner's frozen directory, never a newly fetched catalog."""
    if "preferences_version" in old:
        return PersonalSettingsV2.model_validate(old).model_dump()
    items = {}
    previous = old.get("harness_preferences", {}).copy()
    if legacy_id in previous or old.keys() & {"model", "effort", "hidden_models"}:
        previous[legacy_id] = old
    for h, data in previous.items():
        hidden = dict.fromkeys(data.get("hidden_models", []))
        if h == "opencode":
            for cid, visible in data.get("visible_models", {}).items():
                known = (directories or {}).get(cid, ())
                selected = set(visible)
                hidden.update(dict.fromkeys(i for i in known if i not in selected))
        items[h] = {"default": combination(data), "hidden_models": list(hidden)}
    title = old.get("title_config")
    if title and title["harness_id"] == "opencode":
        source, cid = title.get("source"), title.get("connection_id")
        if (source or cid) and not (
            source and cid and title["model"].startswith(f"oc:{cid}:{source}:")
        ):
            raise ValueError("Inconsistent legacy title source")
    if not title and old.get("auxiliary_model"):
        title = {
            "harness_id": legacy_id,
            "model": old["auxiliary_model"],
            "effort": old.get("auxiliary_effort"),
        }
    return PersonalSettingsV2.model_validate(
        {
            "preferences_version": 2,
            "settings_revision": 1,
            "first_use_confirmed": old.get("first_use_confirmed", False),
            "search_enabled": old.get("search_enabled", True),
            "response_verbosity": old.get("response_verbosity", "balanced"),
            "last_root_harness_id": old.get("last_root_harness_id"),
            "harness_preferences": items,
            "title_config": choice(title),
            "branch_summary": choice(old.get("branch_summary")),
        }
    ).model_dump()


def _previous_root_combo(d, harness_id):
    # Older V2 settings only kept the Harness. Use the original admission,
    # never a retry, a later edit to the branch preference or another Harness.
    rows = d.rows("""
        SELECT r.harness_id, r.model, r.effort FROM requests q
        JOIN runs r ON r.id=q.result_id
        JOIN branches b ON b.id=r.branch_id
        WHERE q.operation='questions' AND b.parent_id IS NULL AND r.previous_tip IS NULL
          AND json_extract(q.execution_json, '$.development') IS NULL
        ORDER BY q.rowid DESC LIMIT 1
    """)
    if rows and rows[0]["harness_id"] == harness_id:
        return combination(rows[0])
    return None


def stored_settings(d, patch=None):
    raw = d.value("select value_json from settings where key='global'")
    missing_combo = False
    if raw:
        saved = PersonalSettingsV2.model_validate_json(raw)
        current = saved.model_dump()
        missing_combo = "last_root_combo" not in saved.model_fields_set
        if saved.last_root_harness_id and missing_combo:
            current["last_root_combo"] = _previous_root_combo(
                d, saved.last_root_harness_id
            )
    else:
        current = migrate_settings({})
    if not patch:
        return current
    updated = current | patch
    # A legacy named tree can change only the Harness.
    if updated["last_root_harness_id"] != current["last_root_harness_id"]:
        updated["last_root_combo"] = patch.get("last_root_combo")
    if updated != current:
        updated["settings_revision"] += 1
    elif not missing_combo:
        return current
    current = PersonalSettingsV2.model_validate(updated).model_dump()
    d.execute("insert or replace into settings values('global',?)", json.dumps(current))
    return current


def demo_key(who):
    return "manual-approval:" + sha256(who.session_id.encode()).hexdigest()


def approval_mode(d, who, prefs=None):
    if who.role == "demo":
        manual = d.value("SELECT 1 FROM settings WHERE key=?", demo_key(who))
        return "manual" if manual else "auto"
    return (prefs or stored_settings(d))["approval_mode"]


def set_demo_mode(d, who, mode, now, expires):
    # Only a marker for this login. The auth layer checks actual expiry/revocation.
    d.execute(
        "DELETE FROM settings WHERE key GLOB 'manual-approval:*' AND CAST(value_json AS REAL)<=?",
        now,
    )
    if mode == "manual":
        d.execute(
            "INSERT OR REPLACE INTO settings VALUES (?,?)",
            demo_key(who),
            json.dumps(expires),
        )
    else:
        d.execute("DELETE FROM settings WHERE key=?", demo_key(who))


def public(data, ids):
    items = data["harness_preferences"]
    return dict(data, harness_preferences={h: items.get(h, EMPTY) for h in ids})


def available_models(provider):
    return {m["id"]: m for m in provider.caps["models"] if m.get("available")}


def check_choice(jobs, h, item, *, purpose="answer"):
    require(h in jobs.providers, "VALIDATION_ERROR", 422)
    provider = jobs.resolve(h)
    provider.validate(item["model"], item["effort"])
    spec = BUILTINS.get(h)
    if spec:
        if purpose == "summary":
            require(spec.features.supports_summary, "SUMMARY_UNAVAILABLE", 422)
        if purpose == "title":
            require(spec.features.supports_title, "MODEL_UNAVAILABLE", 422)


def merge(jobs, current, patch):
    """Validate the merged state before a single transactional write."""
    values = deepcopy(current)
    items = values["harness_preferences"]
    for key in (
        "approval_mode",
        "voice_input",
        "search_enabled",
        "response_verbosity",
        "title_config",
        "branch_summary",
        "configuration_model",
    ):
        if key in patch:
            values[key] = patch[key]
    for h, changes in patch.get("harness_preferences", {}).items():
        require(h in jobs.providers, "VALIDATION_ERROR", 422)
        item = items.setdefault(h, deepcopy(EMPTY))
        if "hidden_models" in changes:
            hidden = list(dict.fromkeys(changes["hidden_models"]))
            new = set(hidden) - set(item["hidden_models"])
            if new:
                models = available_models(jobs.resolve(h))
                require(
                    all(models.get(m, {}).get("available") for m in new),
                    "MODEL_UNAVAILABLE",
                    422,
                )
            item["hidden_models"] = hidden
        if "default" in changes:
            default = changes["default"]
            if default is None and h == values["last_root_harness_id"]:
                # Clearing a default must not bring back the legacy root choice.
                values["last_root_combo"] = None
            if default:
                if default != item["default"]:
                    check_choice(jobs, h, default)
                if (
                    "hidden_models" not in changes
                    and default["model"] in item["hidden_models"]
                ):
                    item["hidden_models"].remove(default["model"])
            item["default"] = default
        require(
            not item["default"]
            or item["default"]["model"] not in item["hidden_models"],
            "MODEL_VISIBILITY_CONFLICT",
            422,
        )
    for key, purpose in (
        ("title_config", "title"),
        ("branch_summary", "summary"),
        ("configuration_model", "configuration"),
    ):
        ref = values[key]
        if not ref:
            continue
        h = ref["harness_id"]
        if key in patch and ref != current[key]:
            check_choice(jobs, h, ref, purpose=purpose)
        if purpose == "configuration" and (
            key in patch or h in patch.get("harness_preferences", {})
        ):
            require(
                ref["model"] not in items.get(h, EMPTY)["hidden_models"],
                "MODEL_VISIBILITY_CONFLICT",
                422,
            )
    if "confirm_selection" in patch:
        ref = patch["confirm_selection"]
        require(ref, "VALIDATION_ERROR", 422)
        h = ref["harness_id"]
        check_choice(jobs, h, ref)
        require(
            ref["model"] not in items.get(h, EMPTY)["hidden_models"],
            "MODEL_UNAVAILABLE",
            422,
        )
        # A confirmation paired with the same explicit default is the initial
        # new-chat choice. Older confirmation-only clients keep their semantics.
        choice = {"model": ref["model"], "effort": ref["effort"]}
        if (
            not current["first_use_confirmed"]
            and patch.get("harness_preferences", {}).get(h, {}).get("default") == choice
        ):
            values.update(last_root_harness_id=h, last_root_combo=choice)
        values["first_use_confirmed"] = True
    return values
