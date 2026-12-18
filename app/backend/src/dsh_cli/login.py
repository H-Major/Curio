"""Ephemeral official authorization and one-use import previews."""

import asyncio
import secrets
import time
from contextlib import suppress
from urllib.parse import urlsplit

from db import Fault, execution_context, require

from . import imports
from .client import Client
from .profiles import AUTH, BUSY, OFFICIAL, Route
from .runtime import Runtime


async def identify(s, credential=None, show_url=None):
    program = s.selected()
    runtime = Runtime(
        s.target,
        program,
        Route(kind="account"),
        credential,
        login="start" if show_url else "inspect",
    )
    client = Client(runtime)
    try:
        async with asyncio.timeout(300 if show_url else 35):
            await runtime.start()
            while True:
                await client.receive()
                if not client.events:
                    continue
                event = client.events.pop(0)
                require(client.ready and s.selected() == program, AUTH)
                if event["event"] == "url" and show_url:
                    parsed = urlsplit(event["url"])
                    require(
                        parsed.scheme == "https"
                        and parsed.netloc == "platform.deepseek.com"
                        and parsed.path == "/dsh/authorize",
                        AUTH,
                    )
                    show_url(event["url"])
                elif event["event"] == "identity":
                    if not credential:
                        doc = imports.read(runtime.home / "dsh/.credentials.yaml")
                        assert doc
                        credential = imports.grant(doc["records"][OFFICIAL])
                    require(credential, AUTH)
                    return imports.Item(
                        "dsh",
                        "account",
                        Route(kind="account"),
                        credential,
                        identity=s.settings.stamp(event["id"]),
                        masked=event["label"],
                        balance=event.get("balance"),
                    )
                else:
                    raise Fault(AUTH, 409)
    finally:
        await client.close()


class Login:
    def __init__(self, service):
        self.service = service
        self.task = None
        self.clear()

    def clear(self, state="idle"):
        self.status = state
        self.item = self.url = self.program = self.id = self.expires = self.add = None

    @property
    def pending(self):
        return self.status in ("pending", "ready")

    def state(self):
        if self.pending and self.expires and time.time() >= self.expires:
            self.clear("expired")
        return {
            "state": self.status,
            "login_id": self.id,
            "expires_at": self.expires,
            "url": self.url,
            "masked_identity": self.item.masked if self.item else None,
        }

    async def cancel(self):
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        self.clear()

    async def start(self, body):
        require(not self.pending, BUSY)
        await self.cancel()
        self.program = self.service.selected()
        self.status = "pending"
        self.add = body
        self.id = secrets.token_hex(16)
        self.expires = int(time.time()) + 300
        self.task = asyncio.create_task(self.wait(), context=execution_context())

    async def wait(self):
        try:
            async with asyncio.timeout(300):
                item = await identify(
                    self.service, show_url=lambda url: setattr(self, "url", url)
                )
                require(self.program == self.service.selected(), AUTH)
                self.item = item
                self.url = None
                self.status = "ready"
                await asyncio.Event().wait()
        except TimeoutError:
            self.clear("expired")
        except Exception:  # noqa: BLE001 - suppress sensitive details
            self.clear("failed")
