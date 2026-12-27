"""Private worker for a single generation of the development backend."""

import asyncio
import contextlib
import json
import os
import socket
import sys
from collections.abc import Callable
from importlib import import_module

from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

from api import build
from db import Settings
from frontend import DevelopmentFrontend
from identity.storage import StorageError
from listeners import DEVELOPMENT_HOST, LaunchError, LocalSite, LocalTLS, serve
from local_https import ManagedHTTPS, manual, tunnel_port


async def accept_shared(listener: socket.socket):
    """Wait for readiness off-loop; accept only while this generation is alive."""
    import select

    while True:
        # A bounded wait also lets the executor drain when the worker exits.
        ready, _, _ = await asyncio.to_thread(select.select, [listener], [], [], 0.5)
        if not ready:
            continue
        try:
            client, address = listener.accept()
        except (BlockingIOError, ConnectionAbortedError, ConnectionResetError):
            continue
        client.setblocking(False)
        return client, address


def windows_loop(listeners):
    # Duplicated Winsock handles share one kernel object, which cannot move
    # from a departing worker's IOCP to the next worker's completion port.
    windows = import_module("asyncio.windows_events")

    class ReloadProactor(windows.IocpProactor):
        def accept(self, listener):
            if listener in listeners:
                return asyncio.create_task(accept_shared(listener))
            return super().accept(listener)

    # All connected sockets, private listeners, pipes and subprocesses retain
    # the ordinary Proactor implementation.
    return windows.ProactorEventLoop(ReloadProactor())


def busy(app: FastAPI) -> bool:
    """Read on the event loop. A WS lease alone must not delay a restart."""
    workspaces = app.state.workspaces
    registry = workspaces.registry
    gateway = app.state.gateway
    programs = gateway.programs
    if (
        workspaces.tasks
        or registry.closing
        or registry.blocked
        or gateway.transfers
        or gateway.tasks.active
        or gateway.tasks.retiring
        or gateway.connections.active
        or any(flow.pending for flow in gateway.connections.flows.values())
        or programs.blocked
        or programs.discovering
        or any(not task.done() for task in programs.tasks.values())
        or any(not task.done() for task in programs.acceptance.work.values())
        or (
            programs.automatic
            and any(not task.done() for task in programs.automatic.work.values())
        )
        or app.state.identity.change_gate.locked()
        or app.state.identity.store.gate.locked()
    ):
        return True
    for slot in registry.slots.values():
        if not slot.future.done():
            return True
        if (
            not slot.future.cancelled()
            and not slot.future.exception()
            and slot.future.result().busy()
        ):
            return True
    return False


class TrackRequests:
    """Include auth, administration and the entire upload/download lifetime."""

    def __init__(self, app: ASGIApp, *, control: "Control"):
        self.app = app
        self.control = control

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        self.control.requests += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.control.requests -= 1


class Control:
    """P prepares a reload, C cancels it, R commits. V drains after Vite exits.

    Commands are single bytes on the private pipe. Only the latest reload
    decision matters. An explicit stop or EOF takes priority over all of them.
    """

    def __init__(self, app: FastAPI, notify: Callable[[str], None]):
        self.app = app
        self.notify = notify
        self.requests = 0
        self.action = b""
        self.waiting = False

    def stopping(self) -> bool:
        try:
            commands = os.read(0, 4096)
        except BlockingIOError:
            commands = None
        except OSError:
            commands = b""
        if commands == b"" or (commands and b"S" in commands):
            return True  # EOF or explicit stop
        if commands:
            self.action = commands[-1:]
            if self.action == b"V":
                self.app.state.frontend.invalidate()
        if not self.action or self.action == b"C":
            self.waiting = False
            return False
        if self.requests or busy(self.app):
            # Work may have arrived while the parent rechecked migrations.
            # Request another preflight after it drains, including newer edits.
            if self.action == b"R":
                self.action = b"P"
                self.notify("resumed")
            if not self.waiting:
                self.notify("busy")
                self.waiting = True
            return False
        if self.action == b"P":
            self.action = b""
            self.waiting = False
            self.notify("idle")
            return False
        if self.action not in {b"R", b"V"}:
            return False
        # No await between the last idle check and closing admission in Boundary.
        self.app.state.ready = False
        self.app.state.gateway.realtime.shutdown()
        self.app.state.frontend.invalidate()
        return True


def run():
    pipe = sys.stdout
    sys.stdout = sys.stderr

    def notify(message: str):
        with contextlib.suppress(BrokenPipeError):
            print(message, file=pipe, flush=True)

    if "--preload" in sys.argv:
        # Imports only. Do not open listeners, construct the app or issue a
        # setup code until the supervisor has reaped the previous generation.
        notify("imported")
    line = sys.stdin.buffer.readline(65536)
    if not line:
        return  # Superseded edit or supervisor shutdown before activation.
    config = json.loads(line)
    os.set_blocking(0, False)
    cfg = Settings(**config["settings"])
    ports = [cfg.port]
    if port := tunnel_port(cfg):
        ports.append(port)
    with contextlib.ExitStack() as stack:
        listeners = []
        for handle, port in zip(config["sockets"], ports, strict=True):
            sock = stack.enter_context(
                socket.fromshare(bytes.fromhex(handle))
                if sys.platform == "win32"
                else socket.socket(fileno=handle)
            )
            if sock.getsockname() != ("127.0.0.1", port):
                raise ValueError
            listeners.append(sock)
        if len(set(ports)) != len(ports):
            raise ValueError
        local = listeners[0]
        tunnel = listeners[1] if len(listeners) == 2 else None
        managed = None
        if not cfg.https:
            site = LocalSite(DEVELOPMENT_HOST)
        elif manual("development"):
            site = LocalTLS.load("development")
        else:
            managed = ManagedHTTPS(cfg.data, "development")
            site = managed.load(active_only=True)
            managed.attach(site)
        frontend = DevelopmentFrontend(**config["upstream"])

        def setup(code: str):
            if config["interactive"]:
                notify("setup " + code)

        app = build(
            settings=cfg,
            frontend=frontend,
            display_setup=setup,
            tunnel_configured=tunnel is not None,
        )
        control = Control(app, notify)
        app.add_middleware(TrackRequests, control=control)
        try:
            asyncio.run(
                serve(
                    app,
                    local,
                    tunnel,
                    site,
                    lambda: notify("ready"),
                    control.stopping,
                    renew=managed.renew if managed else None,
                ),
                loop_factory=(
                    (lambda: windows_loop(listeners))
                    if sys.platform == "win32"
                    else None
                ),
            )
        except StorageError:
            notify("storage")
            sys.exit(1)
        except LaunchError:
            notify("unavailable")
            sys.exit(1)


if __name__ == "__main__":
    run()
