from ..contracts import (
    Component,
    Desktop,
    Features,
    HarnessSpec,
    KeyProfile,
    Program,
    Release,
)
from .releases import SOURCE


def installations():
    from codex_programs.paths import windows_npm_dirs
    from dsh_cli.programs import PACKAGE, nvm_node_dirs

    for prefix in windows_npm_dirs():
        yield prefix / PACKAGE / "lib/bin.js"
    for prefix in nvm_node_dirs():
        yield prefix / "lib" / PACKAGE / "lib/bin.js"


def desktop_locations():
    from dsh_cli.programs import desktop_roots

    return desktop_roots()


def in_desktop(path):
    from account_programs.dsh_desktop import WRAPPER, archive

    return archive(path) or path.parts[-4:] == ("runtime", "cli", "bin", WRAPPER)


def verify_desktop(path):
    from account_programs.dsh_desktop import verify

    verify(path)


def driver():
    from isolation import dsh

    return dsh


def development():
    from .development import prepare

    return prepare


def local_sessions(directory):
    from .sessions import sessions

    return sessions(directory)


def local_projects():
    from .projects import projects

    return projects()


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
    ),
    Program(
        "dsh",
        (Component("node", bundled=False), Component("dsh", ("node",))),
        script=True,
        installations=installations,
        desktop=Desktop(desktop_locations, in_desktop, verify_desktop),
        environment=frozenset({"DSH_HOME", "ELECTRON_RUN_AS_NODE"}),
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
    demo_system=True,
    local_sources=local_sources,
    local_projects=local_projects,
    local_sessions=local_sessions,
    resources=frozenset(
        {"attachments", "search", "combined", "execution", "delegation"}
    ),
)
