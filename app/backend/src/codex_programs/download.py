"""Cancellable, prefix-resumable transfers of pinned Codex artifacts."""

import asyncio
import math
import time
from contextlib import asynccontextmanager
from typing import BinaryIO, Literal

import httpx

from db import Fault

from .artifacts import Artifact
from .models import Installation, Source

Route = Literal["official", "domestic"]
HOSTS = {
    "official": {"registry.npmjs.org"},
    "domestic": {"registry.npmmirror.com", "cdn.npmmirror.com"},
}
SLOW_WINDOW = 5.0
SLOW_RATE = 384 * 1024


class OversizedResponse(Exception):
    """Never append a response exceeding the trusted descriptor."""


@asynccontextmanager
async def request(
    client: httpx.AsyncClient, item: Artifact, route: Route, start: int, end: int
):
    url = httpx.URL(item.url(route))
    headers = {"Accept-Encoding": "identity"}
    if start or end != item.size - 1:
        headers["Range"] = f"bytes={start}-{end}"
    for _ in range(4):
        if (
            url.scheme != "https"
            or url.host not in HOSTS[route]
            or url.port not in (None, 443)
            or url.userinfo
            or url.fragment
        ):
            raise httpx.ProtocolError("unexpected download host")
        async with client.stream(
            "GET", url, headers=headers, follow_redirects=False
        ) as res:
            if res.is_redirect and res.headers.get("location"):
                url = url.join(res.headers["location"])
                continue
            if res.status_code in {400, 416} and "Range" in headers and start:
                headers.pop("Range")
                start = 0
                continue
            res.raise_for_status()
            if res.status_code == 206:
                if (
                    res.headers.get("content-range")
                    != f"bytes {start}-{end}/{item.size}"
                ):
                    raise httpx.ProtocolError("invalid byte range")
            elif res.status_code != 200:
                raise httpx.ProtocolError("unexpected response")
            if res.headers.get("content-encoding", "identity") != "identity":
                raise httpx.ProtocolError("unexpected encoding")
            yield res
            return
    raise httpx.ProtocolError("too many redirects")


async def sample(client: httpx.AsyncClient, item: Artifact, route: Route):
    size = min(item.size, 64 * 1024)
    before = time.monotonic()
    try:
        async with asyncio.timeout(5), request(client, item, route, 0, size - 1) as res:
            received = 0
            async for chunk in res.aiter_bytes():
                received += len(chunk)
                if received >= size:
                    return time.monotonic() - before
    except (TimeoutError, httpx.HTTPError):
        pass
    return math.inf


async def alternative(
    client: httpx.AsyncClient, item: Artifact, source: Source
) -> Route:
    if source == "official":
        return "official"
    if source == "domestic_first":
        return "official"
    official, domestic = await asyncio.gather(
        sample(client, item, "official"), sample(client, item, "domestic")
    )
    return "domestic" if domestic < official else "official"


async def receive(
    client: httpx.AsyncClient,
    item: Artifact,
    stream: BinaryIO,
    route: Route,
    progress: Installation,
    base: int,
    *,
    detect_slow: bool,
):
    start = stream.seek(0, 2)
    before = time.monotonic()
    async with request(client, item, route, start, item.size - 1) as response:
        # A host may ignore Range. Retain the existing prefix and count only new data.
        skip = start if response.status_code == 200 else 0
        async for chunk in response.aiter_bytes():
            if skip:
                skip, chunk = max(0, skip - len(chunk)), chunk[skip:]
            if chunk:
                if stream.tell() + len(chunk) > item.size:
                    raise OversizedResponse
                stream.write(chunk)
                progress.downloaded = base + stream.tell()
                progress.detail = None
            elapsed = time.monotonic() - before
            if detect_slow and elapsed >= SLOW_WINDOW and stream.tell() < item.size:
                if stream.tell() - start < elapsed * SLOW_RATE:
                    raise TimeoutError
                before, start = time.monotonic(), stream.tell()
        if stream.tell() != item.size:
            raise httpx.ReadError("incomplete download")


async def download(
    client: httpx.AsyncClient,
    item: Artifact,
    stream: BinaryIO,
    source: Source,
    progress: Installation,
    base: int = 0,
):
    """Only contiguous bytes on disk count. Samples and retries never advance progress."""
    route: Route = "domestic" if source == "domestic_first" else "official"
    progress.source = "cache"
    progress.detail = None
    integrity_error = False
    compared = False

    def discard(failed_source: str | None) -> Route:
        nonlocal integrity_error
        stream.seek(0)
        stream.truncate()
        progress.downloaded = base
        progress.detail = "discarded"
        progress.restarted = True
        if integrity_error:
            raise Fault("INSTALL_INTEGRITY", 503)
        integrity_error = True
        return (
            "domestic"
            if source != "official" and failed_source == "official"
            else "official"
        )

    for attempt in range(6):
        completed = stream.seek(0, 2)
        if completed >= item.size:
            progress.stage = "verifying"
            progress.cancellable = False
            progress.downloaded = base + min(item.size, completed)
            if await asyncio.to_thread(item.valid, stream):
                return
            route = discard(progress.source)
        progress.stage = "downloading"
        progress.source = route
        progress.cancellable = True
        progress.downloaded = base + stream.tell()
        try:
            await receive(
                client,
                item,
                stream,
                route,
                progress,
                base,
                # A short sample can overestimate sustained mirror throughput.
                # Return to the official source without an endless comparison loop.
                detect_slow=source != "official"
                and (not compared or route == "domestic"),
            )
        except OversizedResponse:
            route = discard(route)
        except (httpx.HTTPError, TimeoutError):
            progress.detail = "reconnecting"
            if stream.tell() == item.size:
                continue
            if not compared and source != "official":
                progress.detail = "switching"
                route = await alternative(client, item, source)
                compared = True
            elif route == "domestic":
                route = "official"
            else:
                await asyncio.sleep(min(2, 0.3 * (attempt + 1)))
        finally:
            stream.flush()
    progress.cancellable = False
    progress.stage = "verifying"
    if await asyncio.to_thread(item.valid, stream):
        return
    if stream.seek(0, 2) >= item.size:
        stream.seek(0)
        stream.truncate()
        progress.downloaded = base
        raise Fault("INSTALL_INTEGRITY", 503)
    raise Fault("INSTALL_NETWORK", 503)
