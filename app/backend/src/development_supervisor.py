"""Single-instance development supervisor. Never imports the live application."""

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import os
import runpy
import secrets
import shutil
import signal
import socket
import sys
import tempfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from watchfiles import awatch

from db import ROOT, Settings
from listeners import LaunchError

if TYPE_CHECKING:
    from main import Session


def upstream_identity() -> tuple[str, str]:
    """A fresh TLS identity per Vite. Only the leaf goes to Python workers."""
    now = datetime.now(UTC)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "Curio Vite")]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .serial_number(x509.random_serial_number())
        .public_key(key.public_key())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), False
        )
        .sign(key, hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode("ascii"),
    )


def snapshot(folder: Path, pattern: str = "*") -> dict[Path, bytes]:
    return {
        file: hashlib.sha256(file.read_bytes()).digest()
        for file in folder.rglob(pattern)
        if "__pycache__" not in file.parts and file.is_file() and not file.is_symlink()
    }


def migrations():
    return snapshot(ROOT / "migrations") | snapshot(ROOT / "system_migrations")


async def prepare_link(
    builder: Path, stage: str, session: "Session", stop: asyncio.Event
) -> bool:
    """Keep the active agent in place while checking its replacement."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        str(builder),
        "auto",
        "--stage-link",
        stage,
        start_new_session=os.name != "nt",
    )
    try:
        while process.returncode is None:
            if stop.is_set() or session.stopping():
                return False
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(process.wait(), 0.2)
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                if os.name == "nt":
                    process.terminate()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
            await process.wait()
    return process.returncode == 0


class Sources:
    def __init__(self):
        self.source = ROOT / "src"
        self.builder = ROOT.parent / "remote/build_remote.py"
        self.link_digest = None
        if (
            self.builder.is_file()
            and not os.getenv("CURIO_LINK_PATH")
            and os.getenv("CURIO_BUILD_REMOTE") != "0"
        ):
            # Load only at startup. The build itself always runs in a fresh process.
            self.link_digest = runpy.run_path(str(self.builder))["link_digest"]
        self.stage: tempfile.TemporaryDirectory[str] | None = None
        self.prepared: dict[Path, bytes] | None = None
        self.running = self.seen = self.read()
        self.schema = migrations()
        self.blocked = False

    def read(self) -> dict[Path, bytes]:
        files = snapshot(self.source, "*.py")
        if self.link_digest:
            try:
                files[self.builder] = self.link_digest().encode()
            except (OSError, ValueError, KeyError, TypeError):
                # A deleted input must cancel an already pending handoff.
                files[self.builder] = b""
        return files

    def discard(self):
        self.prepared = None
        if self.stage:
            self.stage.cleanup()
            self.stage = None

    def install(self):
        # The previous worker has released its executable, including on Windows.
        if self.stage:
            folder = Path(self.stage.name)
            binary = folder / ("curio-link.exe" if os.name == "nt" else "curio-link")
            if binary.exists():
                stamp = binary.with_name(binary.name + ".stamp")
                try:
                    binary.replace(folder.parent / binary.name)
                except OSError as exc:
                    raise LaunchError("无法替换远程代理，请检查文件占用并重启开发服务。") from exc
                try:
                    stamp.replace(folder.parent / stamp.name)
                except OSError:
                    print("远程代理已更新，构建记录写入失败。下次将重新检查。", flush=True)
            self.discard()

    async def prepare(self, session: "Session", stop: asyncio.Event) -> bool:
        if not self.link_digest or self.prepared == self.seen:
            return True
        self.discard()
        folder = self.builder.parent / "bin"
        try:
            folder.mkdir(exist_ok=True)
            self.stage = tempfile.TemporaryDirectory(dir=folder, prefix="reload-")
            if not await prepare_link(self.builder, self.stage.name, session, stop):
                if not stop.is_set() and not session.stopping():
                    print("远程代理检查或构建失败，修正并保存后再重载。", flush=True)
                return False
            if await asyncio.to_thread(self.read) != self.seen:
                return False
            if not await asyncio.to_thread(self.schema_unchanged):
                return False
            self.prepared = self.seen
            return True
        except OSError as exc:
            print(f"无法准备远程代理：{exc.strerror}", flush=True)
        finally:
            if self.prepared is None:
                self.discard()
        return False

    def schema_unchanged(self) -> bool:
        if migrations() == self.schema:
            return True
        self.blocked = True
        print("数据库迁移已变更，自动重载已暂停。请停服并按升级流程处理。", flush=True)
        return False

    def inspect(self, *, force: bool = False) -> bool:
        """Preflight changed files and refuse live migration changes."""
        if self.blocked:
            return False
        try:
            now = self.read()
            if now == self.seen and not force:
                return False
            self.seen = now
            if not self.schema_unchanged():
                return False
            if now == self.running and not force:
                return False
            if now.get(self.builder) == b"":
                print("远程代理构建输入缺失或无法读取，修正后再重载。", flush=True)
                return False
            for file, digest in now.items():
                if file != self.builder and self.running.get(file) != digest:
                    compile(
                        file.read_bytes(),
                        str(file.relative_to(self.source)),
                        "exec",
                        dont_inherit=True,
                    )
            return True
        except SyntaxError as error:
            name = error.filename or "src"
            print(
                f"后端语法错误 {name} 第 {error.lineno} 行，修复后再重载。", flush=True
            )
        except (OSError, ValueError):
            print("后端源码暂时不可读，保存后再重载。", flush=True)
        return False

    async def watch(self, changed: asyncio.Event):
        # Some mounts (including WSL) coalesce same-second writes. A timeout
        # reconciles the actual bytes even when no OS notification was sent.
        async def reconcile():
            if self.blocked or changed.is_set():
                return
            try:
                if await asyncio.to_thread(self.read) != self.seen:
                    changed.set()
            except OSError:
                pass  # Atomic editor replacement in progress. Recheck next time.

        try:
            roots = [self.source]
            if self.link_digest:
                roots.extend(
                    [self.builder.parent, ROOT.parent / "frontend/package.json"]
                )
            async for events in awatch(
                *roots,
                debounce=600,
                step=200,
                rust_timeout=2000,
                yield_on_timeout=True,
                debug=False,
                watch_filter=lambda _, path: (
                    path.endswith((".py", ".go", ".mod", ".sum", ".json"))
                    and not path.endswith("_test.go")
                    and "__pycache__" not in Path(path).parts
                ),
            ):
                if events:
                    changed.set()
                else:
                    await reconcile()
        except (OSError, RuntimeError, ExceptionGroup):
            print("文件监听不可用，改为定时检查后端源码。", flush=True)
            while True:
                await asyncio.sleep(2)
                await reconcile()


async def send(process: asyncio.subprocess.Process, message: bytes):
    assert process.stdin is not None
    process.stdin.write(message)
    await process.stdin.drain()


def line(data: dict) -> bytes:
    return json.dumps(data).encode() + b"\n"


@contextlib.asynccontextmanager
async def vite(
    port: int, env: dict[str, str], *, https: bool, public: bool = False
):
    node = shutil.which("node")
    if node is None:
        raise LaunchError("请先运行当前系统的 setup 脚本安装 Node.js。")
    cert, key = upstream_identity() if https else (None, None)
    secret = secrets.token_hex(32)
    child = await asyncio.create_subprocess_exec(
        node,
        "development.mjs",
        cwd=ROOT.parent / "frontend",
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=os.name != "nt",
    )
    assert child.stdin and child.stdout
    try:
        try:
            async with asyncio.timeout(30):
                await send(
                    child,
                    line(
                        {
                            "port": port,
                            "https": https,
                            "secret": secret,
                            "cert": cert,
                            "key": key,
                            "public": public,
                        }
                    ),
                )
                address = json.loads(await child.stdout.readline())["port"]
                if type(address) is not int or not 1 <= address <= 65535:
                    raise ValueError
        except (OSError, KeyError, TypeError, ValueError, TimeoutError):
            raise LaunchError(
                "Vite 启动失败，请检查 Node.js 和 app/frontend 的锁定依赖。"
            ) from None
        yield child, {"port": address, "secret": secret, "cert": cert}
    finally:
        child.stdin.close()
        try:
            await asyncio.wait_for(child.wait(), 8)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                child.kill()
            await child.wait()


@contextlib.asynccontextmanager
async def worker(
    listeners: list[socket.socket],
) -> AsyncIterator[asyncio.subprocess.Process]:
    # As in multiprocessing, keep the venv but start the actual interpreter.
    # A Windows venv redirector has a different PID. Sharing a socket with it
    # races inheritance and fails outright after the child has imported.
    interpreter, env = sys.executable, None
    if sys.platform == "win32":
        interpreter = getattr(sys, "_base_executable", sys.executable)
        env = os.environ | {"__PYVENV_LAUNCHER__": sys.executable}
    # Use a fresh cache namespace to avoid stale same-size, same-second .pyc hits.
    with tempfile.TemporaryDirectory(prefix="ct-worker-") as cache:
        child = await asyncio.create_subprocess_exec(
            interpreter,
            "-B",
            "-X",
            "pycache_prefix=" + cache,
            str(ROOT / "src/development_worker.py"),
            *([] if listeners else ["--preload"]),
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            pass_fds=() if os.name == "nt" else tuple(s.fileno() for s in listeners),
        )
        assert child.stdin
        try:
            yield child
        finally:
            child.stdin.close()
            await child.wait()


class Preload:
    """One Windows import in flight, without any socket or activation message."""

    def __init__(self):
        self.stack = contextlib.AsyncExitStack()
        self.imported: asyncio.Task[bytes] | None = None
        self.snapshot: dict[Path, bytes] | None = None
        self.child: asyncio.subprocess.Process | None = None

    async def discard(self):
        if self.imported:
            if (
                not self.imported.done()
                and self.child
                and self.child.returncode is None
            ):
                # No sockets, settings or active work. Do not wait indefinitely
                # for a broken module import on explicit stop or supersession.
                with contextlib.suppress(ProcessLookupError):
                    self.child.terminate()
            self.imported.cancel()
            await asyncio.gather(self.imported, return_exceptions=True)
        self.imported = self.snapshot = self.child = None
        await self.stack.aclose()

    async def start(self, snapshot):
        await self.discard()
        self.snapshot = snapshot
        self.child = await self.stack.enter_async_context(worker([]))
        assert self.child.stdout
        self.imported = asyncio.create_task(self.child.stdout.readline())

    def ready(self) -> bool:
        return bool(
            self.child
            and self.child.returncode is None
            and self.imported
            and self.imported.done()
            and self.imported.result().strip() == b"imported"
        )

    @contextlib.asynccontextmanager
    async def take(self):
        if not self.child or not self.ready():
            raise LaunchError("开发后端预加载进程已退出，请检查源码后重新启动。")
        child = self.child
        self.child = self.snapshot = self.imported = None
        async with self.stack.pop_all():
            yield child


@contextlib.asynccontextmanager
async def backend(
    settings: Settings,
    local: socket.socket,
    tunnel: socket.socket | None,
    upstream: dict,
    staged: Preload | None = None,
) -> AsyncIterator[asyncio.subprocess.Process]:
    listeners = [local] if tunnel is None else [local, tunnel]
    async with contextlib.AsyncExitStack() as stack:
        if staged and staged.child:
            child = await stack.enter_async_context(staged.take())
        else:
            child = await stack.enter_async_context(worker(listeners))
        # Only here, after the old backend exited, share the listening handles.
        shared = [
            s.share(child.pid).hex() if sys.platform == "win32" else s.fileno()
            for s in listeners
        ]
        await send(
            child,
            line(
                {
                    "sockets": shared,
                    "settings": settings.model_dump(mode="json"),
                    "upstream": upstream,
                }
            ),
        )
        yield child


async def generation(
    session: "Session",
    child: asyncio.subprocess.Process,
    node: asyncio.subprocess.Process,
    sources: Sources,
    changed: asyncio.Event,
    stop: asyncio.Event,
    staged: Preload | None = None,
) -> bool:
    """Return true only after this generation agreed to a reload."""
    ready = pending = restarting = vite_failed = False
    assert child.stdout
    message = asyncio.create_task(child.stdout.readline())
    try:
        while True:
            if stop.is_set() or session.stopping():
                session.publish(False)
                return False
            if node.returncode is not None and not vite_failed:
                session.publish(False)
                print(
                    "Vite 已退出，正在等待在途操作完成。请重新启动开发联调。",
                    flush=True,
                )
                vite_failed = True
                if child.returncode is None:
                    await send(child, b"V")
            if (
                staged
                and staged.imported
                and staged.imported.done()
                and not (pending or restarting or vite_failed)
            ):
                # Work or an edit may have arrived during the cold import.
                # Ask for a fresh idle acknowledgment, then preflight again.
                if not staged.ready():
                    await staged.discard()
                    print(
                        "开发后端导入失败，保留当前服务，修正并保存源码后重试。",
                        flush=True,
                    )
                    continue
                pending = True
                await send(child, b"P")
            if ready and changed.is_set() and not (vite_failed or restarting):
                changed.clear()
                if (
                    await asyncio.to_thread(
                        sources.inspect, force=pending or bool(staged and staged.child)
                    )
                    and sources.seen != sources.running
                    and await sources.prepare(session, stop)
                ):
                    pending = True
                    await send(child, b"P")
                elif pending or (staged and staged.child):
                    sources.discard()
                    if staged:
                        await staged.discard()
                    pending = False
                    await send(child, b"C")
            if not (await asyncio.wait([message], timeout=0.15))[0]:
                continue
            data = message.result()
            if not data:
                break
            message = asyncio.create_task(child.stdout.readline())
            event = data.decode("ascii").strip()
            if event == "ready" and not vite_failed:
                ready = True
                if session.opened:
                    print("后端已重新就绪。", flush=True)
                session.publish(True)
            elif event == "resumed" and not vite_failed:
                restarting = False
                pending = True
                session.publish(True)
            elif event == "busy":
                print(
                    "仍有进行中的操作，空闲后再重启后端。可继续审批或取消。", flush=True
                )
            elif event == "idle" and pending and not vite_failed:
                pending = False
                if (
                    await asyncio.to_thread(sources.inspect, force=True)
                    and sources.seen != sources.running
                    and await sources.prepare(session, stop)
                ):
                    if staged:
                        if staged.snapshot != sources.seen:
                            await staged.start(sources.seen)
                            continue
                        if not staged.ready():
                            continue
                    if (
                        stop.is_set()
                        or session.stopping()
                        or node.returncode is not None
                    ):
                        continue
                    restarting = True
                    session.publish(False)
                    print("后端源码已保存，准备重启后端…", flush=True)
                    await send(child, b"R")
                else:
                    sources.discard()
                    if staged:
                        await staged.discard()
                    await send(child, b"C")
            elif event == "storage":
                raise LaunchError(
                    "身份库不可用或正在维护，请停服检查实例完整性和占用情况。"
                )
    finally:
        message.cancel()
        await asyncio.gather(message, return_exceptions=True)
    if vite_failed:
        raise LaunchError("开发联调已停止，请重新启动。")
    if not session.opened:
        raise LaunchError("开发后端启动失败，请检查源码、Vite、证书及实例状态。")
    session.publish(False)
    if not restarting:
        print("后端启动失败或意外退出，修正并保存 Python 源码后重试。", flush=True)
    return restarting


async def monitor(
    session: "Session",
    settings: Settings,
    local: socket.socket,
    tunnel: socket.socket | None,
    env: dict[str, str],
    stop: asyncio.Event,
):
    sources = Sources()
    changed = asyncio.Event()
    watcher = asyncio.create_task(sources.watch(changed))
    # Windows can transfer listening handles *after* import. POSIX must
    # inherit pass_fds at spawn and retains its original single-worker path.
    windows = sys.platform == "win32"
    staged = Preload() if windows else None
    try:
        async with vite(
            settings.port, env, https=settings.https, public=tunnel is not None
        ) as (
            node,
            upstream,
        ):
            retry = True
            while not stop.is_set() and not session.stopping():
                if watcher.done():
                    raise LaunchError(
                        "无法继续监听后端源码，请检查文件系统并重新启动。"
                    )
                if node.returncode is not None:
                    raise LaunchError("Vite 已退出，请重新启动开发联调。")
                if retry or changed.is_set():
                    changed.clear()
                    before = sources.seen
                    if not session.opened or (
                        await asyncio.to_thread(sources.inspect, force=True)
                        and (retry or sources.seen != before)
                        and await sources.prepare(session, stop)
                    ):
                        if staged and staged.snapshot != sources.seen:
                            await staged.discard()
                        if stop.is_set() or session.stopping():
                            break
                        sources.install()
                        sources.running = sources.seen
                        async with backend(
                            settings, local, tunnel, upstream, staged
                        ) as child:
                            retry = await generation(
                                session, child, node, sources, changed, stop, staged
                            )
                        continue
                    if staged:
                        await staged.discard()
                    retry = False
                await asyncio.sleep(0.2)
    finally:
        sources.discard()
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        if staged:
            await staged.discard()


def supervise(
    session: "Session",
    settings: Settings,
    local: socket.socket,
    tunnel: socket.socket | None,
    env: dict[str, str],
):
    stop = asyncio.Event()
    signals = [signal.SIGINT, signal.SIGTERM]
    if sys.platform != "win32":
        signals.append(signal.SIGHUP)
    previous = {sig: signal.signal(sig, lambda *_: stop.set()) for sig in signals}
    try:
        asyncio.run(monitor(session, settings, local, tunnel, env, stop))
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
