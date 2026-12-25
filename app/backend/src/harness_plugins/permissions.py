"""ACP permission options. Resource checks stay with the invoking adapter."""

from __future__ import annotations

from acp.schema import RequestPermissionResponse


def option_id(options, kind):
    """Select only a single explicit grant with an unambiguous wire ID."""
    matches = []
    seen = set()
    for option in options:
        if isinstance(option, dict):
            key, purpose = option.get("optionId"), option.get("kind")
        else:
            key, purpose = (
                getattr(option, "option_id", None),
                getattr(option, "kind", None),
            )
        if not isinstance(key, str) or not key or key in seen:
            return None
        seen.add(key)
        if purpose == kind:
            matches.append(key)
    return matches[0] if len(matches) == 1 else None


async def select(options, capability, turn, approve):
    """Called only after validating the current session, tool and operation."""
    key = option_id(options, "allow_once")
    if getattr(turn, "approval_mode", None) is None:
        # Non-chat diagnostics retain their dedicated, one-off authorization.
        if key and (capability != "search" or approve and await approve()):
            return key
        return None
    persistent = key is None
    if persistent:
        key = option_id(options, "allow_always")
    if key and approve and await approve(capability, persistent):
        return key
    return None


def response(key=None):
    outcome = (
        {"outcome": "selected", "optionId": key} if key else {"outcome": "cancelled"}
    )
    return RequestPermissionResponse.model_validate({"outcome": outcome})
