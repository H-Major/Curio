from uuid import UUID, uuid5

from harness_plugins.catalog import selection_id

from ..contracts import (
    BrowserLogin,
    Component,
    Features,
    HarnessSpec,
    KeyProfile,
    Program,
    Release,
)
from .releases import ACP, CLI, SOURCE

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
        environment=frozenset({"CODEX_HOME", "CODEX_PATH", "CODEX_CONFIG"}),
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
    local_sources=local_sources,
    resources=frozenset({"attachments", "search", "combined", "sandbox", "delegation"}),
)
