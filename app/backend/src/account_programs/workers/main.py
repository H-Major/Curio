"""Private Curio worker entry point. The parent's stdin pipe owns our lifetime."""

import asyncio
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(BACKEND / "src"), str(BACKEND.parents[1])]

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from account_programs import helpers
from account_programs.workers import binding
from account_programs.workers.common import ensure


async def request(handler, role, instance, reader, writer):
    msg = await asyncio.wait_for(helpers.receive(reader), 5)
    ensure(msg["protocol"] == 1 and msg["instance"] == instance)
    if role != "runner" or msg["action"] != "run":
        return await handler.dispatch(msg, writer)

    received = asyncio.Event()

    async def disconnected():
        if msg.get("local") or (msg.get("parts") or {}).get("local"):
            await received.wait()
        await reader.read(1)

    operation = asyncio.create_task(handler.dispatch(msg, writer, (reader, received)))
    disconnect = asyncio.create_task(disconnected())
    try:
        done, _ = await asyncio.wait(
            (operation, disconnect), return_when=asyncio.FIRST_COMPLETED
        )
        if operation not in done:
            raise asyncio.CancelledError
        return operation.result()
    finally:
        disconnect.cancel()
        if not operation.cancelling():
            operation.cancel()
        await asyncio.gather(disconnect, operation, return_exceptions=True)


async def serve(role, instance, address):
    os.umask(0o077)
    root = Path.cwd()
    trust = binding.read(root, instance)
    ensure(role in binding.ROLES)
    folder = root / role
    key = Ed25519PrivateKey.from_private_bytes((folder / "key").read_bytes())
    ensure(binding.public(key) == getattr(trust, role))
    if role == "runner":
        from account_programs.workers.runner import Runner

        handler = Runner(trust, key, folder)
    else:
        from account_programs.workers.signer import Signer

        handler = Signer(trust, key, folder)

    async def connected(reader, writer):
        try:
            if helpers.peer(writer)[0] != os.getppid():
                return
            result = await request(handler, role, instance, reader, writer)
            await helpers.send(writer, result)
        except (*helpers.FAILURES, httpx.HTTPError):
            if not writer.is_closing():
                await helpers.send(writer, {"error": "evidence_incomplete"})
        finally:
            writer.close()

    # EOF also arrives if Curio is killed without running its shutdown hooks.
    lifetime = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(lifetime), sys.stdin.buffer
    )
    async with await asyncio.start_unix_server(connected, "\0" + address):
        print("ready", flush=True)
        await lifetime.read(1)


if __name__ == "__main__":
    asyncio.run(serve(*sys.argv[1:]))
