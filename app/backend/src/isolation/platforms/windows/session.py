"""Account process, with a separate private AppContainer per invocation."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
from contextlib import ExitStack, suppress
from pathlib import Path

import answer_files
from db import Fault, finish_io, require
from sandbox import windows_host
from windows_files import checked, io_path, open_regular, pinned

from ..contract import FAILURE, Image
from . import channel, host

# PowerShell can fall back to an unrelated drive if the container cannot stat
# the drive root. Mount only its actual working directory in this runspace.
SHELL = r"""
[Console]::InputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
New-PSDrive -PSProvider FileSystem -Name Curio -Root ([Environment]::CurrentDirectory) | Out-Null
Set-Location -LiteralPath 'Curio:\'
& ([scriptblock]::Create([Console]::In.ReadToEnd()))
"""


def copy(source, target):
    target = io_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(open_regular(source), "rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)


def private(root, name):
    path = Path(name)
    checked(path)
    require(path.is_relative_to(root) and path != root, FAILURE, 503)
    return path


def read_outputs(home, names, volatile):
    result = {}
    remaining = 1792 * 1024
    for name in names:
        try:
            with os.fdopen(open_regular(private(home, name)), "rb") as fh:
                limit = remaining if volatile else min(remaining, 512 * 1024)
                value = fh.read(limit + 1)
        except FileNotFoundError:
            continue
        require(len(value) <= limit, FAILURE, 503)
        result[name] = value
        remaining -= len(value)
    return result


class Session:
    def __init__(self, check, abort, limit, *, target=None):
        self.paths = (target or host.target()).paths
        self.home = Path(self.paths.home)
        self.root = self.home.parent
        self.check, self.abort, self.limit = check, abort, limit
        self.child: asyncio.subprocess.Process | None = None
        self.bindings = []
        self.connections = {}
        self.pipes = []
        self.handles = ExitStack()
        self.events = None
        self.pumps = set()
        self.response = None
        self.done = self.created = False
        self.control = self.job = self.sender = None
        self.ready = asyncio.get_running_loop().create_future()
        self.outputs = self.volatile = ()
        self.workspace = None
        self.computation: tuple[str, bytes] | None = None

    def node_profile(self, plan: Image):
        """Only the declared store, staged modules and active MCP commands."""
        if not plan.node_store:
            return None
        store = private(self.home, plan.node_store)
        require(store.parent != self.home and store.parent.is_dir(), FAILURE, 503)
        modules = [
            name
            for name in plan.files
            if Path(name).parent == self.home and Path(name).suffix == ".mjs"
        ]
        commands = []
        if plan.reader:
            commands.append(self.paths.reader[:2])
        if plan.operations:
            commands.append(self.paths.operations)
        # Stop package manifest discovery at the private module directory.
        with (self.home / "package.json").open("xb") as manifest:
            manifest.write(b'{"private":true,"type":"module"}')
        copy(host.HERE / "node-profile.cjs", self.root / "node-profile.cjs")
        return {"store": str(store), "modules": modules, "commands": commands}

    def stage(self, plan, routes):
        # Process validated the declaration before attaching platform TLS
        # variables. Rechecking the plugin-only allowlist here rejects trusted CAs.
        checked(self.root)
        host.create(self.root)
        self.created = True
        self.home.mkdir()
        (self.root / "work").mkdir()
        # The guest never sees an installation directory. Stage reviewed bytes only.
        if not windows_host.verify_host():
            raise Fault(FAILURE, 503)
        from .runtime import python

        interpreter = python(
            self.root,
            office=bool(self.computation and self.workspace),
            packages=self.workspace.packages
            if self.workspace and self.computation
            else None,
        )
        copy(host.HERE / "guest.py", self.root / "guest.py")
        for key, src in plan.mounts.items():
            dest = private(self.root, key)
            require(
                dest.is_relative_to(self.paths.binaries)
                or dest.is_relative_to(self.paths.packages),
                FAILURE,
                503,
            )
            if src.is_dir():
                from account_programs.inventory import npm_files

                for relative, _ in npm_files(src, snapshot=True):
                    copy(src / relative, dest / relative)
            else:
                copy(src, dest)
        command = list(plan.command)
        if self.computation:
            language, inputs = self.computation
            require(not plan.files and not plan.env and not plan.mounts, FAILURE, 503)
            (self.root / "parsed.json").write_bytes(inputs)
            if language == "python":
                command = [str(interpreter), "-IB", "-X", "utf8", "-"]
            else:
                require(language == "shell", FAILURE, 503)
                command = [
                    str(
                        windows_host.system() / "WindowsPowerShell/v1.0/powershell.exe"
                    ),
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    SHELL,
                ]
        else:
            require(command[0] in plan.mounts, FAILURE, 503)
        for name, value in plan.files.items():
            file = private(self.home, name)
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("xb") as stream:
                stream.write(value)
        self.outputs, self.volatile = plan.outputs, plan.volatile
        if plan.reader or plan.operations:
            from .runtime import tools

            tools(self.root)
        work = self.paths.work
        if plan.work:
            workspace = answer_files.current.get()
            require(
                workspace
                and workspace.private
                and workspace.base
                and workspace.work == plan.work == workspace.base / "work"
                and workspace.out == workspace.work / "outputs"
                and workspace.inputs == workspace.base / "inputs"
                and workspace.packages == workspace.base / "packages"
                and (self.computation or (plan.operations and not plan.outputs)),
                FAILURE,
                503,
            )
            # Prevent an earlier command replacing an ACL grant target with
            # a junction between verification and the launcher's icacls call.
            assert workspace
            folders = [workspace.work, workspace.out]
            if self.computation:
                folders.extend([workspace.inputs, workspace.packages])
            for folder in folders:
                self.handles.enter_context(pinned(folder, directory=True))
            self.workspace = workspace
            work = str(plan.work)
        profile = self.node_profile(plan)
        paired = None
        if command[0] == self.paths.binary("node") and plan.cli in plan.mounts:
            # A JS adapter spawns its paired CLI with redirected standard streams.
            # Keep both processes in the same restricted session and Job.
            preload = self.root / "stdio.cjs"
            command[1:1] = ["--require", str(preload)]
            paired = plan.cli
        if paired or profile:
            copy(host.HERE / "stdio.cjs", self.root / "stdio.cjs")
        (self.root / "plan.json").write_text(
            json.dumps(
                {
                    "command": command,
                    "paired": paired,
                    "nodeProfile": profile,
                    "work": work,
                    "routes": routes,
                    "merge": bool(self.computation),
                }
            ),
            encoding="utf-8",
        )
        env = windows_host.environment(self.home)
        env.update(
            PATH=str(self.paths.binaries) + os.pathsep + str(interpreter.parent),
            XDG_DATA_HOME=str(self.paths.data),
            XDG_CONFIG_HOME=str(self.home / "config"),
            XDG_CACHE_HOME=str(self.home / "cache"),
            NODE_OPTIONS="--preserve-symlinks --preserve-symlinks-main",
        )
        if self.computation:
            env["CURIO_INPUTS"] = str(self.root / "parsed.json")
        if self.computation and self.workspace:
            # AppContainer redirects TEMP below a long package profile. Python
            # checks TMPDIR first, so keep wheel staging inside this short run.
            temp = self.home / "tmp"
            temp.mkdir()
            env["TMPDIR"] = str(temp)
            env["PIP_TARGET"] = str(self.workspace.packages)
        env.update(plan.env)
        if profile:
            # Packaged Node materializes native modules below a content digest.
            # LoadLibrary needs the long-path spelling for deep private homes.
            env["PKG_NATIVE_CACHE_PATH"] = "\\\\?\\" + str(self.home / ".cache")
            # Embedded Node takes application arguments on the command line.
            hook = (self.root / "node-profile.cjs").as_posix()
            env["NODE_OPTIONS"] += f' --require "{hook}"'
        require(
            all("=" not in k and "\0" not in k + v for k, v in env.items()),
            FAILURE,
            503,
        )
        return interpreter, env

    async def start(self, plan: Image, bindings, group):
        self.bindings = list(bindings)
        routes = [{"site": b.hostname, "port": b.port} for b in bindings]
        for endpoint, variable in (
            (plan.reader, "CURIO_READER_PORT"),
            (plan.operations, "CURIO_TOOL_PORT"),
        ):
            if endpoint:
                self.bindings.append(channel.binding(endpoint))
                routes.append({"port": 0, "variable": variable})
        if self.computation and plan.work:
            self.workspace = answer_files.current.get()
            routes[0]["variable"] = "web"
        self.check()
        interpreter, env = await finish_io(
            asyncio.create_task(asyncio.to_thread(self.stage, plan, routes))
        )
        self.check()
        if group is None:
            self.job = group = host.Job()

        async def create():
            self.child = await windows_host.spawn(
                interpreter,
                [
                    "-IB",
                    "-X",
                    "utf8",
                    str(self.root / "guest.py"),
                    str(self.root / "plan.json"),
                ],
                env,
                self.root,
                None,
                job=group,
                workspace=self.workspace,
                compute=bool(self.computation),
            )

        await finish_io(asyncio.create_task(create()))
        assert self.child and self.child.stdin and self.child.stdout
        self.check()
        self.sender = self.child.stdin
        self.events = events = self.child.stdout
        # The drivers get only the CLI stream. The relay protocol stays private.
        # stdin EOF must not close the output channel (Process.output/communicate).
        (_, self.child.stdin), (source, inbox) = await channel.pair()
        self.pipes.append(inbox)
        (self.child.stdout, outbox), (_, dest) = await channel.pair()
        self.pipes.append(outbox)
        self.connections[0] = dest
        self.watch(self.pipe(0, source))
        self.control = asyncio.create_task(self.receive(events))
        require(await asyncio.wait_for(self.ready, 10), FAILURE, 503)
        self.check()
        return self.child

    def watch(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.pumps.add(task)
        task.add_done_callback(self.pumps.discard)

    async def send(self, **values):
        self.check()
        assert self.sender
        self.sender.write(json.dumps(values, separators=(",", ":")).encode() + b"\n")
        await self.sender.drain()

    async def pipe(self, key, reader):
        try:
            while data := await reader.read(65536):
                await self.send(id=key, data=base64.b64encode(data).decode())
            await self.send(id=key, end=True)
        except (OSError, Fault, RuntimeError):
            if not self.done:
                self.abort()

    async def receive(self, events):
        try:
            while raw := await events.readline():
                self.check()
                require(len(raw) <= 3 * 1024**2, FAILURE, 503)
                msg = json.loads(raw)
                if msg.get("ready") is True and not self.ready.done():
                    self.ready.set_result(True)
                elif msg.get("exit") is True:
                    return
                elif "status" in msg and self.response and not self.response.done():
                    self.response.set_result(msg)
                elif "open" in msg:
                    index, key = msg["open"], msg["id"]
                    require(
                        type(index) is int
                        and 0 <= index < len(self.bindings)
                        and type(key) is int
                        and key > 0
                        and key not in self.connections
                        and len(self.connections) <= 32,
                        FAILURE,
                        503,
                    )
                    service, (reader, writer) = await channel.pair()
                    self.connections[key] = writer
                    self.bindings[index].receive(*service)
                    self.watch(self.pipe(key, reader))
                elif msg.get("end") and msg["id"] > 0:
                    self.connections.pop(msg["id"]).close()
                else:
                    stream = self.connections[msg["id"]]
                    stream.write(base64.b64decode(msg["data"], validate=True))
                    await stream.drain()
            if not self.done:
                self.abort()
        except Exception:  # noqa: BLE001 - never expose untrusted frames
            self.abort()
        finally:
            if not self.ready.done():
                self.ready.set_result(False)
            if self.response and not self.response.done():
                self.response.set_result(None)
            for stream in self.connections.values():
                stream.close()

    async def manager(self, port, method, path, headers, body):
        require(
            type(port) is int and 1024 <= port <= 65535 and path.startswith("/"),
            FAILURE,
            503,
        )
        self.response = asyncio.get_running_loop().create_future()
        await self.send(
            manager={
                "port": port,
                "method": method,
                "path": path,
                "headers": headers,
                "body": body,
            }
        )
        result = await self.response
        require(result and result["status"], FAILURE, 503)
        data = base64.b64decode(result["body"], validate=True)
        require(len(data) <= 2 * 1024**2, FAILURE, 503)
        return result["status"], data

    async def read_files(self):
        self.check()
        return await asyncio.to_thread(read_outputs, self.home, self.outputs, False)

    async def collect(self):
        require(self.child is not None, FAILURE, 503)
        assert self.child
        require(await self.child.wait() == 0, FAILURE, 503)
        return await asyncio.to_thread(
            read_outputs, self.home, self.volatile or self.outputs, bool(self.volatile)
        )

    def kill(self):
        self.done = True
        if self.child and self.child.returncode is None:
            with suppress(ProcessLookupError):
                self.child.kill()

    async def close(self):
        self.kill()
        tasks = [*self.pumps]
        if self.control:
            tasks.append(self.control)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.sender:
            self.sender.close()
        for stream in self.pipes:
            stream.close()
        for stream in self.connections.values():
            stream.close()
        if self.child:
            if self.child.stdin:
                self.child.stdin.close()
            # A paused subprocess transport cannot finish until its unread
            # output has drained. Discard it only after stopping the relay.
            if self.events:
                with suppress(OSError):
                    while await self.events.read(65536):
                        pass
            await self.child.wait()
        self.handles.close()
        if self.job:
            self.job.close()
        if self.created:
            # Windows can signal wrapper exit before the last job child has
            # released an image section. Retry cleanup only, never execution.
            for delay in (0, 0.05, 0.15, 0.3, 0.6, 1):
                if delay:
                    await asyncio.sleep(delay)
                try:
                    await asyncio.to_thread(host.discard, self.root)
                    break
                except PermissionError:
                    if delay == 1:
                        raise
            self.created = False
