"""Loopback-only browser fixtures. Use a new HOME, NSS database and data root each run."""

import asyncio
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

from api import build
from db import Settings
from identity.security import token
from listeners import LocalSite, LocalTLS, bind, local_origin, serve
from playwright.async_api import async_playwright
from test_listeners import issue


class Clock:
    offset = 0

    def __call__(self):
        return time.time() + self.offset


def browser_environment(home):
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "PATH": os.environ["PATH"],
        "LANG": "C.UTF-8",
    }


@asynccontextmanager
async def isolated_browser(
    directory, ca, *, public_entry=None, font=None, extra_ca=None
):
    if platform.system() != "Linux":
        raise RuntimeError("Use Linux/WSL2 for the isolated browser profile.")
    home = directory / "browser"
    home.mkdir(mode=0o700)
    if font is not None:
        fonts = home / ".local/share/fonts"
        fonts.mkdir(mode=0o700, parents=True)
        (fonts / Path(font).name).symlink_to(Path(font).resolve(strict=True))
    issuers = {}
    if ca is not None:
        issuers["curio-test"] = ca
    if extra_ca is not None:
        issuers["curio-dev"] = extra_ca
    if public_entry:
        issuers["curio-public-test"] = directory / "public" / "ca"
    if issuers:
        if not shutil.which("certutil"):
            raise RuntimeError("Install libnss3-tools for the HTTPS browser fixtures.")
        trust = home / ".pki/nssdb"
        trust.mkdir(mode=0o700, parents=True)
        certutil = ["certutil", "-d", "sql:" + str(trust)]
        await asyncio.to_thread(
            subprocess.run, [*certutil, "-N", "--empty-password"], check=True
        )
        for name, path in issuers.items():
            await asyncio.to_thread(
                subprocess.run,
                [*certutil, "-A", "-t", "C,,", "-n", name, "-i", str(path)],
                check=True,
            )
    args = []
    if public_entry:
        host, port = public_entry
        if not re.fullmatch(r"[a-z0-9.-]+\.invalid", host) or not 0 < port < 65536:
            raise ValueError("Only a synthetic loopback tunnel is supported")
        args.append(f"--host-resolver-rules=MAP {host} 127.0.0.1:{port}")
    env = browser_environment(home)
    async with async_playwright() as pw:
        # Verify the real certificate with a private trust store. No --ignore-*
        # option, request replay, pre-filled session storage or cookie injection.
        browser = await pw.chromium.launch(env=env, args=args)
        try:
            yield browser
        finally:
            await browser.close()


@asynccontextmanager
async def tunnel_relay(edge, upstream, tls):
    """Synthetic public HTTPS/WSS to the dedicated loopback socket."""
    active = set()

    async def pipe(source, destination):
        try:
            while data := await source.read(65536):
                destination.write(data)
                await destination.drain()
        except (ConnectionError, ssl.SSLError):
            pass
        finally:
            destination.close()

    async def connect(reader, writer):
        task = asyncio.current_task()
        active.add(task)
        try:
            local, service = await asyncio.open_connection("127.0.0.1", upstream)
            await asyncio.gather(pipe(reader, service), pipe(local, writer))
        except ConnectionError:
            pass  # A real launcher may be between runs.
        finally:
            # Chromium may keep a preconnected TLS socket open until its
            # own context closes. The fixture exits before that context.
            writer.transport.abort()
            active.discard(task)

    relay = await asyncio.start_server(connect, sock=edge, ssl=tls)
    try:
        yield
    finally:
        relay.close()
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        await relay.wait_closed()


class Instance:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.clock = Clock()
        self.codes = []
        self.password = token()
        self.email = "admin@example.org"
        self.base = ""

    async def page(self, width=1280, height=900, **options):
        context = await self.browser.new_context(
            viewport={"width": width, "height": height},
            is_mobile=width < 600,
            has_touch=width < 600,
            locale="zh-CN",
            **options,
        )
        context.set_default_timeout(9000)
        return await context.new_page()

    @asynccontextmanager
    async def mount(self, port=45783, *, tunnel=None, strict=False):
        with bind(port, strict=strict) as local:
            port = local.getsockname()[1]
            self.base = local_origin("localhost", port, https=self.tls.https)
            cfg = Settings(
                data=self.tmp / "instance",
                provider="fake",
                port=port,
                https=self.tls.https,
            )
            self.app = build(
                settings=cfg,
                clock=self.clock,
                display_setup=self.codes.append,
                tunnel_configured=tunnel is not None,
            )
            ready, done = asyncio.Event(), asyncio.Event()
            task = asyncio.create_task(
                serve(self.app, local, tunnel, self.tls, ready.set, done.is_set)
            )
            try:
                await asyncio.wait_for(ready.wait(), 20)
                yield self
            finally:
                done.set()
                await asyncio.wait_for(task, 25)


@asynccontextmanager
async def instance(*, public_entry=None, font=None, https=True):
    if public_entry and not https:
        raise ValueError("HTTP browser fixtures only support local access")
    with tempfile.TemporaryDirectory(prefix="curio-ui-") as directory:
        tmp = Path(directory)
        fixture = Instance(tmp)
        values = {k: v for k, v in os.environ.items() if not k.startswith("CURIO_")}
        if https:
            values.update(issue(tmp), CURIO_HTTPS="on")
        values["CURIO_DATA"] = str(tmp / "instance")
        with patch.dict(os.environ, values, clear=True):
            fixture.tls = LocalTLS.load() if https else LocalSite("localhost")
            if public_entry:
                public = tmp / "public"
                public.mkdir(mode=0o700)
                issue(public, names=(public_entry[0],))
                fixture.public_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                fixture.public_tls.load_cert_chain(public / "cert", public / "key")
            async with isolated_browser(
                tmp, tmp / "ca" if https else None, public_entry=public_entry, font=font
            ) as fixture.browser:
                yield fixture


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


async def authenticate(page, email, password, remember=True):
    await page.locator("#email").fill(email)
    await page.locator("#password").fill(password)
    await page.get_by_role("checkbox", name="保持登录").set_checked(remember)
    accepted = asyncio.Event()

    def authenticated(packet):
        if json.loads(packet).get("type") == "auth.ok":
            accepted.set()

    def connected(socket):
        if socket.url.endswith("/api/v1/ws"):
            socket.on("framereceived", authenticated)

    # The public login handoff also opens the HMR socket.
    page.on("websocket", connected)
    try:
        await button(page, "登录").click()
        await asyncio.wait_for(accepted.wait(), 30)
    finally:
        page.remove_listener("websocket", connected)
    await page.locator(
        "[data-testid=sidebar-settings-section], [data-sidebar-trigger]"
    ).first.wait_for()


async def setup(ui, page):
    await page.goto(ui.base + "/app")
    await page.locator("#setup-code").fill(ui.codes[0])
    await page.locator("#email").fill(ui.email)
    await page.locator("#password").fill(ui.password)
    await page.locator("#password-confirm").fill(ui.password)
    await button(page, "创建管理员账号").click()
    await page.wait_for_url(ui.base + "/login")
    await page.get_by_text("管理员账号已创建，请登录。").wait_for()
