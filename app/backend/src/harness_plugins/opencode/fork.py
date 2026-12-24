"""Supply OpenCode's exclusive 'before' API when ACP can only fork the tip."""

import asyncio
import json
import re
import secrets

import httpx

from acp_proxy.client import Unsupported
from db import require
from development import host


async def before(launch, directory, session, message, proxy):
    if (
        launch.delegated
        or not re.fullmatch(r"ses_[a-zA-Z0-9_-]+", session)
        or not re.fullmatch(r"msg_[a-zA-Z0-9_-]+", message)
    ):
        raise Unsupported
    password = secrets.token_urlsafe(32)
    proc = await host.spawn(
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
        env=dict(launch.env, OPENCODE_PASSWORD=password),
    )
    try:
        async with asyncio.timeout(15):
            assert proc.stdout
            info = json.loads(await proc.stdout.readline())
            url = info["url"]
            if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{3,4}", url):
                raise Unsupported
            # No external proxy, redirects, inherited cookies or browser endpoint.
            async with httpx.AsyncClient(
                base_url=url, trust_env=False, timeout=10
            ) as api:
                if (await api.get("/api/model")).status_code != 401:
                    raise Unsupported
                # Check the authenticated store before sending a mutation.
                # A different HOME, account or project can expose a different DB.
                async with api.stream(
                    "GET", f"/api/session/{session}", auth=("opencode", password)
                ) as current:
                    if current.status_code != 200:
                        raise Unsupported
                    raw = bytearray()
                    async for data in current.aiter_bytes():
                        raw.extend(data)
                        if len(raw) > 256 * 1024:
                            raise Unsupported
                    if json.loads(raw)["data"]["id"] != session:
                        raise Unsupported
                proxy.check()
                if proc.returncode is not None:
                    raise Unsupported
                proxy.created = True
                async with api.stream(
                    "POST",
                    f"/api/session/{session}/fork",
                    auth=("opencode", password),
                    json={"before": message},
                ) as response:
                    if response.status_code in (400, 404, 405, 422):
                        proxy.created = False
                        raise Unsupported
                    require(response.status_code == 200, "DEVELOPMENT_PROTOCOL", 503)
                    raw = bytearray()
                    async for data in response.aiter_bytes():
                        raw.extend(data)
                        require(len(raw) <= 256 * 1024, "DEVELOPMENT_PROTOCOL", 503)
                    return json.loads(raw)["data"]["id"]
    finally:
        await host.terminate(proc)
