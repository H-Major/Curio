"""Short-lived authenticated loopback API, scoped to one native session."""

import asyncio
import json
import re
import secrets
from contextlib import asynccontextmanager

import httpx

from acp_proxy.client import Unsupported
from development import host


async def read(response, limit):
    raw = bytearray()
    async for data in response.aiter_bytes():
        if len(raw) + len(data) > limit:
            raise Unsupported
        raw.extend(data)
    return json.loads(raw)["data"]


@asynccontextmanager
async def session_api(launch, directory, session, check):
    if not re.fullmatch(r"ses_[a-zA-Z0-9_-]+", session):
        raise Unsupported
    check()
    password = secrets.token_urlsafe(32)
    env = dict(launch.env, OPENCODE_PASSWORD=password)
    profile = None
    if launch.delegated:
        profile = await host.share_profile(launch.root, env, launch.delegated)
        check()
    runner = getattr(launch, "host", host)
    proc = await runner.spawn(
        directory=directory,
        command=[
            launch.command[0],
            "serve",
            "--stdio",
            "--hostname",
            "127.0.0.1",
            "--port",
            "0",
            "--log-level",
            "none",
        ],
        env=None if profile else env,
        profile=profile,
    )
    try:
        async with asyncio.timeout(15):
            assert proc.stdout
            url = json.loads(await proc.stdout.readline())["url"]
            if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}", url):
                raise Unsupported
        async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=10) as api:
            if (await api.get("/api/model")).status_code != 401:
                raise Unsupported
            api.auth = ("opencode", password)
            # Check the authenticated store. Another HOME may expose a different DB.
            path = f"/api/session/{session}"
            async with api.stream("GET", path) as current:
                if (
                    current.status_code != 200
                    or (await read(current, 256 * 1024))["id"] != session
                ):
                    raise Unsupported
            check()
            if proc.returncode is not None:
                raise Unsupported
            yield api, path
    finally:
        await runner.terminate(proc)
