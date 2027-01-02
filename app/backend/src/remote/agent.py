"""Subprocess lifetime and the sole IPC reader for one generation."""

from __future__ import annotations

import asyncio
import os
import sys
from contextlib import suppress
from contextvars import Context
from dataclasses import replace
from pathlib import Path

import app_paths
from db import Fault, require, uid
from private_files import is_link

from .projection import FEATURES
from .wire import Frame, Kind, ReplayBudget, Stream, encode

_PROCESS_ENV = frozenset(
    (
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TMP",
        "TEMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "ALL_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    )
)


def executable():
    root = app_paths.app_root()
    name = "curio-link.exe" if sys.platform == "win32" else "curio-link"
    if app_paths.packaged():
        path = root / "runtime/remote" / name
    else:
        path = Path(os.getenv("CURIO_LINK_PATH") or (root / "app/remote/bin" / name))
    require(
        path.is_absolute() and path.is_file() and not is_link(path),
        "SIGNAL_UNAVAILABLE",
        503,
    )
    return path


def version():
    return {
        "wire_major": 1,
        "wire_minor": 0,
        "api_protocol_major": 1,
        "api_protocol_minor": 0,
        "app_version": app_paths.app_version(),
        "features": [*FEATURES, "p2p_ice_v1", "path_resume_v1"],
    }


class Agent:
    def __init__(self, owner):
        self.owner = owner
        self.generation = {"agent_generation": uid(), "identity_generation": uid()}
        self.process: asyncio.subprocess.Process | None = None
        self.reader: asyncio.Task | None = None
        self.tasks: set[asyncio.Task] = set()
        self.pending: dict[str, asyncio.Future] = {}
        self.streams: dict[tuple, Stream] = {}
        self.closing = False
        self.writing = asyncio.Lock()
        self.switches: dict[str, tuple[str, int, str, asyncio.Event]] = {}
        self.budgets: dict[str, ReplayBudget] = {}
        self.registrations: dict[str, dict] = {}

    async def start(self):
        self.process = await asyncio.create_subprocess_exec(
            str(executable()),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if k.upper() in _PROCESS_ENV},
        )
        self.reader = asyncio.create_task(self.read(), context=Context())
        nonce = uid()
        status, response = await self.call(
            "ipc.hello", {"instance_nonce": nonce, "version": version()}, 5
        )
        require(
            status == 200
            and response.get("password_login") is True
            and response["instance_nonce"] == nonce
            and response["agent_generation"] == self.generation["agent_generation"]
            and response["version"]["wire_major"] == 1
            and {"p2p_ice_v1", "path_resume_v1"}
            <= set(response["version"]["features"]),
            "WIRE_INCOMPATIBLE",
            426,
        )

    async def write(self, frame: Frame):
        # Capture the original object before waiting. Only that stream can
        # follow a verified epoch change, never a newly allocated grant.
        stream = self.streams.get((frame.link_id, frame.path_epoch, frame.stream_id))
        while True:
            async with self.writing:
                if self.closing or not self.process or not self.process.stdin:
                    raise ConnectionError
                switch = self.switches.get(frame.link_id)
                if not switch:
                    if frame.stream_id:
                        if stream:
                            if self.streams.get(stream.key) is not stream:
                                raise ConnectionError
                            frame = replace(frame, path_epoch=stream.key[1])
                        if frame.type not in (Kind.RESET, Kind.ACK):
                            if not stream or stream.dead:
                                raise ConnectionError
                            self.owner.check_link(frame.link_id, frame.path_epoch)
                    self.process.stdin.write(frame.pack())
                    await self.process.stdin.drain()
                    return
            # Never hold the shared pipe lock while one link is frozen.
            await switch[3].wait()

    async def path(self, current, data):
        link, epoch = data["link_id"], data["path_epoch"]
        binding = (data["attempt_id"], epoch, data["mode"])
        phase = data["phase"]
        async with self.writing:
            self.owner.check_link(link, current.epoch)
            pending = self.switches.get(link)
            if phase == "prepare":
                require(
                    epoch == current.epoch + 1
                    and (pending is None or pending[:3] == binding),
                    "REVISION_CONFLICT",
                )
                self.switches.setdefault(link, (*binding, asyncio.Event()))
            elif phase == "status":
                pass
            else:
                require(pending and pending[:3] == binding, "REVISION_CONFLICT")
                if phase == "commit":
                    require(
                        epoch in (current.epoch, current.epoch + 1), "REVISION_CONFLICT"
                    )
                    current.epoch, current.mode = epoch, data["mode"]
                    for key, stream in tuple(self.streams.items()):
                        if key[0] == link:
                            del self.streams[key]
                            stream.change_path(epoch, current.mode)
                            self.streams[stream.key] = stream
                else:
                    require(
                        (phase == "abort" and current.epoch + 1 == epoch)
                        or (phase == "activate" and current.epoch == epoch),
                        "REVISION_CONFLICT",
                    )
                    self.switches.pop(link)[3].set()
            return {
                "path_epoch": current.epoch,
                "mode": current.mode,
                "preparing": link in self.switches,
            }

    async def control(self, kind, data, **envelope):
        message = dict(type=kind, data={**data, **self.generation}, **envelope)
        await self.write(Frame(Kind.CONTROL, encode(message)))

    async def call(self, kind, data, timeout=30):
        key = uid()
        future = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(timeout):
                await self.control(kind, data, id=key)
                return await future
        except (TimeoutError, OSError):
            raise Fault("SIGNAL_UNAVAILABLE", 503) from None
        finally:
            self.pending.pop(key, None)

    async def request(self, method, path, body=None, **params):
        return await self.call(
            "ipc.request", dict(method=method, path=path, body=body or {}, **params)
        )

    async def process_request(self, msg):
        kind, data = msg["type"], msg["data"]
        try:
            status, body = await self.owner.handle(self, kind, data)
        except Fault as exc:
            status, body = exc.status, {"code": exc.code}
        except Exception:  # noqa: BLE001 - keep private storage and credential errors out of the IPC response.
            status, body = 422, {"code": "INVALID_FRAME"}
        if kind == "ipc.register" and status == 200 and data.get("resumable"):
            self.budgets.setdefault(data["link_id"], ReplayBudget())
        if kind not in ("ipc.event", "flow.wait", "flow.resume"):
            await self.control(
                "ipc.response",
                {"status": status, "body": body},
                id=uid(),
                reply_to=msg["id"],
            )

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine, context=Context())
        self.tasks.add(task)

        def done(f):
            self.tasks.discard(f)
            if (
                not f.cancelled()
                and f.exception()
                and not self.closing
                and self.process
                and self.process.stdin
            ):
                self.process.stdin.close()

        task.add_done_callback(done)
        return task

    def dispatch(self, msg):
        data = msg["data"]
        if any(data.get(k) != v for k, v in self.generation.items()):
            raise ValueError("stale IPC generation")
        if reply := msg.get("reply_to"):
            future = self.pending.get(reply)
            if not future or future.done():
                return
            if msg["type"] == "error":
                future.set_exception(Fault(data["code"], 503))
            elif msg["type"] == "ipc.response":
                future.set_result((data["status"], data.get("body")))
            else:
                raise ValueError("invalid response")
        elif len(self.tasks) > 2048:
            raise ValueError("busy")
        else:
            self.spawn(self.process_request(msg))

    async def read(self):
        assert self.process and self.process.stdout
        try:
            while not self.closing:
                frame = await Frame.read(self.process.stdout)
                if frame.type == Kind.CONTROL:
                    self.dispatch(frame.json())
                    continue
                key = (frame.link_id, frame.path_epoch, frame.stream_id)
                if frame.type in (Kind.ACK, Kind.RESET):
                    budget = self.budgets.get(frame.link_id)
                    if budget:
                        budget.confirm(frame)
                if stream := self.streams.get(key):
                    try:
                        stream.feed(frame)
                    except (ValueError, asyncio.QueueFull):
                        self.drop_stream(stream)
                        await self.write(
                            Frame(
                                Kind.RESET,
                                encode({"code": "INVALID_FRAME"}),
                                *key,
                                stream.tx + 1,
                            )
                        )
                elif frame.type == Kind.OPEN:
                    try:
                        self.open_inbound(frame)
                    except (Fault, ValueError, KeyError):
                        await self.write(
                            Frame(
                                Kind.RESET, encode({"code": "INVALID_FRAME"}), *key, 1
                            )
                        )
        except (
            OSError,
            EOFError,
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
            Fault,
        ):
            pass
        finally:
            self.disconnect()
            self.owner.lost(self)

    def open_inbound(self, frame):
        grant = self.owner.inbound.get(frame.link_id)
        if (
            not grant
            or grant.epoch != frame.path_epoch
            or frame.seq != 1
            or not frame.stream_id % 2
        ):
            raise Fault("ACCESS_REVOKED", 403)
        if (
            frame.stream_id in grant.opened
            or frame.stream_id <= grant.last_stream - 2048
        ):
            return
        grant.opened.add(frame.stream_id)
        grant.last_stream = max(frame.stream_id, grant.last_stream)
        if len(grant.opened) > 1024:
            grant.opened = {i for i in grant.opened if i > grant.last_stream - 2048}
        grant.last_active = self.owner.auth.clock()
        request = frame.json()
        stream = self.new_stream(
            frame.link_id, frame.path_epoch, frame.stream_id, grant.mode
        )
        stream.rx = 1

        async def serve():
            try:
                await self.owner.host.serve(grant, stream, request)
            except (OSError, Fault):
                pass
            finally:
                self.drop_stream(stream)

        stream.task = self.spawn(serve())

    def new_stream(self, link, epoch, index, mode):
        key: tuple[str, int, int] = (link, epoch, index)
        require(
            key not in self.streams and sum(k[0] == link for k in self.streams) < 64,
            "BUSY",
            503,
        )
        stream = self.streams[key] = Stream(
            self.write, *key, mode != "relay", self.budgets.get(link)
        )
        return stream

    async def write_reset(self, stream: Stream):
        await self.write(
            Frame(Kind.RESET, encode({"code": "CANCELLED"}), *stream.key, stream.tx + 1)
        )

    def drop_stream(self, stream):
        if self.streams.get(stream.key) is stream:
            self.streams.pop(stream.key)
        stream.stop()

    def drop_link(self, link):
        self.registrations.pop(link, None)
        self.budgets.pop(link, None)
        if pending := self.switches.pop(link, None):
            pending[3].set()
        for stream in tuple(self.streams.values()):
            if stream.key[0] == link:
                self.drop_stream(stream)

    def disconnect(self):
        self.closing = True
        self.budgets.clear()
        self.registrations.clear()
        for link in list(self.switches):
            self.drop_link(link)
        for stream in tuple(self.streams.values()):
            self.drop_stream(stream)
        for future in self.pending.values():
            if not future.done():
                future.set_exception(Fault("SIGNAL_UNAVAILABLE", 503))
        if self.process and self.process.stdin:
            self.process.stdin.close()

    async def close(self):
        if not self.closing and self.reader is not None:
            with suppress(Exception):
                await self.call("ipc.stop", {"reason": "shutdown"}, 1)
        self.disconnect()
        if self.process:
            try:
                await asyncio.wait_for(self.process.wait(), 5)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    self.process.kill()
                await self.process.wait()
        if self.reader:
            await asyncio.gather(self.reader, return_exceptions=True)
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
