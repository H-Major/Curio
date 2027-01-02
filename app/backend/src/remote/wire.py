"""Wire v1. The inherited pipe is shared by all links and both directions."""

from __future__ import annotations

import asyncio
import json
import struct
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import IntEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from db import Fault, require

_HEADER = struct.Struct("!IBBH16sIIQ")
_ACK = struct.Struct("!QQ")
CHUNK = 16 * 1024
ZERO = str(UUID(int=0))


class Version(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    wire_major: int
    wire_minor: int = Field(ge=0)
    api_protocol_major: int = Field(ge=1)
    api_protocol_minor: int = Field(ge=0)
    app_version: str = Field(min_length=1)
    features: list[str]

    @field_validator("wire_major")
    @classmethod
    def check_wire(cls, n):
        if n != 1:
            raise ValueError("WIRE_INCOMPATIBLE")
        return n


class Kind(IntEnum):
    CONTROL = 1
    OPEN = 2
    HEADERS = 3
    DATA = 4
    FIN = 5
    RESET = 6
    ACK = 7


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def encode(obj) -> bytes:
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()


@dataclass(frozen=True, slots=True)
class Frame:
    type: Kind
    payload: bytes
    link_id: str = ZERO
    path_epoch: int = 0
    stream_id: int = 0
    seq: int = 0
    flags: int = 0

    def json(self):
        obj = json.loads(self.payload.decode(), object_pairs_hook=unique)
        if not isinstance(obj, dict):
            raise TypeError("invalid object")
        return obj

    def pack(self):
        if (
            len(self.payload) > 65536
            or self.type == Kind.DATA
            and len(self.payload) > CHUNK
        ):
            raise ValueError("oversize frame")
        return (
            _HEADER.pack(
                36 + len(self.payload),
                self.type,
                self.flags,
                0,
                UUID(self.link_id).bytes,
                self.path_epoch,
                self.stream_id,
                self.seq,
            )
            + self.payload
        )

    @classmethod
    async def read(cls, source: asyncio.StreamReader):
        size, tag, flags, reserved, raw, epoch, stream, seq = _HEADER.unpack(
            await source.readexactly(_HEADER.size)
        )
        kind = Kind(tag)
        if (
            reserved
            or size < 36
            or size > 65572
            or (flags and (kind != Kind.DATA or flags != 1))
            or (kind == Kind.DATA and size > 36 + CHUNK)
            or (kind == Kind.ACK and size != 52)
            or (kind in (Kind.ACK, Kind.CONTROL)) != (seq == 0)
            or (kind == Kind.CONTROL) != (stream == 0)
            or (not stream and (any(raw) or epoch))
            or (stream and (not any(raw) or not epoch))
        ):
            raise ValueError("invalid frame")
        return cls(
            kind,
            await source.readexactly(size - 36),
            str(UUID(bytes=raw)),
            epoch,
            stream,
            seq,
            flags,
        )


class ReplayBudget:
    """Bound the Go journal without blocking the shared IPC reader or ACKs."""

    def __init__(self):
        self.frames: dict[int, deque[tuple[int, int]]] = {}
        self.sizes: dict[int, int] = {}
        self.total = 0
        self.changed = asyncio.Event()

    async def reserve(self, stream: Stream, size: int):
        index = stream.key[2]
        # Keep room for a terminal frame and for cancellation across the link.
        while (
            self.total + size > (4 << 20) - 8192
            or self.sizes.get(index, 0) + size > (128 << 10) - 128
            or len(self.frames.get(index, ())) >= 96
            or index not in self.frames
            and len(self.frames) >= 63
        ):
            if stream.dead:
                raise ConnectionError
            self.changed.clear()
            await self.changed.wait()
        if stream.dead:
            raise ConnectionError
        self.total += size
        self.sizes[index] = self.sizes.get(index, 0) + size
        self.frames.setdefault(index, deque()).append((stream.tx + 1, size))

    def confirm(self, frame: Frame):
        index = frame.stream_id
        queue = self.frames.get(index)
        if not queue:
            return
        ack = _ACK.unpack(frame.payload)[0] if frame.type == Kind.ACK else None
        while queue and (ack is None or queue[0][0] <= ack):
            _, size = queue.popleft()
            self.total -= size
            self.sizes[index] -= size
            self.changed.set()
        if not queue:
            del self.frames[index], self.sizes[index]


class Stream:
    """One HTTP exchange or business WS. Never block the shared reader on a stream."""

    def __init__(
        self,
        write: Callable[[Frame], Awaitable[None]],
        link_id: str,
        epoch: int,
        stream: int,
        lan: bool,
        budget: ReplayBudget | None = None,
    ):
        self.write = write
        self.budget = budget
        self.key = (link_id, epoch, stream)
        self.window = 65536 if lan else CHUNK
        self.credit = self.window
        self.granted = self.window
        self.sent = self.used = self.buffered = 0
        self.tx = self.rx = 0
        self.acked = 0
        self.received_end = self.sent_end = self.dead = False
        self.input: asyncio.Queue[Frame | None] = asyncio.Queue(128)
        self.writable = asyncio.Event()
        self.paused = False
        self.deadlines: dict[asyncio.Timeout, float] = {}
        self.task: asyncio.Task | None = None

    def change_path(self, epoch: int, mode: str):
        self.key = (self.key[0], epoch, self.key[2])
        # Outstanding credit cannot be revoked when a smaller window takes over.
        self.window = CHUNK if mode == "relay" else 65536
        self.pause(False)

    def pause(self, waiting):
        if waiting == self.paused:
            return
        self.paused = waiting
        now = asyncio.get_running_loop().time()
        for timer in self.deadlines:
            if not timer.expired():
                when = timer.when()
                if waiting and when is not None:
                    self.deadlines[timer] = max(0, when - now)
                    timer.reschedule(None)
                elif not waiting:
                    timer.reschedule(now + self.deadlines[timer])

    def track(self, timer, seconds):
        self.deadlines[timer] = seconds
        if self.paused:
            timer.reschedule(None)

    def stop(self):
        if not self.dead:
            self.dead = True
            if self.budget:
                self.budget.changed.set()
            self.writable.set()
            self.pause(False)
            while not self.input.empty():
                self.input.get_nowait()
            self.input.put_nowait(None)

    def feed(self, frame: Frame):
        if self.dead:
            return
        if frame.type == Kind.ACK:
            seq, end = _ACK.unpack(frame.payload)
            if seq > self.tx or end > self.sent + 128 * 1024:
                raise ValueError("invalid acknowledgement")
            self.acked = max(self.acked, seq)
            self.credit = max(self.credit, end)
            self.writable.set()
            return
        if frame.type == Kind.RESET:
            self.stop()
            return
        if frame.seq <= self.rx:
            return
        if frame.seq != self.rx + 1 or self.received_end:
            raise ValueError("sequence")
        if frame.type == Kind.DATA:
            self.buffered += len(frame.payload)
            if self.used + self.buffered > self.granted:
                raise ValueError("window")
        self.rx = frame.seq
        self.received_end = frame.type == Kind.FIN
        self.input.put_nowait(frame)

    async def read(self) -> Frame:
        frame = await self.input.get()
        if frame is None or self.dead:
            raise ConnectionError
        if frame.type == Kind.DATA:
            self.buffered -= len(frame.payload)
            self.used += len(frame.payload)
        if frame.type in (Kind.DATA, Kind.FIN):
            self.granted = max(self.granted, self.used + self.window)
            await self.write(
                Frame(Kind.ACK, _ACK.pack(frame.seq, self.granted), *self.key)
            )
        return frame

    async def send(self, kind: Kind, payload: bytes = b"", flags: int = 0):
        if self.dead or self.sent_end and kind != Kind.RESET:
            raise ConnectionError
        if self.budget and kind != Kind.RESET:
            await self.budget.reserve(self, len(payload) + _HEADER.size)
        self.tx += 1
        self.sent_end = kind in (Kind.FIN, Kind.RESET)
        await self.write(Frame(kind, payload, *self.key, self.tx, flags))

    async def data(self, body: bytes, *, ws=False):
        if not body and ws:
            await self.send(Kind.DATA, b"", 1)
        offset = 0
        while offset < len(body):
            while self.sent >= self.credit:
                if self.dead:
                    raise ConnectionError
                self.writable.clear()
                await self.writable.wait()
            take = min(CHUNK, self.credit - self.sent, len(body) - offset)
            self.sent += take
            end = offset + take
            await self.send(Kind.DATA, body[offset:end], int(ws and end == len(body)))
            offset = end

    async def headers(self, status: int, headers: dict | None = None):
        await self.send(
            Kind.HEADERS, encode({"status": status, "headers": headers or {}})
        )

    async def response(self, status: int, body=None):
        raw = encode(body) if body is not None else b""
        await self.headers(
            status,
            {"content-type": "application/json", "content-length": str(len(raw))},
        )
        await self.data(raw)
        await self.send(Kind.FIN)

    async def object(self):
        raw = bytearray()
        while True:
            frame = await self.read()
            if frame.type == Kind.FIN:
                break
            require(
                frame.type == Kind.DATA
                and not frame.flags
                and len(raw) + len(frame.payload) <= CHUNK,
                "VALIDATION_ERROR",
                422,
            )
            raw.extend(frame.payload)
        result = json.loads(raw.decode(), object_pairs_hook=unique) if raw else {}
        if not isinstance(result, dict):
            raise Fault("VALIDATION_ERROR", 422)
        return result

    async def text(self, limit=16 * 1024):
        buf = bytearray()
        while True:
            frame = await self.read()
            if frame.type == Kind.FIN:
                return None
            if frame.type != Kind.DATA or len(buf) + len(frame.payload) > limit:
                raise ValueError("invalid websocket message")
            buf.extend(frame.payload)
            if frame.flags:
                return buf.decode()
