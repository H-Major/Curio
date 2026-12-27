"""Host-native execution shared by personal workspaces and acceptance workers."""

from __future__ import annotations

import asyncio
import os
import platform
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import answer_files
from db import file_io, finish_io, require

from .. import guest_target, public_web
from ..catalog import BUILDS
from ..contract import FAILURE, Layout, Target
from . import processes, reader, scratch
from .session import Session

HERE = Path(__file__).resolve().parent.parent


def new_target(machine):
    root = scratch.path("run")
    home = root / "home"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    exchange = None
    if os.name == "nt":
        from ..windows.channel import request

        exchange = request
    operations = (sys.executable, "-IB", str(HERE / "agent_mcp.py"), str(root / "tool"))
    workspace = answer_files.current.get()
    work = (
        workspace.work
        if workspace
        and workspace.base
        and workspace.private
        and hasattr(workspace, "work")
        else root / "work"
    )
    return Target(
        platform.system(),
        BUILDS[machine].package,
        Layout(
            home=home,
            data=home / ".local/share",
            work=str(work),
            binaries=root / "bin",
            packages=root / "packages",
            reader=(
                sys.executable,
                str(HERE.parents[1] / "reader_mcp.py"),
                str(root / "reader"),
            ),
            operations=operations,
            inputs="the JSON file named by CURIO_INPUTS",
            attachments=Path("../inputs"),
            outputs=Path("outputs"),
            install="python -m pip install",
            command_work=".",
            suffix=".exe" if os.name == "nt" else "",
            service_port=port,
        ),
        acp_exchange=exchange,
    )


@asynccontextmanager
async def web_port(receive):
    async with await asyncio.start_server(receive, "127.0.0.1", 0) as server:
        yield server.sockets[0].getsockname()[1]


@asynccontextmanager
async def group():
    # The group is shared by child turns. Each process owns its own process
    # group / Windows Job and is also reaped immediately when its call ends.
    processes_in_turn = set()
    try:
        yield processes_in_turn
    finally:
        for child in list(processes_in_turn):
            processes.kill(child)


@asynccontextmanager
async def compute(language, inputs, group, check):
    require(group is not None and language in ("shell", "python"), FAILURE, 503)
    check()
    workspace = answer_files.current.get()
    assert group is not None
    if workspace and not (workspace.base and workspace.private):
        workspace = None
    if workspace:
        await workspace.stage_inputs()
    root = scratch.path("compute")
    scratch.initialize(root)
    try:
        src = root / "inputs.json"
        src.write_bytes(inputs)
        src.chmod(0o400)
        env = processes.environment(root)
        env["CURIO_INPUTS"] = str(src)
        if workspace:
            env["PIP_TARGET"] = env["PYTHONPATH"] = str(workspace.packages)
            # uv environments need not include pip. Use the wheel bundled
            # with the same interpreter, without seeding the service venv.
            import ensurepip

            wheel = next(
                Path(ensurepip.__file__).with_name("_bundled").glob("pip-*.whl"), None
            )
            if wheel:
                env["PYTHONPATH"] += os.pathsep + str(wheel)
            env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
            env["PATH"] = str(workspace.packages / "bin") + os.pathsep + env["PATH"]
        if language == "python":
            cmd = [sys.executable, "-B", "-X", "utf8", "-"]
        elif os.name == "nt":
            # Windows PowerShell reads -Command - one line at a time in the
            # console code page. Consume the entire UTF-8 request at EOF.
            cmd = [
                str(
                    Path(os.environ["SYSTEMROOT"])
                    / "System32/WindowsPowerShell/v1.0/powershell.exe"
                ),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    "[Console]::InputEncoding = [Console]::OutputEncoding = "
                    "[Text.UTF8Encoding]::new($false); "
                    "$ErrorActionPreference = 'Stop'; "
                    "Set-Location -LiteralPath ([Environment]::CurrentDirectory); "
                    "& ([scriptblock]::Create([Console]::In.ReadToEnd()))"
                ),
            ]
        else:
            cmd = ["/bin/sh", "-s"]
        async with public_web.bridge(check, web_port) as port:
            if workspace:
                for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                    env[key] = f"http://127.0.0.1:{port}"
            check()
            child = await processes.spawn(
                cmd,
                env=env,
                cwd=workspace.work if workspace else root,
                limited=True,
                merge=True,
            )
            group.add(child)
            try:
                check()
                yield child
            finally:
                group.discard(child)
                await finish_io(asyncio.create_task(processes.reap(child)))
    finally:
        await file_io(scratch.remove, root)


class NativePlatform:
    def __init__(self, host, supervisor, listen):
        self.host = host
        self.supervisor = supervisor
        self._listen = listen
        self.reader = reader

    @property
    def target(self):
        active = guest_target.get()
        if active is None:
            machine = self.machine()
            require(machine is not None, FAILURE, 503)
            active = new_target(machine)
            guest_target.set(active)
        return active

    def operations(self, receive):
        return self._listen(receive)

    def machine(self):
        return self.host.machine()

    def installed(self):
        return bool(self.machine() and self.host.installed())

    def trusted_file(self, path):
        return self.host.trusted_file(path)

    def load_identity(self, context, pem):
        self.host.load_identity(context, pem)

    def sweep(self):
        self.host.sweep()
        scratch.sweep()

    def new_session(self, check, abort, limit):
        return Session(self.target, check, limit)

    groups_available = installed
    group = staticmethod(group)
    compute = staticmethod(compute)

    def languages(self):
        return ["python", "shell"] if self.installed() else []

    def limit_exit(self, status):
        return self.host.limit_exit(status)
