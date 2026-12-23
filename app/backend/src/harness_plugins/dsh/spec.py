from ..contracts import Component, Features, HarnessSpec, KeyProfile, Program, Release
from .releases import SOURCE


def driver():
    from isolation import dsh

    return dsh


def development():
    from .development import prepare

    return prepare


def local_sources():
    from personal_connections.local_sources import dsh

    return dsh()


def selection(owner, cid, native):
    from dsh_cli.profiles import digest

    return "dsh-" + digest([cid, native.id])[:40]


SPEC = HarnessSpec(
    "dsh",
    "DeepSeek Harness",
    Features(
        "multiple",
        "connection",
        ("login", "api_key", "custom"),
        custom_endpoint=True,
        verify_tools=True,
        balance=True,
        compact_id=True,
        local_login=True,
        replace_text=True,
        read_search_error="DSH_READ_SEARCH_UNVERIFIED",
    ),
    Program(
        "dsh",
        (Component("node", bundled=False), Component("dsh", ("node",))),
        script=True,
        environment=frozenset({"DSH_HOME"}),
    ),
    Release("dsh", 3, "wheel", published=True, acceptance=SOURCE),
    driver,
    selection,
    "oauth_key",
    "platform.deepseek.com",
    "/dsh/authorize",
    "account",
    "deepseek-account",
    key_profile=KeyProfile("api_key", "deepseek-official"),
    development=development,
    local_sources=local_sources,
    resources=frozenset({"attachments", "search", "combined", "sandbox", "delegation"}),
)
