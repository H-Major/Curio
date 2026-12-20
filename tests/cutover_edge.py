"""Disposable HTTP/1.1 test edge. No configurable hosts, trust store or control API."""

import asyncio
import base64
import secrets
import ssl
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext, suppress

import h11
from browser_instance import instance

from identity.security import token
from listeners import bind

HOST = "switch.example.invalid"
REMOTE = "https://" + HOST
LOOP = "127.0.0.1"
DROP = {
    b"authorization",
    b"proxy-authorization",
    b"forwarded",
    b"x-real-ip",
    b"x-curio-remote",
    b"connection",
    b"proxy-connection",
    b"keep-alive",
    b"content-length",
    b"transfer-encoding",
    b"upgrade",
}
CHALLENGE = (
    b"HTTP/1.1 401 Unauthorized\r\n"
    b'WWW-Authenticate: Basic realm="cutover-test"\r\n'
    b"Cache-Control: no-store\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
)


async def incoming(reader):
    """One bounded browser request per connection. Never relay a second HTTP request."""
    packet = h11.Connection(h11.SERVER)
    request, body = None, bytearray()
    while True:
        event = packet.next_event()
        if event is h11.NEED_DATA:
            packet.receive_data(await reader.read(65536))
        elif isinstance(event, h11.Request):
            request = event
        elif isinstance(event, h11.Data):
            body.extend(event.data)
            if len(body) > 1024 * 1024:
                return None
        elif isinstance(event, h11.EndOfMessage):
            if packet.trailing_data[0]:
                return None
            return request, bytes(body)
        else:
            return None


async def copy(source, target):
    try:
        while data := await source.read(65536):
            target.write(data)
            await target.drain()
    except (ConnectionError, ssl.SSLError):
        pass  # A tab closed during streaming.
    finally:
        target.close()


class Edge:
    def __init__(self, upstream, port, ca):
        self.upstream = upstream
        self.port = port
        self.client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.client.load_verify_locations(cafile=ca)
        self.protected = True
        self.credentials = {"username": "edge", "password": token(), "origin": REMOTE}
        self.basic = b"Basic " + base64.b64encode(
            b"edge:" + self.credentials["password"].encode()
        )
        self.active = set()
        self.errors = []
        self.forwarded = self.challenges = self.upgrades = 0

    async def protect(self, enabled):
        # No keep-alive connection or already upgraded stream may outlive a switch.
        self.protected = enabled
        tasks = tuple(self.active)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def finished(self, task):
        if not task.cancelled() and (error := task.exception()):
            self.errors.append(type(error).__name__)

    async def connect(self, end, client):
        task = asyncio.current_task()
        self.active.add(task)
        task.add_done_callback(self.finished)
        service = None
        try:
            async with asyncio.timeout(20):
                message = await incoming(end)
                if not message:
                    return
                request, body = message
                authorization = [v for k, v in request.headers if k == b"authorization"]
                if self.protected and (
                    len(authorization) != 1
                    or not secrets.compare_digest(authorization[0], self.basic)
                ):
                    self.challenges += 1
                    client.write(CHALLENGE)
                    await client.drain()
                    return
                upgrade = (b"upgrade", b"websocket") in request.headers
                headers = [
                    (k, v)
                    for k, v in request.headers
                    if k not in DROP and not k.startswith(b"x-forwarded-")
                ]
                if upgrade:
                    headers.extend(
                        [(b"connection", b"Upgrade"), (b"upgrade", b"websocket")]
                    )
                else:
                    headers.append((b"connection", b"close"))
                if body or request.method in {b"POST", b"PUT", b"PATCH"}:
                    headers.append((b"content-length", str(len(body)).encode()))
                packet = h11.Connection(h11.CLIENT)
                forwarded = h11.Request(
                    method=request.method, target=request.target, headers=headers
                )
                origin, service = await asyncio.open_connection(LOOP, self.upstream)
                self.forwarded += 1
                # Hand off headers and body together, also on early CSRF refusals.
                frames = (forwarded, h11.Data(data=body), h11.EndOfMessage())
                service.write(b"".join(packet.send(event) for event in frames))
                await service.drain()
                status = await origin.readline()
                client.write(status)
                await client.drain()
            if upgrade and status.startswith(b"HTTP/1.1 101 "):
                self.upgrades += 1
                async with asyncio.TaskGroup() as pipes:
                    pipes.create_task(copy(end, service))
                    pipes.create_task(copy(origin, client))
            else:
                await copy(origin, client)
        except (ConnectionError, TimeoutError, ssl.SSLError, h11.RemoteProtocolError):
            pass  # Browser preconnects and interrupted responses.
        finally:
            if service:
                service.close()
            client.close()
            self.active.discard(task)

    async def probe(self, path, *, host=HOST, headers=(), method="GET", basic=False):
        """Use the same TLS endpoint as Chromium, even for negative Host checks."""
        async with asyncio.timeout(10):
            source, sink = await asyncio.open_connection(
                LOOP, self.port, ssl=self.client, server_hostname=HOST
            )
            try:
                lines = [
                    f"{method} {path} HTTP/1.1",
                    f"Host: {host}",
                    *headers,
                ]
                if basic:
                    lines.append("Authorization: " + self.basic.decode())
                sink.write(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))
                await sink.drain()
                status = int((await source.readline()).split()[1])
                raw = await source.readuntil(b"\r\n\r\n")
                return status, raw.lower()
            finally:
                sink.close()
                with suppress(ConnectionError):
                    await sink.wait_closed()


@asynccontextmanager
async def laboratory(*, configure=nullcontext):
    with bind(50180, strict=False) as public, bind(50280, strict=False) as upstream:
        port = public.getsockname()[1]
        async with (
            instance(public_entry=(HOST, port)) as ui,
            AsyncExitStack() as stack,
        ):
            stack.enter_context(configure(ui))
            await stack.enter_async_context(ui.mount(port=50380, tunnel=upstream))
            edge = Edge(upstream.getsockname()[1], port, ui.tmp / "public" / "ca")
            relay = await asyncio.start_server(
                edge.connect, sock=public, ssl=ui.public_tls
            )
            try:
                yield ui, edge
            finally:
                await edge.protect(True)
                try:
                    await asyncio.gather(*(tab.close() for tab in ui.browser.contexts))
                finally:
                    relay.close()
                    await edge.protect(True)
                    await relay.wait_closed()
            assert not edge.errors, edge.errors
            assert not edge.active
