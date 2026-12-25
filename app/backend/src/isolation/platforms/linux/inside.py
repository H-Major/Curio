"""Private bootstrap, run by the isolated interpreter. Standard library only."""

import asyncio
import base64
import contextlib
import ctypes as ct
import errno
import http.client
import json
import os
import socket
import stat
import sys
from pathlib import Path


def restrict(*, compute=False):
    # Binding low TLS loopback ports may need one capability in the disposable
    # user namespace. Clear all effective, permitted, inheritable and ambient
    # bits before executing any provider code, including version discovery.
    libc = ct.CDLL(None)
    header = (ct.c_uint32 * 2)(0x20080522, 0)
    empty = (ct.c_uint32 * 6)()
    if libc.prctl(38, 1, 0, 0, 0) or libc.capset(header, empty):
        raise OSError()
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(("CapEff:", "CapPrm:", "CapInh:", "CapAmb:")) and int(
            line.split()[1], 16
        ):
            raise OSError()

    # libseccomp also checks the syscall architecture. Keep normal threads and
    # local IPC. Disallow new namespaces and other ways to change isolation.
    sec = ct.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = ct.c_void_p
    profile = ct.c_void_p(sec.seccomp_init(0x7FFF0000))
    if not profile:
        raise OSError()

    class Arg(ct.Structure):
        _fields_ = [
            ("arg", ct.c_uint),
            ("op", ct.c_int),
            ("a", ct.c_uint64),
            ("b", ct.c_uint64),
        ]

    def deny(name, arg=None, code=errno.EPERM):
        number = sec.seccomp_syscall_resolve_name(name.encode())
        if number < 0:
            raise OSError()
        checks = ct.byref(arg) if arg is not None else None
        if sec.seccomp_rule_add_array(
            profile, 0x50000 | code, number, int(arg is not None), checks
        ):
            raise OSError()

    for name in (
        "unshare",
        "setns",
        "mount",
        "umount2",
        "pivot_root",
        "chroot",
        "move_mount",
        "open_tree",
        "fsopen",
        "fsconfig",
        "fsmount",
        "fspick",
        "ptrace",
        "process_vm_readv",
        "process_vm_writev",
        "pidfd_getfd",
        "bpf",
        "perf_event_open",
        "userfaultfd",
        "fanotify_init",
        "keyctl",
        "add_key",
        "request_key",
        "kexec_load",
        "init_module",
        "finit_module",
        "delete_module",
        "reboot",
        "swapon",
        "swapoff",
        "sethostname",
        "setdomainname",
        "sched_setaffinity",
        "sched_setscheduler",
        "open_by_handle_at",
        "iopl",
        "ioperm",
        "capset",
    ):
        deny(name)
    for name in ("clone3", "io_uring_setup", "io_uring_enter", "io_uring_register"):
        deny(name, code=errno.ENOSYS)
    for flag in (
        0x20000,
        0x2000000,
        0x4000000,
        0x8000000,
        0x10000000,
        0x20000000,
        0x40000000,
    ):
        deny("clone", Arg(0, 7, flag, flag))  # SCMP_CMP_MASKED_EQ
    for field in (0x5412, 0x541C):
        deny("ioctl", Arg(1, 4, field, 0))
    # Allow only AF_UNIX, AF_INET and AF_INET6. In particular never use a
    # host transport outside the private network namespace (e.g. VSOCK).
    for name in ("socket", "socketpair"):
        if compute:
            deny(name)
            continue
        deny(name, Arg(0, 6, socket.AF_INET6, 0))  # SCMP_CMP_GT
        for family in range(socket.AF_INET6):
            if family not in {socket.AF_UNIX, socket.AF_INET}:
                deny(name, Arg(0, 4, family, 0))
        deny(name, Arg(1, 7, 15, socket.SOCK_RAW))
    if sec.seccomp_load(profile):
        raise OSError()
    sec.seccomp_release(profile)


async def packet(reader):
    length = int.from_bytes(await reader.readexactly(4), "big")
    if not 0 < length <= 4 * 1024**2:
        raise ValueError()
    return json.loads(await reader.readexactly(length))


async def send(writer, data):
    frame = json.dumps(data, separators=(",", ":")).encode()
    writer.write(len(frame).to_bytes(4, "big") + frame)
    await writer.drain()


async def pipe(src, dest):
    while data := await src.read(65536):
        dest.write(data)
        await dest.drain()


async def relay(path, reader, writer):
    dest = None
    try:
        peer, dest = await asyncio.open_unix_connection(path)
        tasks = [
            asyncio.create_task(pipe(reader, dest)),
            asyncio.create_task(pipe(peer, writer)),
        ]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    except OSError:
        pass
    finally:
        writer.close()
        if dest:
            dest.close()


def load(names, *, volatile=False):
    # Normal credential reads keep the 512 KiB/file limit. Optional native
    # storage is read only at clean exit and must fit one bounded IPC frame.
    result = {}
    room = 1792 * 1024
    for name in names:
        try:
            fd = os.open(name, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
        except FileNotFoundError:
            continue
        with os.fdopen(fd, "rb") as stream:
            s = os.fstat(fd)
            limit = room if volatile else 512 * 1024
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_size > limit:
                raise ValueError()
            data = stream.read(limit + 1)
            if len(data) != s.st_size:
                raise ValueError()
            room -= len(data)
            result[name] = base64.b64encode(data).decode()
    return result


def manager(cmd):
    # Only the parent issues commands on this established private socket.
    # This is the disposable CLI management server, inside this network namespace.
    conn = http.client.HTTPConnection("127.0.0.1", cmd["port"], timeout=12)
    try:
        conn.request(
            cmd["method"], cmd["path"], body=cmd.get("body"), headers=cmd["headers"]
        )
        reply = conn.getresponse()
        data = reply.read(2 * 1024**2 + 1)
        if len(data) > 2 * 1024**2:
            raise ValueError()
        return {"status": reply.status, "body": base64.b64encode(data).decode()}
    finally:
        conn.close()


async def commands(reader, writer, outputs):
    while True:
        command = await packet(reader)
        try:
            if command.get("op") == "read":
                value = load(outputs)
            elif command.get("op") == "manager":
                value = await asyncio.to_thread(manager, command)
            else:
                raise ValueError()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            value = None
        await send(writer, {"result": value})


def stage(plan):
    """Private tmpfs, before the adapter has started."""
    for name, value in plan["files"].items():
        dest = Path(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as file:
            file.write(base64.b64decode(value, validate=True))


async def run():
    os.umask(0o077)
    reader, writer = await asyncio.open_unix_connection("/run/parent")
    plan = await packet(reader)
    listeners = []
    for host, port, path in plan["services"]:

        def handler(r, w, path=path):
            return asyncio.create_task(relay(path, r, w))

        listeners.append(await asyncio.start_server(handler, host, port, backlog=8))
    restrict()
    stage(plan)
    child = await asyncio.create_subprocess_exec(
        *plan["command"], env=plan["env"], cwd="/work"
    )
    await send(writer, {"ready": True})
    api = asyncio.create_task(commands(reader, writer, plan["outputs"]))
    waiting = asyncio.create_task(child.wait())
    await asyncio.wait((api, waiting), return_when=asyncio.FIRST_COMPLETED)
    if not waiting.done():
        child.kill()
        await waiting
    api.cancel()
    with contextlib.suppress(Exception, asyncio.CancelledError):
        await api
    for server in listeners:
        server.close()
    with contextlib.suppress(Exception):
        files = load(plan["outputs"])
        if child.returncode == 0 and plan.get("volatile"):
            with contextlib.suppress(OSError, ValueError):
                files = load(plan["volatile"], volatile=True)
        await send(writer, {"exit": child.returncode, "files": files})
    writer.close()
    await writer.wait_closed()
    return child.returncode


def workspace_command(language):
    # No raw network route. The namespace has only a loopback relay to
    # the per-invocation public web proxy. No credential or manager socket.
    restrict()
    os.umask(0o077)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(6)
    proxy = f"http://127.0.0.1:{listener.getsockname()[1]}"
    if not os.fork():

        async def run_proxy():
            async def accept(reader, writer):
                await relay("/run/public-web", reader, writer)

            async with await asyncio.start_server(accept, sock=listener) as server:
                await server.serve_forever()

        asyncio.run(run_proxy())
        os._exit(0)
    listener.close()
    os.closerange(3, 512)
    env = {
        "PATH": "/packages/bin:/bin",
        "HOME": "/home/ct",
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "SSL_CERT_FILE": "/etc/ca.pem",
        "REQUESTS_CA_BUNDLE": "/etc/ca.pem",
        "PIP_CERT": "/etc/ca.pem",
        "http_proxy": proxy,
        "https_proxy": proxy,
        "HTTPS_PROXY": proxy,
        "HTTP_PROXY": proxy,
        "PIP_TARGET": "/packages",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONPATH": "/packages:/opt/libs:/opt/pip.whl",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    program = ["/bin/python3", "-S", "-"] if language == "python" else ["/bin/sh", "-s"]
    os.write(1, b"curio-compute-ready\n")
    os.execve(program[0], program, env)


def compute(language):
    if os.path.exists("/run/public-web"):
        workspace_command(language)
    # Standalone computations have no network or workspace grants.
    # Read the script from the anonymous pipe only after isolation is in force.
    os.umask(0o077)
    restrict(compute=True)
    argv = {
        "python": ["/opt/runtime/bin/python3", "-ISB", "-"],
        "shell": ["/bin/sh", "-s"],
    }[language]
    os.closerange(3, 512)
    os.write(1, b"curio-compute-ready\n")
    os.execve(
        argv[0],
        argv,
        {"PATH": "/bin", "LANG": "C.UTF-8", "HOME": "/home/ct", "TMPDIR": "/tmp"},
    )


if __name__ == "__main__":
    try:
        if len(sys.argv) == 2:
            compute(sys.argv[1])
        sys.exit(asyncio.run(run()))
    except Exception:  # noqa: BLE001 - a bootstrap failure must never print a grant or payload
        sys.exit(126)
