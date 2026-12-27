"""Administrator-only native jobs. Never substitute the server user for a delegate."""

import asyncio
import json
import os
import secrets
import struct
import sys
from contextlib import asynccontextmanager, suppress
from importlib import import_module
from pathlib import Path

from db import Fault, require

from .host import environment

_jobs = {}


def identity():
    from windows_files import current_sid

    return current_sid()


def delegated_account():
    account = os.getenv("CURIO_DEVELOPMENT_USER")
    if account:
        # A web request cannot provision a logon token. The configured user
        # must already be running this instance under that system identity.
        security = import_module("win32security")
        try:
            sid = security.LookupAccountName(None, account)[0]
        except import_module("pywintypes").error:
            raise Fault("DEVELOPMENT_ACCOUNT", 503) from None
        require(
            security.ConvertSidToStringSid(sid) == identity(),
            "DEVELOPMENT_ACCOUNT",
            503,
        )


async def grant_access(root, account, *, writable=True):
    raise Fault("DEVELOPMENT_ACCOUNT", 503)


async def share_profile(root, env, account):
    raise Fault("DEVELOPMENT_ACCOUNT", 503)


def attach(pid):
    jobs = import_module("win32job")
    api = import_module("win32api")
    job = jobs.CreateJobObject(None, "")
    try:
        kind = jobs.JobObjectExtendedLimitInformation
        data = jobs.QueryInformationJobObject(job, kind)
        data["BasicLimitInformation"]["LimitFlags"] = (
            jobs.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        jobs.SetInformationJobObject(job, kind, data)
        process = api.OpenProcess(0x101, False, pid)
        try:
            jobs.AssignProcessToJobObject(job, process)
        finally:
            process.Close()
        return job
    except BaseException:
        job.Close()
        raise


async def spawn(
    *, directory=None, command=None, env=None, profile=None, size=None, personal=False
):
    if not personal:
        delegated_account()
    require(not profile, "DEVELOPMENT_ACCOUNT", 503)
    child = None
    try:
        # Bypass the venv redirector to bind the actual interpreter to its job.
        # Do not release the worker until the job owns it. Keep command data
        # off the command line, and leave stdin untouched for subsequent ACP.
        child = await asyncio.create_subprocess_exec(
            getattr(sys, "_base_executable", sys.executable),
            "-IB",
            "-X",
            "utf8",
            str(Path(__file__).with_name("windows_worker.py")),
            env=(environment() if env is None else env)
            | {"__PYVENV_LAUNCHER__": sys.executable},
            stdin=-1,
            stdout=-1,
            stderr=-3,
            creationflags=0x08000000,
            limit=16 * 1024**2,
        )
        _jobs[child] = attach(child.pid)
        assert child.stdin and child.stdout
        child.stdin.write(json.dumps([directory, command, size]).encode() + b"\n")
        async with asyncio.timeout(20):
            await child.stdin.drain()
            status = await child.stdout.readexactly(1)
            require(status != b"D", "DIRECTORY_CHANGED")
            require(status == b"+", "DEVELOPMENT_UNAVAILABLE", 503)
        return child
    except BaseException as exc:
        if child:
            await terminate(child)
        if isinstance(
            exc, (OSError, EOFError, ValueError, import_module("pywintypes").error)
        ):
            raise Fault("DEVELOPMENT_UNAVAILABLE", 503) from None
        raise


async def terminate(proc):
    job = _jobs.pop(proc, None)
    if job:
        job.Close()
    elif proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
    if proc.stdin:
        proc.stdin.close()
    await proc.wait()


class Console:
    def __init__(self, proc, output):
        self.proc = proc
        self.output = output

    async def wait(self):
        try:
            assert self.proc.stdout
            while chunk := await self.proc.stdout.read(65536):
                self.output(chunk)
            return await self.proc.wait()
        finally:
            await terminate(self.proc)

    async def send(self, data, cols, rows):
        writer = self.proc.stdin
        require(writer and not writer.is_closing(), "TERMINAL_EXITED")
        try:
            writer.write(struct.pack("<HHI", cols or 0, rows or 0, len(data)) + data)
            await writer.drain()
        except OSError:
            raise Fault("TERMINAL_EXITED") from None

    async def stop(self):
        await terminate(self.proc)


async def terminal(directory, command, cols, rows, output):
    proc = await spawn(directory=directory, command=command, size=(cols, rows))
    return Console(proc, output)


@asynccontextmanager
async def loopback(handle):
    clients = set()

    async def accept(reader, writer):
        task = asyncio.current_task()
        clients.add(task)
        try:
            await handle(reader, writer)
        except (Fault, OSError, EOFError, ValueError):
            pass
        finally:
            clients.discard(task)
            writer.close()

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    async with server:
        try:
            yield server.sockets[0].getsockname()[1]
        finally:
            server.close()
            for task in clients:
                task.cancel()
            await asyncio.gather(*clients, return_exceptions=True)


@asynccontextmanager
async def attachments(broker, token, check):
    # The opaque reader endpoint is local to Curio. Never hand the native
    # agent the actual broker grant or make the whole broker a TCP service.
    from isolation.platforms.windows.channel import request

    check()
    config = broker.mcp_server_config(token)
    endpoint = broker.sock_path
    require(config and endpoint, "FILE_READER_UNAVAILABLE", 422)
    key = secrets.token_hex(32)

    async def read(reader, writer):
        async with asyncio.timeout(5):
            msg = json.loads(await reader.readline())
        if not isinstance(msg, dict) or not isinstance(msg.get("token"), str):
            return
        if not secrets.compare_digest(msg["token"].encode(), key.encode()):
            return
        check()
        body = json.dumps({"token": token, "arguments": msg.get("arguments")})
        result = await request(endpoint, body.encode())
        check()
        writer.write(result)
        await writer.drain()

    async with loopback(read) as port:
        yield {
            **config,
            "args": ["-I", "-X", "utf8", *config["args"]],
            "env": [
                {"name": "SystemRoot", "value": os.environ["SystemRoot"]},
                {"name": "CURIO_READER_PORT", "value": str(port)},
                {"name": "CURIO_READER_TOKEN", "value": key},
            ],
        }


@asynccontextmanager
async def background(root, handle, delegated):
    require(not delegated, "DEVELOPMENT_ACCOUNT", 503)
    token = secrets.token_hex(32)

    async def job(reader, writer):
        async with asyncio.timeout(3):
            header = await reader.readexactly(64)
        if secrets.compare_digest(header, token.encode()):
            await handle(reader, writer)

    async with loopback(job) as port:
        yield {
            "name": "curio-jobs",
            "command": sys.executable,
            "args": [
                "-I",
                "-X",
                "utf8",
                str(Path(__file__).with_name("linux_jobs.py")),
            ],
            "env": [
                {"name": "SystemRoot", "value": os.environ["SystemRoot"]},
                {"name": "CURIO_TASK_PORT", "value": str(port)},
                {"name": "CURIO_TASK_GRANT", "value": token},
            ],
        }
