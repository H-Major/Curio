import asyncio

from fastapi import APIRouter, Request

from contracts import Contract
from db import Fault, require
from identity.contracts import Empty

from .models import ModelStatus
from .service import Speech


class Transcript(Contract):
    text: str


async def pcm(request: Request):
    require(
        request.headers.get("content-type") == "application/octet-stream"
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
        data and not len(data) % 2 and (size is None or len(data) == int(size)),
        "VALIDATION_ERROR",
        422,
    )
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
            and who.user_id not in speech.active
            and len(speech.active) < 4,
            "RATE_LIMITED",
            429,
        )
        speech.active.add(who.user_id)
        try:
            audio = await pcm(request)
            async with asyncio.timeout(60):
                text = await speech.recognize(audio, check_live)
            check_live()
            return Transcript(text=text)
        except TimeoutError:
            raise Fault("SERVICE_UNAVAILABLE", 503) from None
        finally:
            speech.active.discard(who.user_id)
