"""Deployment-side jobs. No request can pick the system account or the launcher."""

import asyncio
import json
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path

from db import Fault, require

from . import worker


def environment():
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("CURIO_")
        and k not in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV")
    }


def delegated_uid():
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
            return user.pw_uid
    return None


def launcher():
    if uid := delegated_uid():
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


async def share_profile(root, env, uid):
    # sudo can strip the selected provider settings. Pass only the plugin's
    # overrides via the private run directory, never in the command line.
    path = Path(root) / ".launch.json"
    path.write_text(json.dumps(env))
    await grant_access(root, uid)
    return str(path)


async def grant_access(root, uid, *, writable=True):
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/setfacl",
            "-R",
            "-P",
            "-m",
            f"u:{uid}:rwX" if writable else f"u:{uid}:rX",
            str(root),
            stderr=asyncio.subprocess.DEVNULL,
        )
        require(await proc.wait() == 0, "DEVELOPMENT_ACCOUNT", 503)
    except OSError:
        raise Fault("DEVELOPMENT_ACCOUNT", 503) from None


async def spawn(*, directory=None, command=None, terminal=None, env=None, profile=None):
    require(sys.platform == "linux", "DEVELOPMENT_PLATFORM", 503)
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


async def call(action, *, directory=None, **params):
    proc = await spawn()
    try:
        async with asyncio.timeout(60):
            raw, _ = await proc.communicate(
                json.dumps(dict(action=action, directory=directory, **params)).encode()
            )
        require(proc.returncode == 0, "DEVELOPMENT_ACCOUNT", 503)
        result = json.loads(raw)
        if error := result.get("error"):
            if error == "GIT_FAILED":
                return result
            raise Fault(error, 409)
        return result
    except (TimeoutError, ValueError):
        raise Fault("DEVELOPMENT_UNAVAILABLE", 503) from None
    finally:
        await terminate(proc)
