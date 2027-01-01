import hashlib

from ..contracts import Component, Features, HarnessSpec, KeyProfile, Program, Release
from .quota import quota_group
from .releases import SOURCE


def installations():
    from antigravity_cli.programs import installed

    return installed()


def desktop_only():
    from antigravity_cli.desktop import detected, executable
    from antigravity_cli.programs import entries

    return not any(map(executable, entries())) and detected()


def driver():
    from isolation import antigravity

    return antigravity


async def probe(program):
    from isolation.antigravity import probe as check

    await check(program)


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
    from personal_connections.local_sources import antigravity

    return antigravity()


def selection(owner, cid, native):
    return f"agy:{cid}:" + hashlib.sha256(native.id.encode()).hexdigest()[:32]


SPEC = HarnessSpec(
    "antigravity",
    "Antigravity",
    Features(
        "multiple",
        "connection",
        ("login", "api_key"),
        verify_tools=True,
        subscription=True,
        meter="windows",
        compact_id=True,
    ),
    Program(
        "antigravity",
        (Component("antigravity"),),
        binary_name="agy",
        installations=installations,
        desktop_only=desktop_only,
        probe=probe,
        environment=frozenset(
            {"GEMINI_API_KEY", "GOOGLE_GEMINI_BASE_URL", "USERPROFILE", "HOME", "DBUS_SESSION_BUS_ADDRESS"}
        ),
    ),
    Release("antigravity", 2, "google_cli", acceptance=SOURCE),
    driver,
    selection,
    "key",
    "accounts.google.com",
    "/o/oauth2/auth",
    "google",
    "google",
    key_profile=KeyProfile("gemini_key", "google"),
    login_redirect="https://antigravity.google/oauth-callback",
    development=development,
    demo_system=True,
    local_sources=local_sources,
    local_projects=local_projects,
    local_sessions=local_sessions,
    quota_group=quota_group,
    oauth_check_seconds=75,
    resources=frozenset(
        {"attachments", "search", "combined", "execution", "delegation"}
    ),
)
