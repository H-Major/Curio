"""Validate the complete model selection before writing a single settings update."""

from db import require


def opencode_visible(prefs, model):
    defaults = prefs["harness_preferences"].get("opencode", {})
    return any(model in ids for ids in defaults.get("visible_models", {}).values())


def summary_for(prefs):
    if prefs.get("preferences_version") == 2:
        return prefs["branch_summary"]
    # Older settings could select a hidden OpenCode model for summaries.
    # Preserve that preference, but don't send new history until it is visible.
    config = prefs["branch_summary"]
    if (
        config
        and config["harness_id"] == "opencode"
        and not opencode_visible(prefs, config["model"])
    ):
        return None
    if (
        config
        and config["harness_id"] in ("antigravity", "dsh")
        and config["model"]
        in prefs["harness_preferences"]
        .get(config["harness_id"], {})
        .get("hidden_models", [])
    ):
        return None
    return config


def summary_effort(service, config, *, saving=False):
    cap = next(
        (
            m
            for m in service.caps["models"]
            if m["id"] == config["model"] and m["available"]
        ),
        None,
    )
    status = 422 if saving else 503
    require(cap, "SUMMARY_UNAVAILABLE", status)
    assert cap is not None
    choices = [option["value"] for option in cap["efforts"]]
    effort = config.get("effort")
    if effort is None:
        # Older saved summaries used the native default, then the first option.
        return "default" if "default" in choices else next(iter(choices), None)
    require(
        effort in choices,
        "UNSUPPORTED_EFFORT" if saving else "SUMMARY_UNAVAILABLE",
        status,
    )
    return effort


def opencode_defaults(service, defaults, previous):
    model, effort = defaults["model"], defaults["effort"]
    require(not defaults.get("hidden_models"), "VALIDATION_ERROR", 422)
    visible = defaults.setdefault("visible_models", previous.get("visible_models", {}))
    for conn, choices in visible.items():
        old = previous.get("visible_models", {}).get(conn, [])
        for choice in set(choices) - set(old):
            connection, _ = service.resolve(choice)
            require(connection.id == conn, "MODEL_UNAVAILABLE", 422)
        visible[conn] = list(dict.fromkeys(choices))
    if not model:
        require(effort is None, "UNSUPPORTED_EFFORT", 422)
        return
    if (model, effort) != (previous.get("model"), previous.get("effort")):
        service.validate(model, effort)
        conn, _ = service.resolve(model)
        if model not in visible.setdefault(conn.id, []):
            visible[conn.id].append(model)
    require(
        any(model in ids for ids in visible.values()), "MODEL_VISIBILITY_CONFLICT", 422
    )


def preference_model(service, model):
    """Validate a saved choice without authorizing a model call on this device."""
    service.selected()
    item = service.models.get(model)
    require(item and item["available"], "MODEL_UNAVAILABLE", 503)
    return item


def update_models(jobs, current, patch):
    primary = jobs.provider
    if "hidden_models" in patch:
        patch["hidden_models"] = list(dict.fromkeys(patch["hidden_models"]))
    if "harness_preferences" in patch:
        prior = current["harness_preferences"]
        for h, value in patch["harness_preferences"].items():
            service = jobs.resolve(h)
            if h == "opencode":
                opencode_defaults(service, value, prior.get(h, {}))
                continue
            if h in ("antigravity", "dsh"):
                previous = prior.get(h, {})
                require(not value.get("visible_models"), "VALIDATION_ERROR", 422)
                hidden = list(
                    dict.fromkeys(
                        value.get("hidden_models", previous.get("hidden_models", []))
                    )
                )
                for item in set(hidden) - set(previous.get("hidden_models", [])):
                    preference_model(service, item)
                value["hidden_models"] = hidden
                if value["model"] is None:
                    require(value["effort"] is None, "UNSUPPORTED_EFFORT", 422)
                elif (value["model"], value["effort"]) != (
                    previous.get("model"),
                    previous.get("effort"),
                ):
                    model = preference_model(service, value["model"])
                    require(
                        value["effort"]
                        in ([e["value"] for e in model["efforts"]] or [None]),
                        "UNSUPPORTED_EFFORT",
                        422,
                    )
                require(value["model"] not in hidden, "MODEL_VISIBILITY_CONFLICT", 422)
                continue
            service.validate(value["model"], value["effort"])
            require(not value.get("visible_models"), "VALIDATION_ERROR", 422)
            require(
                value["model"] not in value.get("hidden_models", []),
                "MODEL_VISIBILITY_CONFLICT",
                422,
            )
            if service is primary:
                patch.update(
                    {
                        k: value[k]
                        for k in ("model", "effort", "hidden_models")
                        if k in value
                    }
                )
        patch["harness_preferences"] = prior | patch["harness_preferences"]

    if config := patch.get("branch_summary"):
        target = jobs.resolve(config["harness_id"])
        if target.harness_id in ("opencode", "antigravity", "dsh"):
            target.resolve(config["model"])
        summary_effort(target, config, saving=True)

    legacy = {"auxiliary_model", "auxiliary_effort"} & patch.keys()
    if "title_config" in patch:
        require(not legacy, "VALIDATION_ERROR", 422)
        title = patch["title_config"]
        if title:
            service = jobs.resolve(title["harness_id"])
            service.validate(title["model"], title["effort"])
            if title["harness_id"] == "opencode":
                conn, item = service.resolve(title["model"])
                require(
                    title.get("connection_id") == conn.id
                    and title.get("source") == item["source"],
                    "OPENCODE_CHANGED",
                    409,
                )
            else:
                require(
                    not title.get("connection_id") and not title.get("source"),
                    "VALIDATION_ERROR",
                    422,
                )
        primary_title = (
            title if title and title["harness_id"] == primary.harness_id else {}
        )
        patch.update(
            auxiliary_model=primary_title.get("model"),
            auxiliary_effort=primary_title.get("effort"),
        )
    elif legacy:
        previous = current.get("title_config")
        require(
            not previous or previous["harness_id"] == primary.harness_id,
            "HARNESS_MISMATCH",
            422,
        )
        merged = current | patch
        model, effort = merged["auxiliary_model"], merged["auxiliary_effort"]
        if model is None:
            require(effort is None, "UNSUPPORTED_EFFORT", 422)
        else:
            primary.validate(model, effort)
        patch["title_config"] = (
            {"harness_id": primary.harness_id, "model": model, "effort": effort}
            if model and previous
            else None
        )

    merged = current | patch
    if merged["branch_summary"] and (
        "branch_summary" in patch
        or ("harness_preferences" in patch and summary_for(current))
    ):
        require(summary_for(merged), "MODEL_VISIBILITY_CONFLICT", 422)
    if {"hidden_models", "model", "auxiliary_model"} & patch.keys():
        default = merged["model"] or primary.caps.get("default_model")
        require(
            default not in merged["hidden_models"]
            and merged["auxiliary_model"] not in merged["hidden_models"],
            "MODEL_VISIBILITY_CONFLICT",
            422,
        )
    if {"model", "effort"} & patch.keys() and (
        merged["model"] is not None or merged["effort"] is not None
    ):
        primary.validate(merged["model"], merged["effort"])
    title = merged.get("title_config")
    if title and ("title_config" in patch or "harness_preferences" in patch):
        h = title["harness_id"]
        prefs = (
            merged
            if h == primary.harness_id
            else merged["harness_preferences"].get(h, {})
        )
        visible = (
            title["model"]
            in prefs.get("visible_models", {}).get(title.get("connection_id"), [])
            if h == "opencode"
            else title["model"] not in prefs.get("hidden_models", [])
        )
        require(visible, "MODEL_VISIBILITY_CONFLICT", 422)
