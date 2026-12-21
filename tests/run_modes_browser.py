"""Disposable Linux/WSL2 checkout. Exercise real Vite, authenticated WS and one live DB."""

import asyncio
import contextlib
import os
import pty
import re
import shutil
import signal
import socket
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from account_browser import home, private_question
from browser_instance import Instance, authenticate, button, isolated_browser, setup
from playwright.async_api import expect
from test_listeners import issue

from db import ROOT
from main import read_state


def port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def until(condition, timeout=40):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.1)


def copy_sources(tmp):
    app = tmp / "checkout/app"
    backend = app / "backend"
    frontend = app / "frontend"
    for folder in ["src", "system_migrations", "migrations"]:
        shutil.copytree(
            ROOT / folder,
            backend / folder,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    shutil.copy(ROOT / "alembic.ini", backend)
    original = ROOT.parent / "frontend"
    for folder in ["src", "public", "dist", "node_modules"]:
        shutil.copytree(
            original / folder,
            frontend / folder,
            symlinks=True,
            ignore=shutil.ignore_patterns(".vite", ".vite-dev", ".vite-temp"),
        )
    for pattern in [
        "*.ts",
        "*.mjs",
        "package.json",
        "pnpm-lock.yaml",
        "index.html",
        "tsconfig*.json",
    ]:
        for file in original.glob(pattern):
            shutil.copy(file, frontend)
    return backend


def identity(data: Path):
    (workspace,) = (data / "users").glob("*/learning.sqlite3")
    with contextlib.closing(
        sqlite3.connect(workspace.as_uri() + "?mode=ro", uri=True)
    ) as db:
        user, library = db.execute(
            "select owner_id,library_id from catalog_state"
        ).fetchone()
    return (
        user,
        library,
        workspace.stat().st_ino,
        (data / "system.sqlite3").stat().st_ino,
    )


class Site(Instance):
    def __init__(self, tmp):
        super().__init__(tmp)
        self.data = tmp / "data"
        self.run = self.data / ".launcher"
        self.backend = copy_sources(tmp)
        self.frontend = self.backend.parent / "frontend"
        # Slow the disposable Fake only so a save lands during a real streamed run.
        fake = self.backend / "src/providers.py"
        fake.write_text(
            fake.read_text().replace("self.delay = 0.015", "self.delay = 0.6")
        )
        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("CURIOTREE_", "PYTHONPATH"))
        }
        self.env.update(issue(tmp))
        dev = tmp / "dev"
        dev.mkdir()
        self.env.update(
            {
                k.replace("_TLS_", "_DEV_TLS_"): v
                for k, v in issue(dev, names=("curiotree-dev.localhost",)).items()
            }
        )
        self.env.update(
            HOME=str(tmp),
            CURIOTREE_DATA=str(self.data),
            CURIOTREE_PROVIDER="fake",
            CURIOTREE_NO_OPEN="1",
            CURIOTREE_STRICT_PORT="1",
            CURIOTREE_PORT=str(port()),
            CURIOTREE_DEV_PORT=str(port()),
            CURIOTREE_TUNNEL_PORT=str(port()),
        )
        self.dev = "https://curiotree-dev.localhost:" + self.env["CURIOTREE_DEV_PORT"]
        self.prod = "https://localhost:" + self.env["CURIOTREE_PORT"]

    def ready(self):
        return read_state(self.run).get("ready")

    @contextlib.asynccontextmanager
    async def start(self, mode):
        self.base = self.dev if mode == "development" else self.prod
        read, terminal = pty.openpty()
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "src/main.py",
            "--mode",
            mode,
            cwd=self.backend,
            env=self.env,
            stdin=terminal,
            stdout=terminal,
            stderr=terminal,
        )
        os.close(terminal)
        try:
            await until(lambda: self.ready() or process.returncode is not None)
            assert process.returncode is None, "service failed during startup"
            state = read_state(self.run)
            assert state["mode"] == mode and bool(state["tunnel_port"]) == (
                mode == "production"
            )
            if not self.codes:
                init = re.search(rb"[A-Za-z0-9_-]{43}", os.read(read, 4096))
                assert init
                self.codes.append(init[0].decode())
            print(mode, "ready", flush=True)
            yield state
        finally:
            if process.returncode is None:
                process.send_signal(signal.SIGINT)
            await asyncio.wait_for(process.wait(), 50)
            os.close(read)
            assert not read_state(self.run)


async def check_mock(ui):
    # A real second Vite must not issue business HTTP/WS requests to either site.
    mock_port = port()
    site = f"http://127.0.0.1:{mock_port}"
    process = await asyncio.create_subprocess_exec(
        "pnpm",
        "dev",
        "--port",
        str(mock_port),
        "--strictPort",
        cwd=ui.frontend,
        env=ui.env,
        start_new_session=True,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    page = await ui.page()
    requests = []
    try:

        def listening():
            assert process.returncode is None
            with socket.socket() as probe:
                return probe.connect_ex(("127.0.0.1", mock_port)) == 0

        await until(listening, 20)
        page.on("request", lambda req: requests.append(urlsplit(req.url)))
        page.on("websocket", lambda ws: requests.append(urlsplit(ws.url)))
        await page.goto(site)
        await page.get_by_test_id("sidebar-settings-section").first.wait_for(
            state="attached", timeout=30000
        )
        assert "模拟" in await page.title()
        assert all(
            url.netloc == urlsplit(site).netloc and not url.path.startswith("/api/")
            for url in requests
            if url.scheme in ("http", "https", "ws", "wss")
        )
        print("independent Mock OK", flush=True)
    finally:
        await page.context.close()
        if process.returncode is None:
            os.killpg(process.pid, signal.SIGTERM)
        await asyncio.wait_for(process.wait(), 15)


async def exercise(ui):
    page = await ui.page()
    page.set_default_timeout(30000)
    sockets = []
    blocked = []
    page.on("websocket", lambda ws: sockets.append(urlsplit(ws.url).path))
    page.on(
        "response",
        lambda r: (
            blocked.append((r.status, urlsplit(r.url).path))
            if r.status >= 400 and not urlsplit(r.url).path.startswith("/api/")
            else None
        ),
    )
    text = "开发环境的验证问题"
    async with ui.start("development") as first:
        try:
            await setup(ui, page)
            await authenticate(page, ui.email, ui.password)
            await home(page)
        finally:
            if blocked:
                print("Failed resources", blocked[:6])
        assert not blocked
        assert "开发" in await page.title()
        assert "/__dev/hmr" in sockets and "/api/v1/ws" in sockets
        db = identity(ui.data)
        print("login and two sockets OK", flush=True)
        await check_mock(ui)
        await page.bring_to_front()
        await page.evaluate("window.kept = true")
        css = ui.frontend / "src/style.css"
        css.write_text(
            css.read_text() + "\n:root { outline-offset: 13px !important; }\n"
        )
        await expect(page.locator("html")).to_have_css(
            "outline-offset", "13px", timeout=15000
        )
        brand = ui.frontend / "src/components/layout/BrandBadge.vue"
        brand.write_text(
            brand.read_text().replace(
                'data-testid="brand-icon"',
                'data-checked="yes" data-testid="brand-icon"',
            )
        )
        await page.locator('[data-checked="yes"]').first.wait_for(state="attached")
        assert await page.evaluate("window.kept") and sockets.count("/api/v1/ws") == 1
        print("CSS and Vue HMR OK", flush=True)
        path = urlsplit(await private_question(page, text)).path
        source = ui.backend / "src/api.py"
        original = source.read_text()
        source.write_text(original + "\ninvalid source\n")
        await asyncio.sleep(1.5)
        assert ui.ready() and read_state(ui.run) == first
        field = page.get_by_label("输入问题", exact=True).first
        await field.fill("未提交的输入")
        await asyncio.sleep(1)
        source.write_text(original + "\n# first save\n")
        source.write_text(original + "\n# second save\n")
        await until(lambda: not ui.ready())
        await until(ui.ready)
        assert read_state(ui.run) == first and db == identity(ui.data)
        await until(lambda: sockets.count("/api/v1/ws") >= 2)
        await expect(field).to_have_value("未提交的输入")
        await field.fill("")
        await field.blur()
        await until(lambda: sockets.count("/__dev/hmr") >= 2)
        await page.get_by_text(text, exact=True).first.wait_for()
        print("backend restart and recovery OK", flush=True)
        await page.goto("about:blank")
    async with ui.start("production"):
        await page.goto(ui.prod + "/")
        await authenticate(page, ui.email, ui.password)
        await page.goto(ui.prod + path)
        await page.get_by_text(text, exact=True).first.wait_for()
        assert db == identity(ui.data)
        assert "开发" not in await page.title()
        assert (
            await page.evaluate("fetch('/__dev/@vite/client').then(r=>r.status)") == 404
        )
        await page.goto(ui.prod + "/")
        await home(page)
        # Confirmation was saved against this user's existing account.
        await expect(button(page, "确认当前组合")).to_have_count(0)
        await page.get_by_label("输入问题", exact=True).first.fill("生产环境的验证问题")
        await button(page, "发送问题").click()
        await page.get_by_text("递归 🌱 是用更小的同类问题来求解。").first.wait_for()
        second = urlsplit(page.url).path
        await page.goto("about:blank")
    async with ui.start("development"):
        await page.goto(ui.dev + second)
        await page.get_by_text("生产环境的验证问题", exact=True).first.wait_for()
        assert identity(ui.data) == db
        await home(page)
        await page.get_by_label("输入问题", exact=True).first.fill("重载期间的验证问题")
        await button(page, "发送问题").click()
        replies = page.get_by_text("递归 🌱 是用更小的同类问题来求解。", exact=True)
        await page.get_by_text("重载期间的验证问题", exact=True).first.wait_for()
        await page.get_by_text("递归 🌱", exact=False).nth(1).wait_for()
        source.write_text(original + "\n# save while streaming\n")
        await asyncio.sleep(1)
        assert ui.ready()
        await expect(replies).to_have_count(2, timeout=10000)
        await until(lambda: not ui.ready())
        await until(ui.ready)
        print("stream drained before restart OK", flush=True)
        await page.goto("about:blank")
        # A valid Python edit that breaks imports must wait for another edit.
        source.write_text(original + "\nraise ImportError()\n")
        await until(lambda: not ui.ready())
        await asyncio.sleep(4)
        assert not ui.ready()
        source.write_text(original)
        await until(ui.ready)
        (ui.backend / "migrations/check.txt").write_text("different")
        source.write_text(original + "\n# blocked by migration change\n")
        await asyncio.sleep(2)
        assert ui.ready() and identity(ui.data) == db
        print("import failure recovery and migration guard OK", flush=True)
    async with ui.start("production"):
        await page.goto(ui.prod + second)
        await page.get_by_text("重载期间的验证问题", exact=True).first.wait_for()
        assert identity(ui.data) == db
        assert await page.get_by_text("重载期间的验证问题", exact=True).count() == 1
        await page.goto("about:blank")
    print("shared user, library and production/development writes OK", flush=True)


async def main():
    with tempfile.TemporaryDirectory(prefix="curio-modes-") as name:
        tmp = Path(name)
        ui = Site(tmp)
        async with isolated_browser(
            tmp, tmp / "ca", extra_ca=tmp / "dev/ca"
        ) as ui.browser:
            await exercise(ui)


if __name__ == "__main__":
    asyncio.run(main())
