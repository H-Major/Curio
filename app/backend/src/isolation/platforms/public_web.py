"""Per-command proxy. Resolve once outside the namespace and dial the checked IP."""

import asyncio
import re
import socket
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from db import Fault
from identity.policy import ProxyMapping, resolve_public

from .. import egress, proxy, proxy_dns


async def pipe(reader, writer, check):
    while block := await reader.read(65536):
        check()
        writer.write(block)
        await writer.drain()


async def serve(reader, client, check):
    peer = None
    transfers = []
    try:
        async with asyncio.timeout(20):
            check()
            request = await reader.readuntil(b"\r\n\r\n")
            if len(request) > 16384:
                return
            line = request.split(b"\r\n", 1)[0].decode("ascii")
            method, target, version = line.split(" ")
            if version not in ("HTTP/1.0", "HTTP/1.1"):
                return
            url = None
            if method == "CONNECT" and target.endswith(":443"):
                host = target[:-4]
                port = 443
            elif method in ("GET", "HEAD"):
                url = urlsplit(target)
                if (
                    url.scheme != "http"
                    or (url.port or 80) != 80
                    or url.username is not None
                ):
                    return
                host = url.hostname
                port = 80
            else:
                return
            if not host or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
                return
            host = host.lower()
            relay = proxy.select(host, port)
            try:
                addresses = await resolve_public(host, port)
            except ProxyMapping:
                addresses = [await proxy_dns.mapped(host, port, relay, check)]
            check()
            for address in sorted(addresses, key=lambda ip: ":" in ip):
                if relay:
                    stream, peer = await proxy.tunnel(
                        relay, address, port, None, egress.client_tls(), check, 16384
                    )
                    break
                try:
                    async with asyncio.timeout(4):
                        stream, peer = await asyncio.open_connection(
                            address, port, flags=socket.AI_NUMERICHOST
                        )
                    break
                except OSError:
                    continue
            else:
                return
            check()
        if url is not None:
            uri = (url.path or "/") + ("?" + url.query if url.query else "")
            if not re.fullmatch(r"[!-~]+", uri):
                return
            peer.write(
                f"{method} {uri} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode()
            )
            await peer.drain()
            await pipe(stream, client, check)
        else:
            client.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await client.drain()
            transfers = [
                asyncio.create_task(pipe(reader, peer, check)),
                asyncio.create_task(pipe(stream, client, check)),
            ]
            await asyncio.wait(transfers, return_when=asyncio.FIRST_COMPLETED)
    except (
        OSError,
        ValueError,
        Fault,
        proxy.ProxyError,
        asyncio.IncompleteReadError,
        asyncio.LimitOverrunError,
    ):
        pass
    finally:
        client.close()
        if peer:
            peer.close()
        for task in transfers:
            task.cancel()
        await asyncio.gather(*transfers, return_exceptions=True)


@asynccontextmanager
async def bridge(check, listen):
    tasks = set()

    def receive(reader, writer):
        if len(tasks) >= 6:
            writer.close()
            return
        task = asyncio.create_task(serve(reader, writer, check))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    try:
        async with listen(receive) as path:
            yield path
    finally:
        active = list(tasks)
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
