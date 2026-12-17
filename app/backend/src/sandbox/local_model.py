"""Narrow, one-connection HTTP mediation for an explicitly selected local model.

An AppContainer does not normally contact arbitrary services on the host's
loopback. Its in-container listener forwards framed data via stdio. This side
accepts only a Chat Completions POST to the application's fixed destination.
"""

import asyncio
import json
import secrets
import struct
import tempfile
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

import h11
import httpx

from db import require

from . import windows_host as host
from .process import stop


class LocalModel:
    def __init__(self, url: str, data: Path, components: Path | None = None):
        parts = urlsplit(url)
        require(
            parts.scheme in ("http", "https")
            and parts.hostname in ("127.0.0.1", "::1", "localhost")
            and not parts.username
            and not parts.password
            and not parts.query
            and not parts.fragment,
            "OPENCODE_ENDPOINT",
            422,
        )
        self.url = url.rstrip("/") + "/chat/completions"
        self.identity = host.container_id(data)
        self.components = components
        self.prefix = "/" + secrets.token_urlsafe(32)
        self.proc = None
        self.task = None
        self.home = tempfile.TemporaryDirectory(prefix="ct-local-model-")
        self.streams: dict[int, asyncio.Queue[bytes]] = {}
        self.requests: dict[int, asyncio.Task] = {}

    async def start(self):
        home = Path(self.home.name)
        self.proc = await host.spawn(
            home,
            [],
            host.environment(home),
            home,
            None,
            manager_id=self.identity,
            local_model=True,
            components=self.components,
        )
        assert self.proc.stdout
        raw = await asyncio.wait_for(self.proc.stdout.readexactly(4), 10)
        port = struct.unpack("<I", raw)[0]
        require(0 < port <= 65535, "OPENCODE_ISOLATION", 503)
        self.task = asyncio.create_task(self.read())
        return f"http://127.0.0.1:{port}{self.prefix}"

    async def close(self):
        tasks = list(self.requests.values())
        if self.task:
            tasks.append(self.task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await stop(self.proc)
        self.home.cleanup()

    async def read(self):
        assert self.proc and self.proc.stdout
        pipe = self.proc.stdout
        try:
            while True:
                key, size = struct.unpack("<II", await pipe.readexactly(8))
                if size > 16384 or not key:
                    return
                if not size:
                    self.streams.pop(key, None)
                    if active := self.requests.pop(key, None):
                        active.cancel()
                    continue
                stream = self.streams.get(key)
                if not stream:
                    if len(self.streams) >= 8:
                        return
                    stream = self.streams[key] = asyncio.Queue(maxsize=32)
                    self.requests[key] = asyncio.create_task(self.respond(key, stream))
                block = await pipe.readexactly(size)
                # Keep a completed stream reserved until the listener reports
                # EOF. Never interpret trailing bytes as a second request.
                if key in self.requests:
                    try:
                        await asyncio.wait_for(stream.put(block), 1)
                    except TimeoutError:
                        if active := self.requests.get(key):
                            active.cancel()
        except (OSError, EOFError):
            pass
        finally:
            for task in self.requests.values():
                task.cancel()

    async def write(self, key: int, data: bytes):
        assert self.proc and self.proc.stdin
        for offset in range(0, max(1, len(data)), 65536):
            block = data[offset : offset + 65536]
            self.proc.stdin.write(struct.pack("<II", key, len(block)) + block)
            await self.proc.stdin.drain()

    async def respond(self, key, reader):
        try:
            async with asyncio.timeout(600):
                await self.forward(key, reader)
        except (
            OSError,
            EOFError,
            ValueError,
            RecursionError,
            h11.ProtocolError,
            httpx.HTTPError,
        ):
            pass
        finally:
            self.requests.pop(key, None)
            with suppress(OSError):
                await self.write(key, b"")

    async def forward(self, key: int, reader: asyncio.Queue[bytes]):
        connection = h11.Connection(h11.SERVER, max_incomplete_event_size=32768)
        content = bytearray()
        headers = {"Content-Type": "application/json"}
        while True:
            event = connection.next_event()
            if event is h11.NEED_DATA:
                data = await asyncio.wait_for(reader.get(), 20)
                if not data:
                    return
                connection.receive_data(data)
            elif isinstance(event, h11.Request):
                if (
                    event.method != b"POST"
                    or event.target != (self.prefix + "/chat/completions").encode()
                ):
                    return
                for name, value in event.headers:
                    if name == b"authorization":
                        headers["Authorization"] = value.decode("ascii")
            elif isinstance(event, h11.Data):
                if len(content) + len(event.data) > 32 * 1024 * 1024:
                    return
                content.extend(event.data)
            elif isinstance(event, h11.EndOfMessage):
                break
            else:
                return
        if not isinstance(json.loads(content), dict):
            return
        # Ignore Host, proxy headers and redirects. Don't replay on failures.
        async with (
            httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=590
            ) as client,
            client.stream(
                "POST", self.url, headers=headers, content=bytes(content)
            ) as response,
        ):
            out = h11.Response(
                status_code=response.status_code,
                headers=[
                    (
                        "Content-Type",
                        response.headers.get("content-type", "application/json"),
                    ),
                    ("Connection", "close"),
                ],
            )
            await self.write(key, connection.send(out) or b"")
            async for block in response.aiter_bytes():
                if block:
                    await self.write(key, connection.send(h11.Data(data=block)) or b"")
            if end := connection.send(h11.EndOfMessage()):
                await self.write(key, end)
