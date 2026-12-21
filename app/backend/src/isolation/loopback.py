"""One authenticated operation, one bounded loopback OAuth callback."""

import asyncio
import re
import secrets
from contextlib import suppress
from urllib.parse import parse_qs

from db import Fault, require


class Callback:
    def __init__(
        self, ctx, path, *, allow_scope=False, expected_issuer: str | None = None
    ):
        require(not ctx.remote, "PERMISSION_DENIED", 403)
        self.ctx = ctx
        self.path = path
        self.allow_scope = allow_scope
        self.expected_issuer = expected_issuer
        self.state = None
        self.result = asyncio.get_running_loop().create_future()
        self.requests = set()

    async def bind(self, port=0):
        self.ctx.authorize()
        self.listener = await asyncio.start_server(
            self.incoming, "127.0.0.1", port, limit=8192, backlog=8
        )
        self.host = "127.0.0.1:" + str(self.listener.sockets[0].getsockname()[1])
        return "http://" + self.host + self.path

    async def close(self):
        self.state = None
        self.listener.close()
        for task in self.requests:
            task.cancel()
        await asyncio.gather(*self.requests, return_exceptions=True)
        await self.listener.wait_closed()

    async def wait(self, state):
        self.state = state
        try:
            code = await self.result
            self.ctx.authorize()
            require(code, "LOGIN_REQUIRED", 403)
            return code
        finally:
            self.state = None
            self.listener.close()

    def incoming(self, reader, writer):
        if len(self.requests) >= 8:
            writer.close()
            return
        task = asyncio.create_task(self.receive(reader, writer))
        self.requests.add(task)
        task.add_done_callback(self.requests.discard)

    def consume(self, data):
        first, *headers = data[:-4].decode("ascii").split("\r\n")
        wire = re.fullmatch(
            r"GET " + re.escape(self.path) + r"\?([!-~]+) HTTP/1\.1", first
        )
        if not wire or not self.state or self.result.done() or len(headers) > 64:
            return False
        values = {}
        for line in headers:
            name, colon, value = line.partition(":")
            name = name.lower()
            if (
                not colon
                or name in values
                or not re.fullmatch(r"[a-z0-9-]+", name)
                or name.startswith(("x-forwarded", "proxy-"))
                or name
                in {
                    "forwarded",
                    "x-real-ip",
                    "x-curio-remote",
                    "cf-connecting-ip",
                    "via",
                    "transfer-encoding",
                    "content-length",
                    "authorization",
                    "upgrade",
                }
            ):
                return False
            values[name] = value.strip()
        if values.get("host") != self.host or "#" in wire[1] or "\\" in wire[1]:
            return False
        params = parse_qs(
            wire[1],
            strict_parsing=True,
            keep_blank_values=True,
            max_num_fields=5 if self.expected_issuer else 4,
        )
        if any(len(v) != 1 for v in params.values()) or not secrets.compare_digest(
            params.get("state", [""])[0].encode(), self.state.encode()
        ):
            return False
        if self.allow_scope:
            params.pop("scope", None)
        # RFC 9207. Compare the decoded identifier exactly, on both success
        # and error. Never derive an endpoint from browser-supplied data.
        issuer = params.pop("iss", None)
        if issuer is not None and (
            not self.expected_issuer or issuer != [self.expected_issuer]
        ):
            return False
        if "error" in params and params.keys() <= {
            "state",
            "error",
            "error_description",
        }:
            code = None
        elif params.keys() == {"state", "code"} and re.fullmatch(
            r"[!-~]{1,4096}", params["code"][0]
        ):
            code = params["code"][0]
        else:
            return False
        self.ctx.authorize()
        self.result.set_result(code)
        return True

    async def receive(self, reader, writer):
        accepted = False
        try:
            async with asyncio.timeout(3):
                accepted = self.consume(await reader.readuntil(b"\r\n\r\n"))
        except (ValueError, Fault, OSError, EOFError, asyncio.LimitOverrunError):
            pass
        finally:
            with suppress(OSError, RuntimeError):
                writer.write(response(accepted))
            writer.close()


def response(accepted):
    # Never reflect provider data or send the CLI's redirect (which may carry tokens).
    status = "200 OK" if accepted else "400 Bad Request"
    nonce = secrets.token_urlsafe(16)
    message = (
        "请返回 CurioTree 查看授权结果。可以关闭此页。"
        if accepted
        else "授权链接无效。请返回 CurioTree，取消未完成的授权后重新登录。请勿刷新或分享此页。"
    )
    script = "history.replaceState(null,'',location.pathname);"
    if accepted:
        script += "window.close();"
    return (
        f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
        "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
        f"Content-Security-Policy: default-src 'none'; script-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'\r\n"
        "Connection: close\r\n\r\n<!doctype html><html lang=zh-CN><title>CurioTree</title>"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<p>{message}</p><script nonce="{nonce}">{script}</script></html>'
    ).encode()
