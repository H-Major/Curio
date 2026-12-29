from uuid import UUID, uuid5

from harness_plugins.catalog import selection_id

from ..contracts import (
    BrowserLogin,
    Component,
    Desktop,
    DevelopmentHelper,
    Features,
    HarnessSpec,
    KeyProfile,
    Program,
    Release,
)
from .releases import (
    ACP,
    CLI,
    SOURCE,
    desktop_locations,
    in_desktop,
    relocated_cli,
    verify_desktop,
)

# Old imports only pinned the CLI. Allow only verified pairs for those records.
CODE_MODE_HOST = DevelopmentHelper(
    "codex-code-mode-host",
    legacy=(
        # macOS arm64, signed CodexCLI.app 0.180.0-alpha.5.1 and its host + manifest.
        (
            "eea7f891deecdadabf7646dcbb7094a76999a5b03393efdf07a90cc9e0687251",
            "2dc90e7fe097153278c723006ca3333e54d2894eda18fed04ae7eb6161214c32",
        ),
        (
            "edfc602904a8b44824d8741ee1c38574ba880734157e17181de72aa56deac316",
            "f7d8d2508f4c757b712ba736579b95d3249b602245136760cd95770cd21d9fec",
        ),
        (
            "046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b",
            "9bfdaf2e6b076332cef23bc463e7546688400a5cb2ea9ccce45d31c0be907012",
        ),
    ),
)

# The reviewed CLI's public OAuth client identifier is shared by all installations.
BROWSER = BrowserLogin(
    "/oauth/authorize",
    (
        ("response_type", "code"),
        ("client_id", "app_EMoamEEZ73f0CkXaXp7hrann"),
        ("redirect_uri", "http://127.0.0.1:1455/auth/callback"),
        ("code_challenge_method", "S256"),
        (
            "scope",
            "openid profile email offline_access api.connectors.read api.connectors.invoke",
        ),
        ("id_token_add_organizations", "true"),
        ("codex_cli_simplified_flow", "true"),
        ("originator", "curio"),
    ),
)


def driver():
    from isolation import codex

    return codex


async def probe(program, version):
    from isolation.codex.probe import probe as check

    await check(program, version)


def development():
    from .development import prepare

    return prepare


def requires_managed_chat(profile):
    from isolation.codex.authorization import requires_managed_native_chat

    return requires_managed_native_chat(profile)


def local_sources():
    from personal_connections.local_sources import codex

    return codex()


def selection(owner, cid, native):
    # Only a migrated independent account owns unqualified Codex IDs.
    if cid == str(uuid5(UUID(owner), "codex-legacy-login")):
        return selection_id(native.id, owner, "codex", cid, native)
    return selection_id(f"codex:{cid}:{native.id}", owner, "codex", cid, native)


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
            Component("cli", acceptance=CLI),
            Component("adapter", ("node", "cli"), acceptance=ACP),
        ),
        probe=probe,
        development_helper=CODE_MODE_HOST,
        desktop=Desktop(desktop_locations, in_desktop, verify_desktop, relocated_cli),
        environment=frozenset(
            {"CODEX_HOME", "CODEX_PATH", "CODEX_CONFIG", "INITIAL_AGENT_MODE"}
        ),
        ca_variable="CODEX_CA_CERTIFICATE",
    ),
    Release("catalog", 1, "npm_pair", acceptance=SOURCE),
    driver,
    selection,
    "device",
    "auth.openai.com",
    "/codex/device",
    "codex",
    "openai",
    key_profile=KeyProfile("codex", "openai", lambda key: {"OPENAI_API_KEY": key}),
    browser_login=BROWSER,
    development=development,
    requires_managed_chat=requires_managed_chat,
    demo_system=True,
    local_sources=local_sources,
    resources=frozenset(
        {"attachments", "search", "combined", "execution", "delegation"}
    ),
)
