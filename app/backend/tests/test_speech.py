"""AC-43. No network, model installation or hardware needed."""

import asyncio
import hashlib

import httpx
import pytest
from account_client import API, LOCAL
from test_identity_api import admin, denied, ok  # noqa: F401

from speech import models
from speech.service import Speech


def test_audio_boundary_and_revocation(admin, monkeypatch):  # noqa: F811
    reader = admin
    status = reader.get("/speech/model")
    assert status["state"] == "missing"
    assert status["transport"] == "segments-v2"
    headers = {
        "Origin": LOCAL,
        "X-CSRF-Token": reader.view["csrf_token"],
        "X-Session-Id": reader.view["session"]["id"],
        "Content-Type": "application/octet-stream",
    }

    def send(raw, **extra):
        return reader.client.post(
            API + "/speech/transcribe", headers=headers | extra, content=raw
        )

    denied(send(b"xx", **{"X-CSRF-Token": "bad"}), 403, "CSRF_INVALID")
    denied(send(b"xx", **{"Content-Type": "text/plain"}), 415, "VALIDATION_ERROR")
    denied(send(b"x"), 422, "VALIDATION_ERROR")
    denied(send(iter([bytes(600000), bytes(40001)])), 413, "PAYLOAD_TOO_LARGE")
    denied(send(b"xx"), 409, "STATE_CONFLICT")
    speech = admin.app.state.speech
    user = reader.view["user"]["id"]
    speech.active[user] = 2
    denied(send(b"xx"), 429, "RATE_LIMITED")
    denied(admin.api("DELETE", "/speech/model"), 409, "STATE_CONFLICT")
    speech.active.clear()

    received = []

    async def recognize(audio, check_live, timing):
        received.append(audio)
        check_live()
        if audio == b"xx":
            admin.clock.value += 901
        return "草稿"

    monkeypatch.setattr(speech, "recognize", recognize)
    response = send(b"ok")
    body = ok(response)
    assert body["text"] == "草稿"
    assert body["timing"].keys() == {"read_ms", "decode_ms", "queue_ms", "worker_ms"}
    assert response.headers["cache-control"] == "no-store"
    # A 20 ms Opus silence packet with encoder delay and end padding.
    opus = {"Content-Type": "application/vnd.curio.opus-v1"}
    packet = b"\x03\x00\xf8\xff\xfe"
    segment = (200).to_bytes(4, "little") + packet
    speech.active[user] = 1
    assert ok(send(segment, **opus))["text"] == "草稿"
    assert received == [b"ok", bytes(400)]
    assert speech.active[user] == 1
    speech.active["other"] = 3
    denied(send(segment, **opus), 429, "RATE_LIMITED")
    speech.active.clear()
    for bad in (
        segment[:-1],
        segment + packet,
        (320001).to_bytes(4, "little") + packet,
        segment[:4] + b"\x01\x00\x03",
    ):
        denied(send(bad, **opus), 422, "VALIDATION_ERROR")
    assert len(received) == 2
    denied(send(b"xx"), 401, "ACCESS_EXPIRED")
    assert not speech.active


async def test_pause_resume_digest_fallback_and_cleanup(tmp_path, monkeypatch):
    sample = b"a" * 65536 + b"bc"
    file = models.Artifact(
        "model",
        len(sample),
        hashlib.sha256(sample).hexdigest(),
        ("https://huggingface.co/model", "https://modelscope.cn/model"),
    )
    monkeypatch.setattr(models, "FILES", (file,))
    speech = Speech(tmp_path / "speech-models")
    store = speech.models
    started = asyncio.Event()

    class Partial(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield sample[:-2]
            started.set()
            await asyncio.Event().wait()

    calls = []

    def source(request):
        calls.append(request.url.host)
        if len(calls) == 1:
            return httpx.Response(200, stream=Partial())
        if len(calls) == 2:
            assert request.headers["range"] == "bytes=65536-"
            return httpx.Response(
                206, headers={"content-range": "bytes 65536-65537/65538"}, content=b"xx"
            )
        assert "range" not in request.headers
        return httpx.Response(200, content=sample)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        models.httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(source), **kw),
    )
    assert (await speech.manage("download")).state == "downloading"
    await asyncio.wait_for(started.wait(), 2)
    assert (await speech.manage("cancel")).received == 65536
    await speech.manage("download")
    assert store.task
    await store.task
    assert calls == ["huggingface.co", "huggingface.co", "modelscope.cn"]
    assert store.status().state == "ready"
    assert (store.root / file.name).read_bytes() == sample
    assert (await speech.manage("delete")).state == "missing"
    assert not list(store.root.iterdir())


async def test_do_not_follow_external_model_links(tmp_path):
    store = models.ModelStore(tmp_path / "speech-models")
    store.root.mkdir()
    target = tmp_path / "private"
    target.write_bytes(b"keep")
    link = store.root / models.FILES[0].name
    try:
        link.hardlink_to(target)
    except OSError:
        pytest.skip("hard links unavailable")
    assert store.status().state == "failed"
    with pytest.raises(ValueError):
        store.delete()
    assert target.read_bytes() == b"keep"


async def test_redirect_stays_on_model_hosts():
    with pytest.raises(ValueError):
        await models.secure_request(httpx.Request("GET", "https://other.invalid/model"))
