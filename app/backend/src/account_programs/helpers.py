"""Fixed, OS-installed local services. The Web process holds no signing secrets."""

import asyncio
import os
import socket
import sqlite3
import struct
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from pydantic import Field

from contracts import Contract
from db import Fault
from harness_versions import metadata as md


class Trust(Contract):
    instance: str
    service_uid: int = Field(gt=0)
    runner_uid: int = Field(gt=0)
    signer_uid: int = Field(gt=0)
    runner: md.Digest
    signer: md.Digest


def installed():
    if not hasattr(os, "getuid"):
        return None
    user = os.getuid()
    path = Path(f"/etc/curio/hq/{user}.json")
    if not path.exists():
        return None
    for item in (path, *path.parents):
        st = item.lstat()
        if st.st_uid or st.st_mode & 0o022 or item.is_symlink():
            raise ValueError("unsafe configuration")
    trust = Trust.model_validate(md.strict_json(path.read_bytes()))
    if (
        user != trust.service_uid
        or len({user, trust.signer_uid, trust.runner_uid}) != 3
        or trust.signer == trust.runner
    ):
        raise ValueError("identity")
    return trust


def peer(stream):
    sock = stream.get_extra_info("socket")
    return struct.unpack(
        "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )[1]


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


async def call(
    trust, role, action, *, progress=None, copy_program=None, copy_files=None, **fields
):
    if not trust or role not in ("runner", "signer"):
        raise OSError("helper unavailable")
    async with asyncio.timeout(
        1860 if action == "run" else 120 if action == "latest" else 6
    ):
        reader, writer = await asyncio.open_unix_connection(
            f"/run/curio-hq-{role}-{trust.service_uid}/control"
        )
        try:
            if peer(writer) != getattr(trust, role + "_uid"):
                raise ValueError("peer")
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
