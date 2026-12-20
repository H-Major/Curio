"""Private Unix channels for synthetic upstreams in the old adapter test suite.

Only the particular ephemeral TCP server created by a fixture gets a channel.
The child keeps a separate network namespace, including for OpenCode management.
The production launcher knows nothing about this test helper.
"""

import asyncio
import sys


async def pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    finally:
        writer.close()


async def relay(reader, writer, connect):
    try:
        peer, out = await connect()
        await asyncio.gather(pipe(reader, out), pipe(peer, writer))
    except OSError:
        writer.close()


async def inside():
    # Standard library only. The wrapper has no route except these fixed fixtures.
    from contextlib import AsyncExitStack

    port, manager = map(int, sys.argv[1:3])
    async with AsyncExitStack() as stack:
        if port:
            server = await asyncio.start_server(
                lambda r, w: relay(
                    r, w, lambda: asyncio.open_unix_connection("/run/fixture.sock")
                ),
                "127.0.0.1",
                port,
            )
            await stack.enter_async_context(server)
        if manager:
            control = await asyncio.start_unix_server(
                lambda r, w: relay(
                    r, w, lambda: asyncio.open_connection("127.0.0.1", manager)
                ),
                "/run/management/api.sock",
            )
            await stack.enter_async_context(control)
        child = await asyncio.create_subprocess_exec(*sys.argv[3:])
        return await child.wait()


def install(monkeypatch, runtime):
    import tempfile
    from contextlib import ExitStack
    from contextvars import ContextVar
    from pathlib import Path
    from types import SimpleNamespace

    import httpx

    if sys.platform != "linux":
        yield lambda server: None
        return
    import select
    import socket
    import socketserver
    import threading

    real_launch = runtime.launch
    real_http = httpx.AsyncClient
    manager: ContextVar[Path | None] = ContextVar("management", default=None)
    with ExitStack() as stack:
        folder = Path(
            stack.enter_context(tempfile.TemporaryDirectory(prefix="ct-test-channel-"))
        )
        port = 0
        upstream = folder / "model.sock"

        def register(server):
            nonlocal port
            assert not port and server.server_address[0] == "127.0.0.1"
            port = server.server_port

            class Connection(socketserver.BaseRequestHandler):
                def handle(self):
                    with socket.create_connection(("127.0.0.1", port)) as model:
                        try:
                            while True:
                                ready, _, _ = select.select(
                                    [self.request, model], [], [], 60
                                )
                                if not ready:
                                    return
                                for src in ready:
                                    data = src.recv(65536)
                                    if not data:
                                        return
                                    (
                                        model if src is self.request else self.request
                                    ).sendall(data)
                        except OSError:
                            return

            listener = stack.enter_context(
                socketserver.ThreadingUnixStreamServer(str(upstream), Connection)
            )
            listener.daemon_threads = True
            thread = threading.Thread(
                target=listener.serve_forever, args=(0.05,), daemon=True
            )
            thread.start()
            stack.callback(thread.join)
            stack.callback(listener.shutdown)

        def transport(**kwargs):
            path = manager.get()
            if path:
                manager.set(None)
                assert kwargs["base_url"] == "http://127.0.0.1:18009/api/"
                kwargs["transport"] = httpx.AsyncHTTPTransport(
                    uds=str(path), trust_env=False
                )
            return real_http(**kwargs)

        async def launch(args, env, cwd, *, bubblewrap=False):
            manager.set(None)
            if bubblewrap:
                assert "--unshare-all" in args and "--share-net" not in args
                assert "/etc/resolv.conf" not in args
                index = 1
                while args[index].startswith("--"):
                    index += {
                        "--unshare-all": 1,
                        "--die-with-parent": 1,
                        "--new-session": 1,
                        "--proc": 2,
                        "--dev": 2,
                        "--tmpfs": 2,
                        "--dir": 2,
                        "--chdir": 2,
                        "--bind": 3,
                        "--ro-bind": 3,
                    }[args[index]]
                command = args[index:]
                mounts = []
                management = 0
                if command[:3] == ["/bin/opencode", "serve", "--stdio"]:
                    assert command[3:7] == ["--hostname", "127.0.0.1", "--port", "0"]
                    management = 18009
                    command[6] = str(management)
                    socket_dir = Path(tempfile.mkdtemp(dir=folder))
                    manager.set(socket_dir / "api.sock")
                    mounts.extend(["--bind", str(socket_dir), "/run/management"])
                if port:
                    mounts.extend(["--ro-bind", str(upstream), "/run/fixture.sock"])
                if mounts:
                    python = Path(sys.executable).resolve()
                    args = [
                        *args[:index],
                        *mounts,
                        "--ro-bind",
                        str(python),
                        "/opt/test/bin/python3",
                        "--ro-bind",
                        str(python.parent.parent / "lib"),
                        "/opt/test/lib",
                        "--ro-bind",
                        str(Path(__file__).resolve()),
                        "/opt/test/relay.py",
                        "/opt/test/bin/python3",
                        "-ISB",
                        "/opt/test/relay.py",
                        str(port),
                        str(management),
                        *command,
                    ]
            return await real_launch(args, env, cwd, bubblewrap=bubblewrap)

        if runtime.__name__ == "opencode.runtime":
            monkeypatch.setattr(
                runtime, "httpx", SimpleNamespace(AsyncClient=transport)
            )
        monkeypatch.setattr(runtime, "launch", launch)
        yield register


if __name__ == "__main__":
    raise SystemExit(asyncio.run(inside()))
