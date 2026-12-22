"""Validate the complete model selection before writing a single settings update."""

from db import require


def summary_effort(service, config):
    cap = next(
        (
            m
            for m in service.caps["models"]
            if m["id"] == config["model"] and m["available"]
        ),
        None,
    )
    status = 503
    require(cap, "SUMMARY_UNAVAILABLE", status)
    assert cap is not None
    choices = [option["value"] for option in cap["efforts"]]
    effort = config.get("effort")
    if effort is None:
        # The adapter owns any implicit default. Array order is not a preference.
        native = cap.get("default_effort")
        return native if native in choices else None
    require(
        effort in choices,
        "SUMMARY_UNAVAILABLE",
        status,
    )
    return effort
