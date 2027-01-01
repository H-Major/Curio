import asyncio
from time import perf_counter

from fastapi import APIRouter, Request

from contracts import Contract
from db import Fault, require
from identity.contracts import Empty

from .models import ModelStatus
from .opus import decode_opus
from .service import Speech, SpeechTiming, elapsed_ms

OPUS = "application/vnd.curio.opus-v1"


class Transcript(Contract):
    text: str
    timing: SpeechTiming


async def read_audio(request: Request, timing: SpeechTiming):
    start = perf_counter()
    content_type = request.headers.get("content-type")
    require(
        content_type in ("application/octet-stream", OPUS)
        and "content-encoding" not in request.headers,
        "VALIDATION_ERROR",
        415,
    )
    size = request.headers.get("content-length")
    if size is not None:
        require(
            size.isascii()
            and size.isdigit()
            and len(size) <= 10
            and int(size) <= 640000,
            "PAYLOAD_TOO_LARGE",
            413,
        )
    data = bytearray()
    async with asyncio.timeout(20):
        async for block in request.stream():
            require(len(data) + len(block) <= 640000, "PAYLOAD_TOO_LARGE", 413)
            data.extend(block)
    require(
        data and (size is None or len(data) == int(size)),
        "VALIDATION_ERROR",
        422,
    )
    timing.read_ms = elapsed_ms(start)
    if content_type == OPUS:
        start = perf_counter()
        pcm = await asyncio.to_thread(decode_opus, bytes(data))
        timing.decode_ms = elapsed_ms(start)
        return pcm
    require(not len(data) % 2, "VALIDATION_ERROR", 422)
    return bytes(data)


def register(api: APIRouter, speech: Speech):
    @api.get("/speech/model", response_model=ModelStatus)
    async def model():
        return speech.models.status()

    @api.post("/speech/model/download", response_model=ModelStatus)
    async def download(body: Empty):
        return await speech.manage("download")

    @api.post("/speech/model/cancel", response_model=ModelStatus)
    async def cancel(body: Empty):
        return await speech.manage("cancel")

    @api.delete("/speech/model", response_model=ModelStatus)
    async def delete():
        return await speech.manage("delete")

    @api.post("/speech/transcribe", response_model=Transcript)
    async def transcribe(request: Request):
        auth = request.app.state.identity
        who = request.scope["curio.principal"]

        def check_live():
            require(auth.same_entry(request.scope), "PERMISSION_DENIED", 403)
            auth.check_live(who)

        require(
            not speech.managing
            and speech.active[who.user_id] < 2
            and speech.active.total() < 4,
            "RATE_LIMITED",
            429,
        )
        timing = SpeechTiming()
        speech.active[who.user_id] += 1
        try:
            audio = await read_audio(request, timing)
            async with asyncio.timeout(60):
                text = await speech.recognize(audio, check_live, timing)
            check_live()
            return Transcript(text=text, timing=timing)
        except TimeoutError:
            raise Fault("SERVICE_UNAVAILABLE", 503) from None
        finally:
            speech.active[who.user_id] -= 1
            if not speech.active[who.user_id]:
                del speech.active[who.user_id]
