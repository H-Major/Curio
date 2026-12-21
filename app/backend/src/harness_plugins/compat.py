"""Release R projections for old tabs. Isolate legacy identity and positive lists."""

from db import require

from .preferences import EMPTY, choice

REFRESH = "CLIENT_REFRESH_REQUIRED"


def legacy_id(jobs):
    return "fake" if jobs.cfg.provider == "fake" else "codex"


def _visible(jobs, h, item):
    service = jobs.providers.get(h)
    visible = {}
    if service:
        for m in service.caps["models"]:
            if m.get("available") and m.get("connection_id"):
                group = visible.setdefault(m["connection_id"], [])
                if m["id"] not in item["hidden_models"]:
                    group.append(m["id"])
    return visible


def old_settings(jobs, data):
    primary = legacy_id(jobs)
    records = data["harness_preferences"]
    prefs = {}
    for h in dict.fromkeys([*records, "opencode"]):
        item = records.get(h, EMPTY)
        if h == primary or h not in jobs.providers:
            continue
        m: dict = dict(
            item["default"] or {"model": None, "effort": None},
            hidden_models=item["hidden_models"],
        )
        if h == "opencode":
            m.update(hidden_models=[], visible_models=_visible(jobs, h, item))
        prefs[h] = m
    top = records.get(primary, EMPTY)
    default = top["default"] or {}
    title = data.get("title_config")
    aux = title if title and title["harness_id"] == primary else {}
    if title and title["harness_id"] == "opencode":
        parts = title["model"].split(":", 4)
        if len(parts) == 5 and parts[0] == "oc":
            title = dict(title, connection_id=parts[1], source=parts[2])
    return dict(
        model=default.get("model"),
        effort=default.get("effort"),
        hidden_models=top["hidden_models"],
        title_config=title,
        auxiliary_model=aux.get("model"),
        auxiliary_effort=aux.get("effort"),
        harness_preferences=prefs,
        **{
            k: data[k]
            for k in (
                "first_use_confirmed",
                "branch_summary",
                "search_enabled",
                "response_verbosity",
                "last_root_harness_id",
            )
        },
    )


def convert(jobs, current, data):
    primary = legacy_id(jobs)
    old = old_settings(jobs, current)
    edits = {}
    records = current["harness_preferences"]
    patch = {
        k: data[k]
        for k in ("search_enabled", "response_verbosity", "first_use_confirmed")
        if k in data
    }
    if "branch_summary" in data:
        patch["branch_summary"] = choice(data["branch_summary"])
    for h, values in data.get("harness_preferences", {}).items():
        require(h in jobs.providers, "VALIDATION_ERROR", 422)
        change = {}
        if "model" in values:
            require(
                values["model"] or not values.get("effort"), "UNSUPPORTED_EFFORT", 422
            )
            change["default"] = (
                {"model": values["model"], "effort": values.get("effort")}
                if values["model"]
                else None
            )
        if h == "opencode":
            require(not values.get("hidden_models"), "VALIDATION_ERROR", 422)
            projected = _visible(jobs, h, records.get(h, EMPTY))
            for key, items in values.get("visible_models", {}).items():
                require(key in projected and set(projected[key]) == set(items), REFRESH)
        else:
            require(not values.get("visible_models"), "VALIDATION_ERROR", 422)
            if "hidden_models" in values:
                change["hidden_models"] = values["hidden_models"]
        edits[h] = change
    if {"hidden_models", "model", "effort"} & data.keys():
        require(primary not in edits, REFRESH)
        change = edits[primary] = {}
        if "hidden_models" in data:
            change["hidden_models"] = data["hidden_models"]
        if {"model", "effort"} & data.keys():
            combo = old | data
            require(
                combo["model"] or combo["effort"] is None, "UNSUPPORTED_EFFORT", 422
            )
            change["default"] = (
                {"model": combo["model"], "effort": combo["effort"]}
                if combo["model"]
                else None
            )
    patch["harness_preferences"] = edits
    if {"auxiliary_model", "auxiliary_effort"} & data.keys():
        require("title_config" not in data, "VALIDATION_ERROR", 422)
        require(
            not old["title_config"] or old["title_config"]["harness_id"] == primary,
            REFRESH,
        )
        combo = old | data
        patch["title_config"] = (
            {
                "harness_id": primary,
                "model": combo["auxiliary_model"],
                "effort": combo["auxiliary_effort"],
            }
            if combo["auxiliary_model"]
            else None
        )
    elif "title_config" in data:
        t = data["title_config"]
        if t and t["harness_id"] == "opencode":
            binding, model = jobs.resolve("opencode").resolve(t["model"])
            require(
                t.get("source") == model["source"]
                and t.get("connection_id") == binding.id,
                REFRESH,
            )
        elif t:
            require(
                not t.get("source") and not t.get("connection_id"),
                "VALIDATION_ERROR",
                422,
            )
        patch["title_config"] = choice(t)
    summary = current["branch_summary"]
    if summary and patch.get("branch_summary", summary) is None:
        require(
            summary["model"]
            not in edits.get(summary["harness_id"], {}).get("hidden_models", []),
            REFRESH,
        )
    return patch
