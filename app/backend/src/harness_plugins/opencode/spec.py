from ..contracts import Component, Features, HarnessSpec, Program, Release


def driver():
    from isolation import opencode

    return opencode


def local_sources():
    from personal_connections.local_sources import opencode

    return opencode()


def selection(owner, cid, native):
    return f"oc:{cid}:{native.source}:{native.billing}:{native.id}"


SPEC = HarnessSpec(
    "opencode",
    "OpenCode",
    Features(
        "multiple",
        "provider",
        ("free", "console", "provider_key", "custom"),
        custom_endpoint=True,
        edit_efforts=True,
        subscription=True,
        meter="go",
        catalog_requires_fingerprint=True,
    ),
    Program("opencode", (Component("opencode"),)),
    Release("catalog", 1, "github_cli"),
    driver,
    selection,
    "provider",
    "opencode.ai",
    "/authorize",
    "console",
    "opencode",
    local_sources=local_sources,
    local_intranet=True,
)
