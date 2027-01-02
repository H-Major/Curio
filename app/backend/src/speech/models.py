"""Pinned public artifacts. No user-supplied paths or URLs."""

import asyncio
import hashlib
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from contracts import Contract
from private_files import is_link

_REPO = (
    "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/"
    "resolve/2365baeacb507f821a0c8120fcee3d484dba7a07"
)


@dataclass(frozen=True)
class Artifact:
    name: str
    size: int
    digest: str
    sources: tuple[str, ...]


def sense_voice(name: str, size: int, digest: str):
    return Artifact(
        name,
        size,
        digest,
        (
            f"https://huggingface.co/{_REPO}/{name}",
            (
                "https://modelscope.cn/models/burgess123/sherpa-onnx-SenseVoice-Small-onnx/"
                f"resolve/463f5fb39a72fe2d85039a9b9fb87309271721ff/{name}"
            ),
        ),
    )


FILES = (
    sense_voice(
        "tokens.txt",
        315894,
        "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
    ),
    Artifact(
        "silero_vad.onnx",
        2327524,
        "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f",
        (
            "https://raw.githubusercontent.com/snakers4/silero-vad/v5.1.2/src/silero_vad/data/silero_vad.onnx",
            "https://modelscope.cn/models/pengzhendong/silero-vad/resolve/master/v5/silero_vad.onnx",
        ),
    ),
    sense_voice(
        "model.int8.onnx",
        239233841,
        "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    ),
)


class ModelStatus(Contract):
    transport: Literal["pcm-segments"] = "pcm-segments"
    state: Literal["missing", "downloading", "failed", "ready"]
    received: int
    total: int


def size(path: Path) -> int:
    if is_link(path.parent) or is_link(path):
        raise ValueError("Unsafe speech model path")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Unsafe speech model file")
    return info.st_size


def verified(path: Path, file: Artifact) -> bool:
    if size(path) != file.size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == file.digest


async def secure_request(request: httpx.Request):
    # The public repositories redirect large objects to their own CDNs.
    url = request.url
    if (
        url.scheme != "https"
        or url.port is not None
        or url.userinfo
        or (
            url.host
            not in {"huggingface.co", "modelscope.cn", "raw.githubusercontent.com"}
            and not url.host.endswith((".hf.co", ".huggingface.co", ".modelscope.cn"))
        )
    ):
        raise ValueError("Unexpected model origin")


async def transfer(client: httpx.AsyncClient, url: str, part: Path, file: Artifact):
    offset = size(part)
    if offset >= file.size:
        if await asyncio.to_thread(verified, part, file):
            return
        part.unlink()
        offset = 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    async with client.stream("GET", url, headers=headers) as response:
        response.raise_for_status()
        if response.status_code == 200:
            offset = 0
        elif response.status_code != 206 or response.headers.get("content-range") != (
            f"bytes {offset}-{file.size - 1}/{file.size}"
        ):
            raise ValueError("Invalid model range")
        if size(part) != offset and offset:
            raise ValueError("Changed partial file")
        with part.open("ab" if offset else "wb") as stream:
            async for block in response.aiter_bytes(65536):
                offset += len(block)
                if offset > file.size:
                    raise ValueError("Oversized model")
                stream.write(block)
    if offset != file.size:
        raise ValueError("Incomplete model")
    if not await asyncio.to_thread(verified, part, file):
        part.unlink()
        raise ValueError("Invalid model digest")


class ModelStore:
    def __init__(self, root: Path):
        self.root = root
        self.task: asyncio.Task | None = None
        self.failed = False

    def status(self) -> ModelStatus:
        total = sum(file.size for file in FILES)
        received = 0
        try:
            ready = True
            for file in FILES:
                if size(self.root / file.name) == file.size:
                    received += file.size
                else:
                    ready = False
                    received += min(file.size, size(self.root / (file.name + ".part")))
        except (OSError, ValueError):
            return ModelStatus(state="failed", received=0, total=total)
        state = "ready" if ready else "missing"
        if self.task:
            state = "downloading"
        elif self.failed:
            state = "failed"
        return ModelStatus(state=state, received=received, total=total)

    def start(self):
        if not self.task:
            self.failed = False
            self.task = asyncio.create_task(self._download())
        return self.status()

    async def _download(self):
        try:
            self.root.mkdir(mode=0o700, exist_ok=True)
            async with httpx.AsyncClient(
                follow_redirects=True,
                timeout=httpx.Timeout(30, connect=8),
                headers={"Accept-Encoding": "identity"},
                event_hooks={"request": [secure_request]},
            ) as client:
                for file in FILES:
                    path = self.root / file.name
                    if await asyncio.to_thread(verified, path, file):
                        continue
                    path.unlink(missing_ok=True)
                    part = self.root / (file.name + ".part")
                    for url in file.sources:
                        try:
                            await transfer(client, url, part, file)
                            part.replace(path)
                            break
                        except (httpx.HTTPError, ValueError):
                            continue
                    else:
                        self.failed = True
                        return
        except (OSError, ValueError, httpx.HTTPError, ImportError):
            self.failed = True
        finally:
            self.task = None

    async def cancel(self):
        task = self.task
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.task is task:
                self.task = None
        return self.status()

    def delete(self):
        for file in FILES:
            for name in (file.name, file.name + ".part"):
                path = self.root / name
                size(path)
                path.unlink(missing_ok=True)
        self.failed = False
        return self.status()
