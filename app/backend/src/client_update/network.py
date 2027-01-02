"""Windows update routing for anonymous GitHub requests."""

import sys

import httpx
from httpx import AsyncHTTPTransport

from isolation.proxy import https_proxy_address

DIRECT = "curio_update_direct"
PROXY_FAILURES = (
    httpx.ProxyError,
    httpx.NetworkError,
    httpx.TimeoutException,
    httpx.RemoteProtocolError,
)


class ProxyInterrupted(httpx.TransportError):
    """The updater can retry this request directly."""


class _ProxyStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream, transport: AsyncHTTPTransport):
        self.stream = stream
        self.transport = transport

    async def __aiter__(self):
        try:
            async for chunk in self.stream:
                yield chunk
        except PROXY_FAILURES:
            raise ProxyInterrupted("Update proxy transfer failed") from None

    async def aclose(self):
        try:
            await self.stream.aclose()
        finally:
            await self.transport.aclose()


class _WindowsTransport(AsyncHTTPTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        address = None
        if url.scheme == "https" and not request.extensions.get(DIRECT):
            address = https_proxy_address(url.host, url.port or 443)
        if not address:
            return await super().handle_async_request(request)
        try:
            transport = AsyncHTTPTransport(proxy=address)
        except (ValueError, httpx.InvalidURL, ImportError):
            raise ProxyInterrupted("Invalid update proxy configuration") from None
        try:
            response = await transport.handle_async_request(request)
            assert isinstance(response.stream, httpx.AsyncByteStream)
        except BaseException as exc:
            await transport.aclose()
            if isinstance(exc, PROXY_FAILURES):
                raise ProxyInterrupted("Update proxy connection failed") from None
            raise
        response.stream = _ProxyStream(response.stream, transport)
        return response


def update_transport() -> httpx.AsyncBaseTransport | None:
    return _WindowsTransport() if sys.platform == "win32" else None
