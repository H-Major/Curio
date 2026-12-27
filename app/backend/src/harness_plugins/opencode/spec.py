from harness_plugins.catalog import selection_id

from ..contracts import Component, Desktop, Features, HarnessSpec, Program, Release
from .releases import SOURCE


def desktop_locations():
    from opencode.desktop import roots

    return roots()


def in_desktop(path):
    from opencode.desktop import is_sidecar

    return is_sidecar(path)


def verify_desktop(path):
    import asyncio

    from opencode import desktop

    asyncio.run(desktop.verify(path))


def driver():
    from isolation import opencode

    return opencode


def development():
    from .development import prepare

    return prepare


def local_sources():
    from personal_connections.local_sources import opencode

    return opencode()


def selection(owner, cid, native):
    return selection_id(
        f"oc:{cid}:{native.source}:{native.billing}:{native.id}",
        owner,
        "opencode",
        cid,
        native,
    )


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
    Program(
        "opencode",
        (Component("opencode"),),
        desktop=Desktop(desktop_locations, in_desktop, verify_desktop),
        environment=frozenset(
            {
                "OPENCODE_CONFIG",
                "OPENCODE_PASSWORD",
                "OPENCODE_DISABLE_AUTOUPDATE",
                "OPENCODE_DISABLE_PROJECT_CONFIG",
                "OPENCODE_CONFIG_PROJECT_DISABLE",
                "OPENCODE_DISABLE_CLAUDE_CODE",
                "OPENCODE_DISABLE_FILEWATCHER",
                "OPENCODE_DISABLE_LSP",
            }
        ),
    ),
    Release("catalog", 1, "github_cli", acceptance=SOURCE),
    driver,
    selection,
    "provider",
    "opencode.ai",
    "/authorize",
    "console",
    "opencode",
    development=development,
    demo_system=True,
    local_sources=local_sources,
    local_intranet=True,
    resources=frozenset(
        {
            "attachments",
            "search",
            "combined",
            "custom_search",
            "execution",
            "delegation",
        }
    ),
)
