"""Native CLI process with an invocation-specific configuration and local services."""

from __future__ import annotations

import asyncio
import base64
import os
import secrets
import stat
from contextlib import AsyncExitStack
from pathlib import Path
from weakref import WeakSet

import httpx

from db import file_io, finish_io, require
from private_files import is_link

from ..contract import FAILURE, Binding, Image, Target
from . import processes, scratch


def private(home: Path, name: str) -> Path:
    path = Path(name)
    require(
        path.is_absolute()
        and path != home
        and path.is_relative_to(home)
        and ".." not in path.parts,
        FAILURE,
        503,
    )
    current = home
    for part in path.relative_to(home).parts:
        current /= part
        require(not is_link(current), FAILURE, 503)
    return path


def read_outputs(home, names, volatile):
    result = {}
    remaining = 1792 * 1024
    for name in names:
        try:
            path = private(home, name)
            if os.name == "nt":
                from windows_files import open_regular

                fd = open_regular(path)
            else:
                fd = os.open(path, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
        except FileNotFoundError:
            continue
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            limit = remaining if volatile else min(remaining, 512 * 1024)
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_size <= limit,
                FAILURE,
                503,
            )
            data = stream.read(limit + 1)
            require(len(data) == info.st_size, FAILURE, 503)
            remaining -= len(data)
            result[name] = data
    return result


def resolve(value, mounts):
    if value in mounts:
        return str(mounts[value])
    for virtual, source in mounts.items():
        if value.startswith(virtual + os.sep):
            rel = Path(value).relative_to(virtual)
            require(".." not in rel.parts, FAILURE, 503)
            return str(source / rel)
    return value


class Session:
    def __init__(self, target: Target, check, limit):
        self.paths = target.paths
        self.home = Path(self.paths.home)
        self.root = self.home.parent
        self.child: asyncio.subprocess.Process | None = None
        self.check = check
        self.limit = limit
        self.stack = AsyncExitStack()
        self.outputs = self.volatile = ()
        self.pending = set()
        self.servers = []
        self.writers: WeakSet[asyncio.StreamWriter] = WeakSet()
        self.closed = False

    async def listen(self, receive, port=0):
        def accept(reader, writer):
            if self.closed:
                writer.close()
                return
            self.writers.add(writer)
            return receive(reader, writer)

        server = await asyncio.start_server(
            accept if os.name == "nt" else receive,
            "127.0.0.1",
            port,
            limit=8 * 1024**2,
        )
        self.servers.append(server)
        if os.name != "nt":
            await self.stack.enter_async_context(server)
        return server.sockets[0].getsockname()[1]

    async def services(self, bindings: list[Binding], env):
        """Route CLI HTTPS only to this operation's declared protocol handlers."""
        routes = {}
        for binding in bindings:
            if binding.hostname:
                routes[f"{binding.hostname}:{binding.port}".encode()] = binding.receive
            else:
                await self.listen(binding.receive, binding.port)
        if not routes:
            return
        key = secrets.token_hex(24)
        auth = b"Basic " + base64.b64encode(b"curio:" + key.encode())

        async def connect(reader, writer):
            task = asyncio.current_task()
            self.pending.add(task)
            try:
                async with asyncio.timeout(6):
                    head = await reader.readuntil(b"\r\n\r\n")
                    if len(head) > 16384:
                        return
                    line, *headers = head.split(b"\r\n")
                    method, dest, _ = line.split()
                    supplied = [
                        v.strip()
                        for k, _, v in (line.partition(b":") for line in headers)
                        if k.lower() == b"proxy-authorization"
                    ]
                    if (
                        method != b"CONNECT"
                        or dest not in routes
                        or supplied != [auth]
                        or self.closed
                    ):
                        writer.write(
                            b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"
                        )
                        return
                    self.check()
                    writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                    routes[dest](reader, writer)
                    writer = None
            except (
                TimeoutError,
                ValueError,
                OSError,
                asyncio.IncompleteReadError,
                asyncio.LimitOverrunError,
            ):
                pass
            finally:
                self.pending.discard(task)
                if writer is not None:
                    writer.close()

        port = await self.listen(connect)
        proxy = f"http://curio:{key}@127.0.0.1:{port}"
        for name in ("http_proxy", "https_proxy", "HTTPS_PROXY", "HTTP_PROXY"):
            env[name] = proxy
        env["no_proxy"] = env["NO_PROXY"] = "localhost,127.0.0.1"

    def stage(self, plan):
        env = processes.environment(self.home)
        env["XDG_DATA_HOME"] = str(self.paths.data)
        Path(self.paths.data).mkdir(parents=True, exist_ok=True)
        for name, data in plan.files.items():
            path = private(self.home, name)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with os.fdopen(
                os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as dst:
                dst.write(data)
        for name in (*plan.outputs, *plan.volatile):
            private(self.home, name)
        if plan.node_store:
            private(self.home, plan.node_store).mkdir(
                mode=0o700, parents=True, exist_ok=True
            )
        self.outputs, self.volatile = plan.outputs, plan.volatile
        require(plan.command[0] in plan.mounts, FAILURE, 503)
        command = [resolve(arg, plan.mounts) for arg in plan.command]
        for key, value in plan.env.items():
            env[key] = resolve(value, plan.mounts)
        env["PATH"] = os.pathsep.join([str(Path(command[0]).parent), env["PATH"]])
        work = Path(self.paths.work)
        if plan.work:
            import answer_files

            workspace = answer_files.current.get()
            require(
                workspace
                and workspace.work == plan.work
                and workspace.private
                and plan.work.is_dir()
                and not is_link(plan.work),
                FAILURE,
                503,
            )
            work = plan.work
        elif work.is_relative_to(self.root):
            work.mkdir(mode=0o700)
        return command, env, work

    async def start(self, plan: Image, bindings, group):
        self.check()
        scratch.initialize(self.root)
        self.stack.push_async_callback(file_io, scratch.remove, self.root)
        command, env, work = await file_io(self.stage, plan)
        await self.services(bindings, env)
        for name, endpoint in (("READER", plan.reader), ("TOOL", plan.operations)):
            if not endpoint:
                continue
            if os.name == "nt":
                from ..windows.channel import binding

                env[f"CURIO_{name}_PORT"] = str(
                    await self.listen(binding(endpoint).receive)
                )
            else:
                require(endpoint.is_socket() and not is_link(endpoint), FAILURE, 503)
                (self.root / name.lower()).symlink_to(endpoint)
        self.check()

        async def register():
            child = await processes.spawn(command, env=env, cwd=work, merge=plan.merge_stderr)
            self.child = child
            return child

        proc = await finish_io(asyncio.create_task(register()))
        self.check()
        return proc

    async def manager(self, port, method, path, headers, body):
        self.check()
        require(
            self.child
            and self.child.returncode is None
            and 1024 <= port <= 65535
            and path.startswith("/")
            and method in ("GET", "POST"),
            FAILURE,
            503,
        )
        async with (
            httpx.AsyncClient(trust_env=False, timeout=12) as client,
            client.stream(
                method, f"http://127.0.0.1:{port}" + path, headers=headers, content=body
            ) as response,
        ):
            out = bytearray()
            async for block in response.aiter_bytes():
                out.extend(block)
                require(len(out) <= 2 * 1024**2, FAILURE, 503)
            self.check()
            return response.status_code, bytes(out)

    async def read_files(self):
        return await file_io(read_outputs, self.home, self.outputs, False)

    async def collect(self):
        require(self.child is not None, FAILURE, 503)
        assert self.child is not None
        await self.child.wait()
        return await file_io(
            read_outputs, self.home, self.volatile or self.outputs, bool(self.volatile)
        )

    def kill(self):
        self.closed = True
        for server in self.servers:
            server.close()
        for task in tuple(self.pending):
            task.cancel()
        if self.child:
            processes.kill(self.child)

    async def close(self):
        self.kill()
        try:
            if self.child:
                await processes.reap(self.child)
            if self.pending:
                await asyncio.gather(*self.pending, return_exceptions=True)
            # On Windows a reset can interrupt Proactor's socket shutdown after
            # connection_lost but before the Server count drops. Wait for the
            # actual streams, not that potentially stale count. kill() has
            # already closed all listeners and revoked admission.
            writers = tuple(self.writers)
            for writer in writers:
                if not writer.is_closing():
                    writer.transport.abort()
            if writers:
                # A reset during start_tls can strand the original protocol's
                # close waiter. All Windows transports are already closing or
                # aborted. Bound only this acknowledgement, never the Job reap.
                try:
                    async with asyncio.timeout(1):
                        await asyncio.gather(
                            *(writer.wait_closed() for writer in writers),
                            return_exceptions=True,
                        )
                except TimeoutError:
                    for writer in writers:
                        writer.transport.abort()
        finally:
            await self.stack.aclose()
