"""One-shot internal endpoints. Only their owning Session gets a route."""

import asyncio
import secrets
import socket
from contextlib import asynccontextmanager
from pathlib import Path

from ..contract import Binding

_endpoints = {}


@asynccontextmanager
async def listen(receive):
    endpoint = Path(secrets.token_hex(32))
    _endpoints[endpoint] = receive
    try:
        yield endpoint
    finally:
        del _endpoints[endpoint]


def binding(endpoint):
    callback = _endpoints[endpoint]

    def receive(reader, writer):
        if _endpoints.get(endpoint) is not callback:
            writer.close()
            return
        task = callback(reader, writer)
        if task is not None:
            asyncio.create_task(task)

    return Binding(None, 0, receive)


async def pair():
    # Connected in-process sockets provide StreamWriter.start_tls on Proactor.
    left, right = socket.socketpair()
    try:
        # The first endpoint terminates guest TLS as the server. Two client
        # streams would make start_tls negotiate the wrong side of the handshake.
        loop = asyncio.get_running_loop()
        connected = loop.create_future()

        def accept(reader, writer):
            connected.set_result((reader, writer))

        reader = asyncio.StreamReader(limit=8 * 1024**2)
        await loop.connect_accepted_socket(
            lambda: asyncio.StreamReaderProtocol(reader, accept), left
        )
        a = await connected
        b = await asyncio.open_connection(sock=right, limit=8 * 1024**2)
        return a, b
    except BaseException:
        left.close()
        right.close()
        raise


async def request(endpoint: Path, data: bytes) -> bytes:
    """One request to an existing lease, with no extra guest listener."""
    route = binding(endpoint)
    service, (reader, writer) = await pair()
    try:
        route.receive(*service)
        writer.write(data + b"\n")
        await writer.drain()
        return await reader.readline()
    finally:
        writer.close()
