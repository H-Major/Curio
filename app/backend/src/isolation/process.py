"""One non-inheriting bubblewrap process tree per authorized operation."""

from __future__ import annotations

import asyncio
import base64
import itertools
import os
import platform
import signal
import socket
import stat
import struct
import sys
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from db import Fault, finish_io, require
from harness_plugins import activity as clock
from harness_plugins.registry import BUILTINS
from sandbox.linux import executable

from . import ipc
from .inside import packet, send

if TYPE_CHECKING:
    from account_programs import Program


HERE = Path(__file__).resolve().parent
PYTHON = "/opt/runtime/bin/python3"
HOME = "/home/ct"
WORK = "/work"
MCP = (PYTHON, "/opt/reader.py", "/run/reader")
FAILURE = "SANDBOX_CHECK_FAILED"
SYSTEMD = "/usr/bin/systemd-run"
ADAPTER_ENV = frozenset(
    {
        "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS",
        "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH",
        "CODEX_CA_CERTIFICATE",
        "REQUESTS_CA_BUNDLE",
        "CODEX_HOME",
        "CODEX_PATH",
        "CODEX_CONFIG",
        "INITIAL_AGENT_MODE",
        "DSH_HOME",
        "GEMINI_API_KEY",
        "GOOGLE_GEMINI_BASE_URL",
        "OPENCODE_CONFIG",
        "OPENCODE_PASSWORD",
        "OPENCODE_DISABLE_AUTOUPDATE",
        "OPENCODE_DISABLE_PROJECT_CONFIG",
        "OPENCODE_CONFIG_PROJECT_DISABLE",
        "OPENCODE_DISABLE_CLAUDE_CODE",
        "OPENCODE_DISABLE_FILEWATCHER",
        "OPENCODE_DISABLE_LSP",
    }
)
LIBRARIES = (
    "libc.so.6",
    "libm.so.6",
    "libpthread.so.0",
    "libdl.so.2",
    "libutil.so.1",
    "libresolv.so.2",
    "libnss_files.so.2",
    "librt.so.1",
    "libz.so.1",
    "libgcc_s.so.1",
    "libstdc++.so.6",
    "libffi.so.7",
    "libffi.so.8",
    "libseccomp.so.2",
    "libuuid.so.1",
    "libssl.so.3",
    "libcrypto.so.3",
    "libbz2.so.1.0",
    "liblzma.so.5",
    "libexpat.so.1",
    "libcrypt.so.1",
    "libzstd.so.1",
)


def machine():
    if sys.platform != "linux" or platform.machine() != "x86_64":
        return None
    return "wsl2" if "microsoft" in platform.release().lower() else "linux"


def trusted_file(path):
    try:
        item = Path(path).resolve(strict=True)
        return (
            item.is_file()
            and os.access(item, os.X_OK)
            and all(
                p.stat().st_uid == 0 and not p.stat().st_mode & 0o022
                for p in [item, *item.parents]
            )
            and not item.stat().st_mode & (stat.S_ISUID | stat.S_ISGID)
        )
    except OSError:
        return False


def installed():
    bwrap = executable()
    return bool(
        machine()
        and os.getuid() != 0
        and bwrap
        and trusted_file(bwrap)
        and trusted_file(SYSTEMD)
        and Path(f"/run/user/{os.getuid()}/bus").is_socket()
        and Path("/sys/fs/cgroup/cgroup.controllers").is_file()
        and Path("/lib/x86_64-linux-gnu/libseccomp.so.2").is_file()
    )


@dataclass(slots=True, repr=False)
class Image:
    """Only constructed by trusted adapters. No path comes from a model or request."""

    command: list[str]
    mounts: dict[str, Path] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    files: dict[str, bytes] = field(default_factory=dict)
    outputs: tuple[str, ...] = ()
    reader: Path | None = None
    operations: Path | None = None

    def plan(self, services):
        env = {
            "PATH": "/bin",
            "HOME": HOME,
            "USER": "ct",
            "LOGNAME": "ct",
            "USERPROFILE": HOME,
            "XDG_CACHE_HOME": HOME + "/.cache",
            "XDG_CONFIG_HOME": HOME + "/.config",
            "XDG_DATA_HOME": HOME + "/.local/share",
            "XDG_STATE_HOME": HOME + "/.local/state",
            "XDG_RUNTIME_DIR": HOME + "/.runtime",
            "TMPDIR": "/tmp",
            "TMP": "/tmp",
            "TEMP": "/tmp",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "NO_PROXY": "*",
            "no_proxy": "*",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
        for path in (*self.files.keys(), *self.outputs):
            require(
                path.startswith(HOME + "/") and ".." not in Path(path).parts,
                FAILURE,
                503,
            )
        require(
            self.command
            and self.command[0].startswith(("/bin/", "/opt/"))
            and ".." not in Path(self.command[0]).parts
            and self.env.keys() <= ADAPTER_ENV,
            FAILURE,
            503,
        )
        return {
            "command": self.command,
            "services": services,
            "env": {**env, **self.env},
            "files": {
                path: base64.b64encode(data).decode()
                for path, data in self.files.items()
            },
            "outputs": self.outputs,
        }


def image(program: Program, *, adapter=False):
    h = program.harness_id
    spec = BUILTINS.get(h)
    if not spec:
        raise Fault(FAILURE, 503)
    layout = spec.program
    name = layout.binary_name or h
    command = ["/bin/" + name]
    mounts = {command[0]: program.executable}
    if adapter:
        require(layout.paired and program.acp is not None, FAILURE, 503)
        assert program.acp is not None
        if program.acp.suffix in (".js", ".cjs", ".mjs"):
            require(program.node is not None, FAILURE, 503)
            assert program.node is not None
            # Only the audited entry is part of the selection. Never inherit
            # an adjacent package.json or node_modules directory.
            mounts.update({"/bin/node": program.node, "/opt/acp.mjs": program.acp})
            command = ["/bin/node", "/opt/acp.mjs"]
        else:
            mounts["/bin/codex-acp"] = program.acp
            command = ["/bin/codex-acp"]
    elif layout.script and program.script:
        require(
            program.node == program.executable and len(program.dependencies) == 1,
            FAILURE,
            503,
        )
        directory = program.dependencies[0]
        relative = program.script.relative_to(directory)
        require(
            ".." not in relative.parts and relative.as_posix() == "lib/bin.js",
            FAILURE,
            503,
        )
        mounts = {"/bin/node": program.executable, "/opt/dsh": directory}
        command = ["/bin/node", "/opt/dsh/lib/bin.js"]
    elif layout.script:
        for path in program.dependencies:
            require(
                path.parent == program.executable.parent and path.is_file(),
                FAILURE,
                503,
            )
            mounts["/bin/" + path.name] = path
    return Image(command, mounts)


slots = itertools.count()


def command(plan: Image, files, unit: str, tls: bool, *, compute=None):
    tool = executable()
    if not tool or not installed():
        raise Fault(FAILURE, 503)
    active = clock.current()
    shared = active.resources if active and active.resources.slice_name else None
    if compute:
        require(
            shared
            and not tls
            and not (
                files
                or plan.reader
                or plan.operations
                or plan.env
                or plan.files
                or plan.outputs
            ),
            FAILURE,
            503,
        )
    # systemd-run --scope retains the caller's stdio and execs in place.
    args = [
        SYSTEMD,
        "--user",
        "--scope",
        "--quiet",
        "--unit=" + unit,
        *(["--slice=" + shared.slice_name] if shared and shared.slice_name else []),
        "-p",
        "MemoryMax=2048M",
        "-p",
        "MemorySwapMax=0",
        "-p",
        "TasksMax=192",
        "-p",
        "CPUQuota=200%",
        sys.executable,
        "-ISB",
        str(HERE / "scope.py"),
        unit,
        str(shared.cpu_slot if shared else next(slots)),
        shared.slice_name if shared else "-",
        tool,
        "--unshare-all",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-net",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--hostname",
        "curio",
        "--cap-drop",
        "ALL",
    ]
    if tls:
        # This is root only in the newly created UID namespace. The bootstrap
        # drops its sole capability before starting the executable.
        args.extend(["--uid", "0", "--gid", "0", "--cap-add", "CAP_NET_BIND_SERVICE"])
    args.extend(
        [
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
            "--dir",
            HOME,
            "--dir",
            HOME + "/.runtime",
            "--dir",
            WORK,
            "--chdir",
            WORK,
        ]
    )
    interpreter = Path(sys.executable).resolve(strict=True)
    library = interpreter.parent.parent / "lib"
    stdlib = "python" + sys.version.split(".")[0] + "." + sys.version.split(".")[1]
    stdpath = "/opt/runtime/lib/" + stdlib
    sources = {
        "/lib64/ld-linux-x86-64.so.2": Path("/lib64/ld-linux-x86-64.so.2"),
        PYTHON: interpreter,
        stdpath: library / stdlib,
        "/opt/inside.py": HERE / "inside.py",
        **files,
    }
    soname = "lib" + stdlib + ".so.1.0"
    if (library / soname).exists():
        sources["/opt/runtime/lib/" + soname] = library / soname
    for name in LIBRARIES:
        source = Path("/lib/x86_64-linux-gnu") / name
        if not source.exists():
            source = Path("/usr/lib/x86_64-linux-gnu") / name
        if source.is_file():
            sources["/lib/x86_64-linux-gnu/" + name] = source
    if plan.operations:
        require(
            plan.operations.is_socket() and not plan.operations.is_symlink(),
            FAILURE,
            503,
        )
        sources["/opt/operations.py"] = HERE / "agent_mcp.py"
        sources["/run/operations"] = plan.operations
    if plan.reader:
        require(plan.reader.is_socket() and not plan.reader.is_symlink(), FAILURE, 503)
        sources[MCP[1]] = HERE.parent / "reader_mcp.py"
        sources[MCP[2]] = plan.reader
    for dest, path in plan.mounts.items():
        require(
            dest.startswith(("/bin/", "/opt/"))
            and ".." not in Path(dest).parts
            and dest not in sources
            and not path.is_symlink(),
            FAILURE,
            503,
        )
        sources[dest] = path
    for dest, path in sources.items():
        args.extend(["--ro-bind", str(path.resolve(strict=True)), dest])
    if (library / stdlib / "site-packages").is_dir():
        args.extend(["--tmpfs", stdpath + "/site-packages"])
    if compute:
        language, fd = compute
        require(language in ("python", "shell"), FAILURE, 503)
        args.extend(["--ro-bind-data", str(fd), "/inputs.json"])
    args.extend(["--", PYTHON, "-ISB", "/opt/inside.py"])
    if compute:
        args.append(compute[0])
    return args


class Process:
    """The parent controls the lease. No host-side TCP management listener."""

    def __init__(self, authorize, network=None):
        self.authorize = authorize
        self.network = network
        self.process: asyncio.subprocess.Process | None = None
        self.outputs: dict[str, bytes] = {}
        self.writer = None
        self.listener = None
        self.lock = asyncio.Lock()
        self.launch = asyncio.Lock()
        self.control = None
        self.future = None
        self.done = False
        self.closing = None
        self.watch = None
        self.unit = "curio-" + uuid4().hex + ".scope"

    async def start(self, plan: Image, *, timeout=None) -> asyncio.subprocess.Process:
        require(
            self.process is None and not self.launch.locked() and not self.done,
            FAILURE,
            503,
        )
        self.authorize()
        require(installed(), FAILURE, 503)
        try:
            async with self.launch, clock.initialization(12):
                with ipc.handshake() as root:
                    parent = root / "parent"
                    files = {"/run/parent": parent}
                    services = []
                    addresses = ["127.0.0.1 localhost", "::1 localhost"]
                    if self.network:
                        await self.network.start(root, files, addresses, services, plan)
                    hosts = root / "hosts"
                    hosts.write_text("\n".join(addresses) + "\n")
                    files["/etc/hosts"] = hosts
                    nss = root / "nsswitch"
                    nss.write_text("hosts: files\n")
                    files["/etc/nsswitch.conf"] = nss
                    packet_data = plan.plan(services)
                    ok = asyncio.get_running_loop().create_future()

                    def receive(reader, writer):
                        if self.control or self.done:
                            writer.close()
                            return
                        self.control = asyncio.create_task(
                            self._control(reader, writer, ok, packet_data)
                        )

                    self.listener = await asyncio.start_unix_server(
                        receive, str(parent), backlog=1
                    )
                    cmd = command(
                        plan, files, self.unit, any(x[1] == 443 for x in services)
                    )
                    require(not self.done, FAILURE, 503)
                    self.authorize()

                    async def spawn() -> None:
                        require(not self.done, FAILURE, 503)
                        self.authorize()
                        self.process = await asyncio.create_subprocess_exec(
                            *cmd,
                            env={
                                "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
                                "PATH": "/usr/bin:/bin",
                                "LANG": "C",
                            },
                            cwd=root,
                            start_new_session=True,
                            stdin=-1,
                            stdout=-1,
                            stderr=-3,
                            limit=8 * 1024**2,
                        )

                    await finish_io(asyncio.create_task(spawn()))
                    assert self.process is not None
                    require(not self.done, FAILURE, 503)
                    self.authorize()
                    # A generated turn is cancelled by its activity guard.
                    # Keep a finite independent watchdog for probes and login.
                    if timeout is not None or clock.current() is None:
                        self.watch = asyncio.create_task(
                            self._timeout(900 if timeout is None else timeout)
                        )
                    waiting = asyncio.create_task(self.process.wait())
                    try:
                        await asyncio.wait(
                            (waiting, ok), return_when=asyncio.FIRST_COMPLETED
                        )
                        require(ok.done() and ok.result(), FAILURE, 503)
                    finally:
                        waiting.cancel()
                        await asyncio.gather(waiting, return_exceptions=True)
                    require(not self.done, FAILURE, 503)
                    self.authorize()
                    self.listener.close()
                    clock.progress()
                    return self.process
        except BaseException as exc:
            await self.close()
            if isinstance(exc, Fault) or not isinstance(exc, Exception):
                raise
            raise Fault(FAILURE, 503) from None

    async def _timeout(self, timeout):
        await asyncio.sleep(min(1800, timeout))
        self.kill()

    def kill(self):
        self.done = True
        if self.network:
            self.network.stop()
        self._drop_response()
        if self.process and self.process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGKILL)

    def _drop_response(self):
        future, self.future = self.future, None
        if future and not future.done():
            future.set_result(None)

    async def _control(self, reader, writer, ok, data):
        self.writer = writer
        try:
            peer = writer.get_extra_info("socket")
            pid, uid, _ = struct.unpack(
                "3i", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            )
            require(not self.done and uid == os.getuid() and pid > 0, FAILURE, 503)
            current = Path(f"/proc/{pid}/cgroup").read_text()
            require(current.strip().endswith("/" + self.unit), FAILURE, 503)
            self.authorize()
            await send(writer, data)
            data.clear()
            require((await packet(reader)) == {"ready": True}, FAILURE, 503)
            ok.set_result(True)
            while True:
                value = await packet(reader)
                if "exit" in value:
                    if not self.done and value["exit"] in (-9, -24, -25, 137, 152, 153):
                        clock.transport_error(clock.resource_limit("process_exit").code)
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
            self.kill()
        finally:
            if not ok.done():
                ok.set_result(False)
            data.clear()
            self._drop_response()
            writer.close()

    async def request(self, **command) -> dict:
        async with self.lock:
            self.authorize()
            require(
                not self.done
                and self.writer
                and self.control
                and not self.control.done(),
                FAILURE,
                503,
            )
            pending = asyncio.get_running_loop().create_future()
            self.future = pending
            try:
                async with asyncio.timeout(16):
                    await send(self.writer, command)
                    value = await pending
                self.authorize()
                if self.done or not isinstance(value, dict):
                    raise Fault(FAILURE, 503)
                return value
            except BaseException:
                self.kill()
                raise
            finally:
                self._drop_response()

    async def close(self, *, acp=None):
        if self.closing is None:
            self.kill()
            self.closing = asyncio.create_task(self._close(acp))
        await finish_io(self.closing)

    async def _close(self, acp):
        # An external close may overlap creation of listeners or an in-flight
        # subprocess. Stop any current child, then reap the final registered
        # handle even if it arrived only after the close request.
        if self.launch.locked():
            self.kill()
            async with self.launch:
                pass
        if self.watch:
            self.watch.cancel()
            await asyncio.gather(self.watch, return_exceptions=True)
            self.watch = None
        if self.listener:
            self.listener.close()
            self.listener = None
        self.kill()
        if self.writer:
            self.writer.close()
        # Only one coroutine may read stdout. Stop the ACP receive loop
        # inside this same cancellation-safe cleanup before draining pipes.
        if acp is not None:
            with suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(acp.close(), 2)
        try:
            if self.process:
                await self._reap(self.process)
        finally:
            if self.control:
                await asyncio.gather(self.control, return_exceptions=True)
                self.control = None
            self.writer = None
            self.outputs.clear()
            if self.network:
                await self.network.close()
                self.network = None

    @staticmethod
    async def _reap(child: asyncio.subprocess.Process):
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

    async def output(self, plan: Image, *, limit=65536, timeout=12):
        try:
            async with asyncio.timeout(timeout):
                proc = await self.start(plan, timeout=timeout)
                assert proc.stdout and proc.stdin
                proc.stdin.close()
                chunks = bytearray()
                while data := await proc.stdout.read(8192):
                    chunks.extend(data)
                    require(len(chunks) <= limit, FAILURE, 503)
                require(await proc.wait() == 0, FAILURE, 503)
                self.authorize()
                return bytes(chunks)
        finally:
            await self.close()
