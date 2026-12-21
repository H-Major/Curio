from uuid import UUID, uuid5

from ..contracts import Component, Features, HarnessSpec, KeyProfile, Program, Release


def driver():
    from isolation import codex

    return codex


def selection(owner, cid, native):
    # Only a migrated independent account owns unqualified Codex IDs.
    if cid == str(uuid5(UUID(owner), "codex-legacy-login")):
        return native.id
    return f"codex:{cid}:{native.id}"


SPEC = HarnessSpec(
    "codex",
    "Codex",
    Features(
        "single",
        "flat",
        ("login", "api_key"),
        subscription=True,
        meter="windows",
        catalog_requires_fingerprint=True,
    ),
    Program(
        "cli",
        (
            Component("node", bundled=False),
            Component("cli"),
            Component("adapter", ("node", "cli")),
        ),
    ),
    Release("catalog", 1, "npm_pair"),
    driver,
    selection,
    "device",
    "auth.openai.com",
    "/codex/device",
    "codex",
    "openai",
    key_profile=KeyProfile("codex", "openai", lambda key: {"OPENAI_API_KEY": key}),
)
