"""A disposable process scope with private control and service sockets."""

from __future__ import annotations

import asyncio
import base64
import os
from contextlib import suppress
from pathlib import Path

from db import finish_io, require

from ..contract import FAILURE, Binding, Image
from . import ipc
from .host import environment, kill, limit_exit
from .inside import packet, send
from .launch import command, packet_data


async def reap(child: asyncio.subprocess.Process):
    if child.stdin:
        child.stdin.close()
    try:
        # Drain complete buffers even when a hostile child filled its pipes.
        if child.stdout:
            with suppress(OSError):
                while await child.stdout.read(65536):
                    pass
    finally:
        await child.wait()
        # wait() can return as soon as the exit code is known. Reap
        # the write pipe here, while its event loop is still alive.
        if child.stdin:
            with suppress(ConnectionError):
                await child.stdin.wait_closed()


class Session:
    def __init__(self, check, abort, limit):
        self.check = check
        self.abort = abort
        self.limit = limit
        self.child: asyncio.subprocess.Process | None = None
        self.outputs: dict[str, bytes] = {}
        self.writer = None
        self.listener = None
        self.servers: list[asyncio.Server] = []
        self.control: asyncio.Task | None = None
        self.future = None
        self.done = False
        self.unit = ipc.scope_name()

    async def start(self, plan: Image, bindings: list[Binding], group):
        with ipc.handshake() as root:
            parent = root / "parent"
            files = {"/run/parent": parent}
            services = []
            addresses = ["127.0.0.1 localhost", "::1 localhost"]
            for i, binding in enumerate(bindings, 1):
                self.check()
                path = root / f"service{i}"
                dest = f"/run/service{i}"
                ip = "127.0.0.1"
                if binding.hostname:
                    ip = f"127.0.3.{i}"
                    addresses.append(f"{ip} {binding.hostname}")
                server = await asyncio.start_unix_server(
                    binding.receive, str(path), backlog=6
                )
                self.servers.append(server)
                services.append((ip, binding.port, dest))
                files[dest] = path
            hosts = root / "hosts"
            hosts.write_text("\n".join(addresses) + "\n")
            files["/etc/hosts"] = hosts
            nss = root / "nsswitch"
            nss.write_text("hosts: files\n")
            files["/etc/nsswitch.conf"] = nss
            data = packet_data(plan, services)
            ok = asyncio.get_running_loop().create_future()

            def receive(reader, writer):
                if self.control or self.done:
                    writer.close()
                    return
                self.control = asyncio.create_task(
                    self._control(reader, writer, ok, data)
                )

            self.listener = await asyncio.start_unix_server(
                receive, str(parent), backlog=1
            )
            cmd = command(
                plan, files, self.unit, any(b.port == 443 for b in bindings), group
            )

            async def spawn():
                self.check()
                self.child = await asyncio.create_subprocess_exec(
                    *cmd,
                    env=environment(),
                    cwd=root,
                    start_new_session=True,
                    stdin=-1,
                    stdout=-1,
                    stderr=-3,
                    limit=8 * 1024**2,
                )

            # Always register a late child so close can terminate the whole tree.
            await finish_io(asyncio.create_task(spawn()))
            assert self.child is not None
            self.check()
            waiting = asyncio.create_task(self.child.wait())
            try:
                await asyncio.wait((waiting, ok), return_when=asyncio.FIRST_COMPLETED)
                require(ok.done() and ok.result(), FAILURE, 503)
            finally:
                waiting.cancel()
                await asyncio.gather(waiting, return_exceptions=True)
            self.listener.close()
            return self.child

    def kill(self):
        self.done = True
        for server in self.servers:
            server.close()
        self._drop_response()
        if self.child:
            kill(self.child)

    def _drop_response(self):
        future, self.future = self.future, None
        if future and not future.done():
            future.set_result(None)

    async def _control(self, reader, writer, ok, data):
        self.writer = writer
        try:
            pid, uid, _ = ipc.peer(writer)
            require(not self.done and uid == os.getuid() and pid > 0, FAILURE, 503)
            current = Path(f"/proc/{pid}/cgroup").read_text()
            require(current.strip().endswith("/" + self.unit), FAILURE, 503)
            self.check()
            await send(writer, data)
            data.clear()
            require((await packet(reader)) == {"ready": True}, FAILURE, 503)
            ok.set_result(True)
            while True:
                value = await packet(reader)
                if "exit" in value:
                    if not self.done and limit_exit(value["exit"]):
                        self.limit()
                    self.outputs = {
                        n: base64.b64decode(v, validate=True)
                        for n, v in value["files"].items()
                    }
                    return
                if self.future and not self.future.done():
                    self.future.set_result(value["result"])
                # Never retain an auth-file response during the next read.
                del value
        except Exception:  # noqa: BLE001 - an untrusted child must not leak IPC content to a task log
            self.abort()
        finally:
            if not ok.done():
                ok.set_result(False)
            data.clear()
            self._drop_response()
            writer.close()

    async def read_files(self):
        files = await self._request({"op": "read"})
        return {
            name: base64.b64decode(data, validate=True) for name, data in files.items()
        }

    async def manager(self, port, method, path, headers, body):
        data = await self._request(
            {
                "op": "manager",
                "port": port,
                "method": method,
                "path": path,
                "headers": headers,
                "body": body,
            }
        )
        return data["status"], base64.b64decode(data["body"], validate=True)

    async def _request(self, command):
        require(
            not self.done and self.writer and self.control and not self.control.done(),
            FAILURE,
            503,
        )
        pending = asyncio.get_running_loop().create_future()
        self.future = pending
        try:
            await send(self.writer, command)
            value = await pending
            require(isinstance(value, dict), FAILURE, 503)
            return value
        finally:
            self._drop_response()

    async def collect(self):
        if self.control:
            await self.control
        return self.outputs

    async def close(self):
        self.kill()
        if self.listener:
            self.listener.close()
            self.listener = None
        if self.writer:
            self.writer.close()
        try:
            if self.child:
                await reap(self.child)
        finally:
            if self.control:
                await asyncio.gather(self.control, return_exceptions=True)
                self.control = None
            self.writer = None
            self.outputs.clear()
            for server in self.servers:
                await server.wait_closed()
            self.servers.clear()
