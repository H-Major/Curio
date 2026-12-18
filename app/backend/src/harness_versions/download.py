"""Cancellable, prefix-resumable transfers of signed program archives."""

import asyncio
import math
import time
from contextlib import aclosing, asynccontextmanager
from typing import BinaryIO, Literal

import httpx

from db import Fault

from .files import Artifact
from .models import Installation, Source

Route = Literal["official", "domestic"]
HOSTS = {
    "google": {"storage.googleapis.com"},
    "official": {"registry.npmjs.org"},
    "domestic": {"registry.npmmirror.com", "cdn.npmmirror.com"},
    "github": {
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
    },
}
SLOW_WINDOW = 5.0
SLOW_RATE = 384 * 1024
SEGMENT = 2 * 1024**2
PARALLEL = 4


class OversizedResponse(Exception):
    """Never append a response exceeding the trusted descriptor."""


@asynccontextmanager
async def request(
    client: httpx.AsyncClient,
    item: Artifact,
    route: Route,
    start: int,
    end: int,
    *,
    asset: httpx.URL | None = None,
):
    url = asset or httpx.URL(item.url(route))
    hosts = (
        ({"files.pythonhosted.org"} if route == "official" else {"mirrors.aliyun.com"})
        if item.package.origin == "pypi"
        else HOSTS[route if item.package.origin == "npm" else item.package.origin]
    )
    headers = {"Accept-Encoding": "identity"}
    if start or end != item.size - 1:
        headers["Range"] = f"bytes={start}-{end}"
    for _ in range(4):
        if (
            url.scheme != "https"
            or url.host not in hosts
            or url.port not in (None, 443)
            or url.userinfo
            or url.fragment
        ):
            raise httpx.ProtocolError("unexpected download host")
        async with client.stream(
            "GET", url, headers=headers, follow_redirects=False
        ) as res:
            if res.is_redirect and res.headers.get("location"):
                if item.package.origin == "google":
                    raise httpx.ProtocolError("unexpected Google redirect")
                url = url.join(res.headers["location"])
                continue
            if res.status_code in {400, 416} and "Range" in headers and asset is None:
                headers.pop("Range")
                start = 0
                end = item.size - 1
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


async def segment(client, item, route, asset, start: int, end: int):
    """Resume only the missing suffix of a bounded in-memory range."""
    data = bytearray()
    for _ in range(3):
        offset = start + len(data)
        try:
            async with request(client, item, route, offset, end, asset=asset) as res:
                if res.status_code != 206:
                    raise httpx.ProtocolError("range ignored")
                async for chunk in res.aiter_bytes():
                    if start + len(data) + len(chunk) > end + 1:
                        raise OversizedResponse
                    data.extend(chunk)
        except httpx.TransportError:
            pass
        if start + len(data) == end + 1:
            return data
    raise httpx.ReadError("incomplete range")


async def ranges(client, item, route, asset, start: int):
    """Bound memory and commit in order, including on cancellation."""
    pending = []
    try:
        for offset in range(start, item.size, SEGMENT):
            end = min(item.size, offset + SEGMENT) - 1
            pending.append(
                asyncio.create_task(segment(client, item, route, asset, offset, end))
            )
            if len(pending) == PARALLEL:
                yield await pending[0]
                pending.pop(0)
        for task in pending:
            yield await task
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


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
    segmented: bool = True,
):
    start = stream.seek(0, 2)
    before = time.monotonic()

    def record(chunk: bytes | bytearray):
        nonlocal start, before
        stream.write(chunk)
        progress.downloaded = base + stream.tell()
        progress.detail = None
        elapsed = time.monotonic() - before
        if detect_slow and elapsed >= SLOW_WINDOW and stream.tell() < item.size:
            if stream.tell() - start < elapsed * SLOW_RATE:
                raise TimeoutError
            before, start = time.monotonic(), stream.tell()

    end = min(start + SEGMENT, item.size) - 1 if segmented else item.size - 1
    async with request(client, item, route, start, end) as response:
        if response.status_code == 200:
            end = item.size - 1
        # A host may ignore Range. Retain the existing prefix and count only new data.
        skip = start if response.status_code == 200 else 0
        async for chunk in response.aiter_bytes():
            if skip:
                skip, chunk = max(0, skip - len(chunk)), chunk[skip:]
            if chunk:
                if stream.tell() + len(chunk) > end + 1:
                    raise OversizedResponse
                record(chunk)
        if stream.tell() != end + 1:
            raise httpx.ReadError("incomplete download")
    if end + 1 < item.size:
        async with aclosing(
            ranges(client, item, route, response.url, end + 1)
        ) as parts:
            async for part in parts:
                record(part)


async def download(
    client: httpx.AsyncClient,
    item: Artifact,
    stream: BinaryIO,
    source: Source,
    progress: Installation,
    base: int = 0,
):
    """Only contiguous bytes on disk count. Samples and retries never advance progress."""
    if not item.package.mirror:
        source = "official"
    route: Route = "domestic" if source == "domestic_first" else "official"
    missing: set[Route] = set()
    segmented = True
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
                segmented=segmented,
            )
        except OversizedResponse:
            route = discard(route)
        except (httpx.HTTPError, TimeoutError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (
                404,
                410,
            ):
                missing.add(route)
                if source == "official" or len(missing) == 2:
                    raise Fault(
                        "INSTALL_INTEGRITY" if integrity_error else "INSTALL_MISSING",
                        503,
                    ) from None
                route = "domestic" if route == "official" else "official"
                progress.detail = "switching"
                compared = True
                continue
            if isinstance(exc, httpx.ProtocolError):
                segmented = False
            progress.detail = "reconnecting"
            if stream.tell() == item.size:
                continue
            if not compared and source != "official":
                progress.detail = "switching"
                route = await alternative(client, item, source)
                compared = True
            elif route == "domestic" and "official" not in missing:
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
    raise Fault("INSTALL_INTEGRITY" if integrity_error else "INSTALL_NETWORK", 503)
