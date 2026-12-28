"""Native POSIX jobs (Linux, WSL and macOS). Keep worker.py at its deployed sudo allowlist path."""

import asyncio
import json
import os
import signal
import struct
import sys
import tempfile
from contextlib import asynccontextmanager, nullcontext, suppress
from contextvars import Context
from pathlib import Path

from db import Fault, require

from . import worker
from .host import environment


def identity():
    return os.getuid()


def delegated_account():
    account = os.getenv("CURIO_DEVELOPMENT_USER")
    if account:
        # Optional delegation is arranged by the deployer. Never ask the web user
        # for an OS password or execute as root.
        import pwd

        try:
            user = pwd.getpwnam(account)
        except KeyError:
            raise Fault("DEVELOPMENT_ACCOUNT", 503) from None
        require(user.pw_uid > 0, "DEVELOPMENT_ACCOUNT", 503)
        if user.pw_uid != os.getuid():
            # setfacl and the installed sudo rule only exist on supported Linux hosts.
            require(sys.platform == "linux", "DEVELOPMENT_ACCOUNT", 503)
            return user.pw_uid
    return None


def launcher():
    if uid := delegated_account():
        return [
            "/usr/bin/sudo",
            "-n",
            "-H",
            "-u",
            f"#{uid}",
            "--",
            "/usr/bin/python3",
            "-I",
            str(Path(worker.__file__).resolve()),
        ]
    return [sys.executable, "-I", worker.__file__]


async def share_profile(root, env, account):
    # sudo can strip the selected provider settings. Pass only the plugin's
    # overrides via the private run directory, never in the command line.
    path = Path(root) / ".launch.json"
    path.write_text(json.dumps(env))
    await grant_access(root, account)
    return str(path)


async def grant_access(root, account, *, writable=True):
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/setfacl",
            "-R",
            "-P",
            "-m",
            f"u:{account}:rwX" if writable else f"u:{account}:rX",
            str(root),
            stderr=asyncio.subprocess.DEVNULL,
        )
        require(await proc.wait() == 0, "DEVELOPMENT_ACCOUNT", 503)
    except OSError:
        raise Fault("DEVELOPMENT_ACCOUNT", 503) from None


async def spawn(*, directory=None, command=None, terminal=None, env=None, profile=None):
    args = launcher()
    if directory:
        args.append(json.dumps((directory, command, terminal is not None, profile)))
    pipe = asyncio.subprocess.PIPE
    try:
        return await asyncio.create_subprocess_exec(
            *args,
            start_new_session=True,
            stdin=terminal if terminal is not None else pipe,
            stdout=terminal if terminal is not None else pipe,
            stderr=terminal if terminal is not None else asyncio.subprocess.DEVNULL,
            env=env if env is not None else environment(),
            limit=16 * 1024**2,
        )
    except OSError:
        raise Fault("DEVELOPMENT_ACCOUNT", 503) from None


async def terminate(proc):
    if proc.stdin:
        proc.stdin.close()
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), 1.5)
        except TimeoutError:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()


@asynccontextmanager
async def attachments(broker, token, check):
    check()
    config = broker.mcp_server_config(token)
    require(config, "FILE_READER_UNAVAILABLE", 422)
    yield config


@asynccontextmanager
async def background(root, handle, delegated):
    # Darwin's per-user temp directory can exhaust the Unix socket path limit.
    # Keep Linux delegation in the run directory with its existing ACLs.
    folder = (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="curio-jobs-")
        if sys.platform == "darwin"
        else nullcontext(root)
    )
    with folder as private:
        endpoint = str(Path(private) / "jobs.sock")
        async with await asyncio.start_unix_server(handle, endpoint):
            yield {
                "name": "curio-jobs",
                "command": "/usr/bin/python3" if delegated else sys.executable,
                "args": [str(Path(__file__).with_name("linux_jobs.py"))],
                "env": [{"name": "CURIO_TASK_SOCKET", "value": endpoint}],
            }


class Pty:
    def __init__(self, fd, proc, output):
        self.fd = fd
        self.proc = proc
        self.output = output
        self.loop = asyncio.get_running_loop()
        self.closed = False
        Context().run(self.loop.add_reader, fd, self.receive)

    def receive(self):
        try:
            raw = os.read(self.fd, 65536)
        except BlockingIOError:
            return False
        except OSError:
            raw = b""
        if not raw:
            self.loop.remove_reader(self.fd)
            return False
        self.output(raw)
        return True

    async def wait(self):
        try:
            status = await self.proc.wait()
            while self.receive():
                pass
            return status
        finally:
            self.closed = True
            self.loop.remove_reader(self.fd)
            os.close(self.fd)

    async def send(self, data, cols, rows):
        if cols and rows and not self.closed:
            resize(self.fd, cols, rows)
        while data:
            require(not self.closed, "TERMINAL_EXITED")
            try:
                data = data[os.write(self.fd, data) :]
            except BlockingIOError:
                await asyncio.sleep(0.01)
            except OSError:
                raise Fault("TERMINAL_EXITED") from None

    async def stop(self):
        if not self.closed:
            with suppress(OSError):
                foreground = os.tcgetpgrp(self.fd)
                if foreground > 0 and os.getsid(foreground) == self.proc.pid:
                    os.killpg(foreground, signal.SIGHUP)
            await terminate(self.proc)


def resize(fd, cols, rows):
    import fcntl
    import termios

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


async def terminal(directory, command, cols, rows, output):
    require(hasattr(os, "openpty"), "DEVELOPMENT_PLATFORM", 503)
    fd, slave = os.openpty()
    try:
        os.set_blocking(fd, False)
        resize(fd, cols, rows)
        shell = "/bin/zsh" if sys.platform == "darwin" else "/bin/bash"
        argv = [shell, "-lc", command] if command else []
        proc = await spawn(directory=directory, command=argv, terminal=slave)
        try:
            return Pty(fd, proc, output)
        except BaseException:
            await terminate(proc)
            raise
    except BaseException:
        os.close(fd)
        raise
    finally:
        os.close(slave)
