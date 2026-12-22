"""Instance-scoped worker lifecycle and framed local requests."""

import asyncio
import socket
import sqlite3
import struct
from pathlib import Path

from cryptography.exceptions import InvalidSignature

from db import Fault, file_io
from harness_versions import metadata as md

from .workers import binding
from .workers.process import Worker


def peer(writer):
    sock = writer.get_extra_info("socket")
    return struct.unpack(
        "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )


async def receive(reader):
    size = int.from_bytes(await reader.readexactly(4), "big")
    if size > md.MAX_SIZE:
        raise ValueError("frame")
    return md.strict_json(await reader.readexactly(size))


async def send(writer, value):
    data = md.canonical(value)
    if len(data) > md.MAX_SIZE:
        raise ValueError("frame")
    writer.write(len(data).to_bytes(4, "big") + data)
    await writer.drain()


class Workers:
    def __init__(self, data: Path):
        self.root = data / binding.DIRECTORY
        self.trust: binding.Trust | None = None
        self.children = {role: Worker(self.root, role) for role in binding.ROLES}
        self.lock = asyncio.Lock()

    async def initialize(self, instance):
        async with self.lock:
            if not self.trust:
                self.trust = await file_io(binding.create, self.root, instance)
            if self.trust.instance != instance:
                raise ValueError("worker identity")

    async def aclose(self):
        await asyncio.gather(*(worker.close() for worker in self.children.values()))

    async def call(
        self,
        role,
        action,
        *,
        progress=None,
        copy_program=None,
        copy_files=None,
        **fields,
    ):
        trust = self.trust
        if not trust or role not in self.children:
            raise OSError("worker unavailable")
        async with asyncio.timeout(
            1860 if action == "run" else 120 if action == "latest" else 15
        ):
            reader, writer = await self.children[role].connect(trust.instance)
            try:
                await send(
                    writer,
                    dict(protocol=1, instance=trust.instance, action=action, **fields),
                )
                if copy_program:
                    from .local_copy import upload

                    await upload(writer, copy_program)
                elif copy_files:
                    from .local_copy import upload_files

                    await upload_files(
                        writer, [(k, "", path) for k, path in copy_files.items()]
                    )
                seq = 0
                while True:
                    value = await receive(reader)
                    if "progress" not in value:
                        if "error" in value:
                            raise Rejected(value["error"])
                        return value
                    seq += 1
                    if not progress or seq != value["seq"]:
                        raise ValueError("sequence")
                    await progress(value["progress"])
            finally:
                writer.close()


class Rejected(Exception):
    pass


# Transport, validation and persistence failures never cross the administrative API.
FAILURES = (
    Rejected,
    Fault,
    InvalidSignature,
    OSError,
    EOFError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    RuntimeError,
    sqlite3.Error,
)
