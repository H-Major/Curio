"""Execution boundary shared by version checks, management and long-lived ACP."""

import asyncio
import os
import select
import signal
from contextlib import suppress

from db import require

from .policy import LaunchFailure


async def stop(proc):
    if proc is None:
        return
    if proc.stdin:
        proc.stdin.close()
    if proc.returncode is None:
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except TimeoutError:
            with suppress(ProcessLookupError):
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            await proc.wait()


def _info(fd: int) -> bytes | None:
    if not select.select([fd], [], [], 6)[0]:
        return None
    return os.read(fd, 4096)


async def launch(command, env, cwd, *, bubblewrap=False):
    """Only loss of bwrap before it creates a child permits a recheck.

    --info-fd is private to bwrap. It writes the child PID before letting the
    sandbox proceed. After that point neither exit codes nor stderr can prove
    that the selected program did not execute.
    """
    opts = {}
    read = write = -1
    if bubblewrap:
        read, write = os.pipe()
        opts["pass_fds"] = (write,)
        command = [command[0], "--info-fd", str(write), *command[1:]]
    proc = None
    try:
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                env=env,
                cwd=cwd,
                stdin=-1,
                stdout=-1,
                stderr=asyncio.subprocess.DEVNULL,
                limit=2**24,
                start_new_session=os.name == "posix",
                **opts,
            )
        except (FileNotFoundError, PermissionError) as exc:
            if bubblewrap and cwd.is_dir() and not os.access(command[0], os.X_OK):
                raise LaunchFailure() from exc
            raise
        finally:
            if bubblewrap:
                os.close(write)
        if bubblewrap:
            info = await asyncio.to_thread(_info, read)
            if info == b"" and await asyncio.wait_for(proc.wait(), 3) == 1:
                raise LaunchFailure()
            require(info and b'"child-pid"' in info, "SANDBOX_CHECK_FAILED", 503)
        return proc
    except BaseException:
        await stop(proc)
        raise
    finally:
        if bubblewrap:
            os.close(read)
