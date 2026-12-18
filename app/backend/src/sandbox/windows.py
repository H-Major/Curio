"""System AppContainer with either inbox developer tools or signed release files."""

import asyncio
import ctypes
import os
from pathlib import Path

import httpx

from db import require

from . import bundled
from . import windows_host as host
from .models import Component, Installation
from .policy import LaunchFailure

BUNDLE = Path(__file__).resolve().parents[2] / "components" / "windows"


def helper(root: Path):
    return root / "sandbox-components" / "windows"


def verify(directory: Path):
    return bundled.matches(BUNDLE, directory, host.PROGRAMS) and host.verify_host(
        directory
    )


def components(root: Path) -> Path | None:
    directory = helper(root)
    if not directory.exists() and not BUNDLE.exists():
        return None
    require(
        bundled.matches(BUNDLE, directory, host.PROGRAMS), "OPENCODE_ISOLATION", 503
    )
    return directory


def probe(root: Path) -> Component:
    if (
        os.name != "nt"
        or not host.host().is_file()
        or not all(
            (host.system() / program).is_file()
            for program in ("icacls.exe", "curl.exe")
        )
    ):
        return Component(
            name="AppContainer", status="incompatible", reason="NO_COMPATIBLE_COMPONENT"
        )
    directory = helper(root)
    candidate = directory if directory.exists() else BUNDLE if BUNDLE.exists() else None
    if not (verify(candidate) if candidate else host.verify_host()):
        return Component(name="AppContainer", status="error", reason="SIGNATURE_FAILED")
    try:
        if asyncio.run(host.exercise(candidate)):
            if candidate == BUNDLE:
                return Component(
                    name="AppContainer", status="missing", installable=True
                )
            return Component(name="AppContainer", status="ready")
    except host.NotStarted:
        return Component(
            name="AppContainer", status="restricted", reason="SYSTEM_RESTRICTED"
        )
    return Component(name="AppContainer", status="error", reason="PROBE_FAILED")


def configure(root: Path, progress: Installation):
    bundled.install(
        BUNDLE,
        helper(root),
        host.PROGRAMS,
        verify,
        lambda path: asyncio.run(host.exercise(path)),
        progress,
    )


async def launch(binary, argv, env, home, data, components, *, antigravity=False):
    try:
        return await host.spawn(
            binary,
            argv,
            env,
            home,
            data,
            components=components,
            antigravity=antigravity,
        )
    except host.NotStarted:
        raise LaunchFailure() from None


def remove_profile(path: Path):
    if os.name == "nt":
        # Profiles are scoped to one app-generated identity. Never delete the
        # user's OpenCode profile or remove a global network isolation rule.
        ctypes.windll.userenv.DeleteAppContainerProfile(host.container_id(path))


class ManagementTransport(httpx.AsyncBaseTransport):
    def __init__(self, data: Path, components: Path | None):
        self.identity = host.container_id(data)
        self.components = components

    async def handle_async_request(self, request: httpx.Request):
        body = await request.aread() if request.method == "POST" else None
        code, data = await host.request(
            self.identity,
            str(request.url),
            request.headers.get("authorization"),
            body,
            self.components,
        )
        return httpx.Response(code, content=data, request=request)
