"""Supply OpenCode's exclusive 'before' API when ACP can only fork the tip."""

import asyncio
import re

from acp_proxy.client import Unsupported
from db import require

from .api import read, session_api


async def before(launch, directory, session, message, proxy):
    if launch.delegated or not re.fullmatch(r"msg_[a-zA-Z0-9_-]+", message):
        raise Unsupported
    async with (
        asyncio.timeout(15),
        session_api(launch, directory, session, proxy.check) as (api, path),
    ):
        proxy.created = True
        async with api.stream(
            "POST", path + "/fork", json={"before": message}
        ) as response:
            if response.status_code in (400, 404, 405, 422):
                proxy.created = False
                raise Unsupported
            require(response.status_code == 200, "DEVELOPMENT_PROTOCOL", 503)
            return (await read(response, 256 * 1024))["id"]
