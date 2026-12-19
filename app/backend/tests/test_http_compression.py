"""Verify encoding before the HTTP client has a chance to decompress the response."""

import gzip
import random

import pytest
from fastapi import Request, Response
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse
from test_api import Browser

from http_compression import JsonEncoding


async def encode(body, value="gzip", *, enabled=True, status=200, headers=None):
    req = Request(
        {
            "type": "http",
            "headers": [] if value is None else [(b"accept-encoding", value.encode())],
        }
    )
    response = Response(
        body,
        status_code=status,
        headers=headers,
        media_type="application/json",
        background=BackgroundTask(lambda: None),
    )
    response.headers.append("Vary", "Origin")
    response.set_cookie("a", "one")
    response.set_cookie("b", "two")
    result = await JsonEncoding(enabled).encode(req, response)
    assert result is response and result.background is not None
    assert len(result.headers.getlist("set-cookie")) == 2
    assert "Origin" in result.headers.getlist("vary")
    assert int(result.headers["content-length"]) == len(result.body)
    return result


@pytest.mark.parametrize(
    ("size", "compressed"), [(1023, False), (1024, True), (1025, True)]
)
async def test_threshold(size, compressed):
    raw = b'"' + b"x" * (size - 2) + b'"'
    result = await encode(raw)
    assert result.status_code == 200
    assert "Accept-Encoding" in result.headers.getlist("vary")
    assert (result.headers.get("content-encoding") == "gzip") == compressed
    assert (gzip.decompress(result.body) if compressed else result.body) == raw


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "identity"),
        ("", "identity"),
        ("br", "identity"),
        ("*", "gzip"),
        ("gzip;q=0, *;q=1", "identity"),
        ("GZIP; q=0.1", "gzip"),
        ("br, gzip;q=0.5, identity;q=1", "identity"),
        ("gzip; q=0.1, *;q=0", "gzip"),
        ("identity;q=0, *;q=0.2", "gzip"),
        ("identity;q=0", "406"),
        ("*;q=0", "406"),
        ("gzip;q=0,identity;q=0", "406"),
        ("gzip;q=2", "identity"),
    ],
)
async def test_negotiation(value, expected):
    raw = ('"中文与公式 🌱\\n' + ("abcdefgh" * 200) + '"').encode()
    result = await encode(raw, value)
    if expected == "406":
        assert result.status_code == 406 and result.body == b""
    else:
        assert result.headers.get("content-encoding", "identity") == expected
        assert (
            gzip.decompress(result.body) if expected == "gzip" else result.body
        ) == raw


async def test_unprofitable_unsupported_or_failed_compression(monkeypatch):
    raw = random.Random(72).randbytes(1024)
    assert (await encode(raw)).body == raw
    only_gzip = "gzip, identity;q=0"
    assert gzip.decompress((await encode(raw, only_gzip)).body) == raw
    assert (await encode(b"{}", only_gzip)).status_code == 406
    assert (await encode(raw, only_gzip, enabled=False)).status_code == 406
    for status in (206, 403, 409, 422, 500):
        result = await encode(b" " * 2000, only_gzip, status=status)
        assert result.status_code == status and "content-encoding" not in result.headers
    assert (await encode(raw, headers={"Content-Encoding": "br"})).headers[
        "content-encoding"
    ] == "br"
    stream = StreamingResponse(iter([raw]), media_type="application/json")
    assert (
        await JsonEncoding(True).encode(
            Request({"type": "http", "headers": []}), stream
        )
        is stream
    )

    def fail(*args, **kw):
        raise OSError

    monkeypatch.setattr(gzip, "compress", fail)
    assert (await encode(raw)).body == raw
    assert (await encode(raw, only_gzip)).status_code == 406


def test_routes_and_raw_http_headers(tmp_path):
    with Browser(tmp_path) as ui:
        ui.confirm()
        b = ui.root()
        ui.ask(b, "中文 🌱\n$$x^2$$\n" * 300)
        url = "branches/" + b
        raw = (
            ui.http.get(url, headers={"Accept-Encoding": "identity"})
            .raise_for_status()
            .content
        )
        with ui.http.stream(
            "GET", url, headers={"Accept-Encoding": "gzip"}
        ) as response:
            packed = b"".join(response.iter_raw())
            assert response.headers["Content-Encoding"] == "gzip"
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["X-Frame-Options"] == "DENY"
            assert int(response.headers["Content-Length"]) == len(packed) < len(raw)
            assert gzip.decompress(packed) == raw
        assert (
            "Content-Encoding"
            not in ui.http.get(url, headers={"Range": "bytes=0-2"}).headers
        )
        for endpoint in (
            "settings",
            "capabilities",
            url + "/preview",
            "runs/not-found",
        ):
            res = ui.http.get(endpoint, headers={"Accept-Encoding": "*;q=0"})
            assert res.status_code != 406 and "Content-Encoding" not in res.headers
        assert ui.http.get(url, headers={"Accept-Encoding": "*;q=0"}).status_code == 406
        operation = ui.app.openapi()["paths"]["/api/v1/branches/{id}/sync"]["get"]
        assert {"X-Branch-Base", "X-Library-Id", "at", "mode"} <= {
            p["name"] for p in operation["parameters"]
        }
        assert "ApiErrorPayload" in str(operation["responses"]["422"])
