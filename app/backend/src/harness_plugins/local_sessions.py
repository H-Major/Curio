"""Read-only adapters for visible questions and answers in a single local project."""

import io
import json
import math
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from codex_programs.paths import local_path


@dataclass(frozen=True)
class Turn:
    question: str
    answer: str
    created: float
    completed: float
    model: str | None


@dataclass(frozen=True)
class Session:
    native_id: str
    title: str
    updated: float
    model: str | None
    count: int | None
    read: Callable[[], Iterable[Turn]]


def timestamp(value) -> float:
    try:
        if isinstance(value, str) and not value.isdecimal():
            dt = datetime.fromisoformat(value)
            return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).timestamp()
        seconds = float(value)
        if math.isfinite(seconds) and seconds > 0:
            while seconds >= 1e11:
                seconds /= 1000
            return seconds
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return 0


def matches(raw: str, directory: Path) -> bool:
    if not isinstance(raw, str) or not raw:
        return False
    try:
        path = Path(raw)
        return path == directory or local_path(path) == directory
    except (ValueError, OSError, RuntimeError):
        return False


def local_file(root: Path, path: Path) -> Path:
    target = local_path(path)
    if not target.is_relative_to(local_path(root)) or not target.is_file():
        raise ValueError("invalid local history file")
    return target


def json_lines(path: Path) -> Iterator[dict]:
    """Stream multi-frame logs. Skip an oversized embedded asset without buffering it."""
    import zstandard

    with ExitStack() as files:
        stream = files.enter_context(path.open("rb"))
        if path.suffix in (".zst", ".zstd"):
            reader = zstandard.ZstdDecompressor().stream_reader(
                stream, read_across_frames=True
            )
            stream = files.enter_context(io.BufferedReader(reader))
        limit = 16 * 1024 * 1024
        while line := stream.readline(limit):
            if len(line) == limit and not line.endswith(b"\n"):
                while line and not line.endswith(b"\n"):
                    line = stream.readline(limit)
                continue
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(record, dict):
                yield record
