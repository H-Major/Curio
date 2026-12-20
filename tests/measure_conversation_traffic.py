"""NET-07. Run from app/backend with PYTHONPATH=tests:src:../.. and Playwright.

Uses loopback only. Never opens the user's data directory or logs request payloads.
Produces one JSON line of counters per action, plus per-scenario medians.
"""

import argparse
import asyncio
import collections
import json
import re
import shutil
import statistics
import tempfile
import time
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from unittest.mock import patch

import browser_instance
from browser_instance import authenticate, instance, setup
from test_api import Browser

import branch_sync
import catalog
from entry import Distribution
from http_compression import JsonEncoding

ROOT = Path(__file__).resolve().parents[1]
BUBBLE = '[data-testid="question-bubble"]'
SCROLL = "[data-message-scroll]"


def seed(data):
    source = (ROOT / "docs/产品设计/产品需求文档.md").read_text(encoding="utf-8")[
        :16000
    ]
    assert len(source) == 16000
    data.mkdir(mode=0o700)
    routes = {}
    with Browser(data) as ui:
        ui.confirm()
        ui.agent.delay = 0
        for count in (1, 20, 100):
            root = ui.root()
            child = None
            for n in range(1, count + 1):
                offset = (n - 1) % 20 * 800
                body = source[offset : offset + 800] if count > 1 else "短回答"
                ui.agent.response = f"递归 🌱 【示例 {n}-1】" + body
                question = ui.ask(root, f"样本第 {n} 轮")
                if n == 5 and count == 100:
                    for v in range(2, 6):
                        ui.agent.response = f"递归 🌱 【示例 {n}-{v}】" + body
                        task = ui.regen(question)
                        assert (
                            ui.wait("runs/" + task["run_id"])["status"] == "completed"
                        )
                        question["answer_version_id"] = task["answer_version_id"]
                    child = ui.fork(question, "定位样本")["branch_id"]
            response = ui.http.get(
                "branches/" + root, headers={"Accept-Encoding": "identity"}
            ).raise_for_status()
            routes[count] = (root, response.json()["tree_id"], child)
            print(
                json.dumps({"turns": count, "original_bytes": len(response.content)}),
                flush=True,
            )
    return routes


class Wire:
    """Count bytes before TLS encoding, including HTTP/1.1 framing."""

    def __init__(self, connection, transport):
        self.connection = connection
        self.transport = transport

    def __getattr__(self, name):
        return getattr(self.transport, name)

    def write(self, data):
        self.connection.count("down", len(data))
        self.transport.write(data)

    def writelines(self, chunks):
        for data in chunks:
            self.write(data)

    def set_protocol(self, protocol):
        # Uvicorn hands the same connection to its WebSocket protocol.
        # Keep the meter outside both so the upgrade request counts once.
        self.connection.protocol = protocol

    def get_protocol(self):
        return self.connection.protocol


class Connection:
    def __init__(self, meter, protocol):
        self.meter = meter
        self.protocol = protocol
        self.kind = "assets"

    def __getattr__(self, name):
        return getattr(self.protocol, name)

    def connection_made(self, transport):
        self.transport = Wire(self, transport)
        self.protocol.connection_made(self.transport)

    def connection_lost(self, exc):
        self.meter.sockets.discard(self)
        self.protocol.connection_lost(exc)

    def count(self, direction, size):
        self.meter.stats[self.kind + "_" + direction] += size

    def data_received(self, data):
        if self.kind != "ws":
            match = re.match(
                rb"(?:GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD) ([^ ]+)", data
            )
            if match:
                path = match[1]
                self.kind = "api" if path.startswith(b"/api/") else "assets"
                if path.startswith(b"/api/v1/ws"):
                    self.kind = "ws"
                    self.meter.sockets.add(self)
                elif re.fullmatch(rb"/api/v1/branches/[^/?]+", path):
                    self.meter.stats["full"] += 1
                elif b"/sync" in path:
                    self.meter.stats["sync"] += 1
                elif b"/versions/" in path:
                    self.meter.stats["versions"] += 1
        self.count("up", len(data))
        self.protocol.data_received(data)


class Meter:
    def __init__(self):
        self.stats = collections.Counter()
        self.sockets = set()

    def disconnect(self):
        assert self.sockets
        for connection in list(self.sockets):
            connection.transport.abort()


@asynccontextmanager
async def measured(seed_path, dist, sync, gzip):
    async with instance() as ui:
        shutil.copytree(seed_path, ui.tmp / "instance")
        meter = Meter()
        loop = asyncio.get_running_loop()
        create = loop.create_server
        encode = JsonEncoding.encode
        compare = branch_sync.compare
        project = branch_sync.project
        register = catalog.register

        async def measured_server(factory, *args, **kwargs):
            assert kwargs.get("ssl") is ui.tls.server
            return await create(lambda: Connection(meter, factory()), *args, **kwargs)

        def register_mode(router, jobs, wake):
            return register(router, jobs, wake, branch_sync=sync)

        async def timed_encode(self, request, response):
            self.enabled = gzip
            start = time.perf_counter_ns()
            result = await encode(self, request, response)
            if result.headers.get("content-encoding") == "gzip":
                meter.stats["encode_us"] += (time.perf_counter_ns() - start) // 1000
            return result

        def timed_project(*args):
            start = time.perf_counter_ns()
            result = project(*args)
            meter.stats["read_us"] += (time.perf_counter_ns() - start) // 1000
            return result

        def checked_compare(scope, old, page):
            result, changes = compare(scope, old, page)
            meter.stats[("delta" if changes else "same") if old else "reset"] += 1
            if old:
                for a in changes.get("answers", []):
                    if "【示例 " in a["raw_text"]:
                        meter.stats["sample_answers"] += 1
                meter.stats["sample_questions"] += sum(
                    "样本第 " in q["question_text"]
                    for q in changes.get("questions", [])
                )
            return result, changes

        with (
            patch.dict("os.environ", CURIOTREE_UPGRADE_LEGACY="1"),
            patch.object(
                browser_instance, "build", partial(browser_instance.build, dist=dist)
            ),
            patch.object(loop, "create_server", measured_server),
            patch.object(catalog, "register", register_mode),
            patch.object(JsonEncoding, "encode", timed_encode),
            patch.object(branch_sync, "compare", checked_compare),
            patch.object(branch_sync, "project", timed_project),
        ):
            async with ui.mount():
                meter.origin = ui.base
                page = await ui.page()
                await setup(ui, page)
                await page.context.close()
                yield ui, meter


async def cold_page(ui):
    page = await ui.page(1360, 850)
    await page.goto(ui.base + "/login")
    await authenticate(page, ui.email, ui.password)
    context = page.context
    # Keep real HTTP-only cookies, discard only the warmed HTTP cache.
    # The next page starts cold and reloads normally with caching enabled.
    await page.goto("about:blank")
    session = await context.new_cdp_session(page)
    await session.send("Network.clearBrowserCache")
    await session.detach()
    await page.close()
    return await context.new_page()


async def scenario(page, meter, routes, count, sync, emit):
    root, tree, child = routes[count]
    question = page.locator(BUBBLE)
    field = page.locator('textarea[aria-label="输入问题"]').last
    pane = page.locator(SCROLL)
    pending = set()
    errors = []
    page.on("request", lambda r: pending.add(r))
    page.on("requestfinished", lambda r: pending.discard(r))
    page.on("requestfailed", lambda r: pending.discard(r))
    page.on("pageerror", lambda _: errors.append("page"))
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
    started = 0

    def frame(raw):
        packet = json.loads(raw)
        if packet.get("type") == "subscribed" and root in packet["branch_ids"]:
            meter.stats["subscribed"] += 1
        if started:
            elapsed = (time.perf_counter_ns() - started) // 1000
            if packet.get("type") == "run.delta":
                meter.stats.setdefault("first_us", elapsed)
            if (
                packet.get("type") == "run.status"
                and packet.get("status") == "completed"
            ):
                meter.stats.setdefault("terminal_us", elapsed)

    page.on("websocket", lambda ws: ws.on("framereceived", frame))

    async def capture(label=None):
        await question.first.wait_for()
        await field.wait_for()
        for _ in range(30):
            await page.wait_for_timeout(250)
            if pending:
                continue
            reads = meter.stats["sync"] + meter.stats["full"]
            if label in ("cold", "reload", "reconnect") and (
                not meter.stats["subscribed"] or not reads
            ):
                continue
            if label == "ask" and (not meter.stats["terminal_us"] or reads < 2):
                continue
            break
        else:
            raise AssertionError(
                (
                    count,
                    label,
                    "did not settle",
                    [r.resource_type for r in pending],
                    dict(meter.stats),
                    errors,
                )
            )
        assert not pending and not errors, (count, label, errors)
        if label:
            if label == "cold":
                assert not await page.locator('script[src*="@vite/client"]').count(), (
                    "dev server fallback"
                )
            values = dict(meter.stats)
            values["total"] = sum(
                v for k, v in values.items() if k.endswith(("_up", "_down"))
            )
            if label in ("cold", "reload", "reconnect"):
                assert values.get("ws_up") and values.get("ws_down")
                assert values.get("sync" if sync else "full")
            if label == "cold":
                assert values.get("assets_down")
            if sync:
                assert not values.get("full")
                if label in ("ask", "switch_back", "reconnect"):
                    assert not any(
                        values.get(k)
                        for k in ("reset", "sample_questions", "sample_answers")
                    )
            if label == "ask":
                assert values.get("first_us") and values.get("terminal_us")
            emit(count, label, values)
        meter.stats.clear()

    async def open_branch(branch):
        await page.goto(f"{meter.origin}/trees/{tree}/branches/{branch}")
        await question.first.wait_for()

    async def switch(branch):
        await page.locator("#branch-row-" + branch).click()
        await page.locator(
            f'section[data-branch-id="{branch}"] {BUBBLE}'
        ).first.wait_for()

    meter.stats.clear()
    await open_branch(root)
    await capture("cold")
    assert await question.count() == (min(count, 20) if sync else count)
    await page.reload()
    await capture("reload")
    meter.disconnect()
    await capture("reconnect")
    if count == 100:
        await pane.evaluate("e=>e.scrollTop=0")
        await pane.hover()
        await page.mouse.wheel(0, -120)
        if sync:
            await question.nth(39).wait_for()
        await capture("earlier")
        assert await question.count() == (40 if sync else 100)
    await switch(routes[1 if count != 1 else 20][0])
    await capture()
    await switch(root)
    await capture("switch_back")
    if child:
        await open_branch(child)
        await capture()
        await page.locator("[data-testid=jump-parent-button]").click()
        await page.locator("[data-anchor-ids]").first.wait_for()
        await capture("locate")
        assert await question.count() == (20 if sync else 100)
        if sync:
            await page.locator("[data-testid=scroll-to-bottom-button]").click()
            await page.get_by_text("样本第 100 轮", exact=True).first.wait_for()
            await capture()
    await field.fill("请简述。")
    await page.wait_for_timeout(500)
    started = time.perf_counter_ns()
    await field.press("Enter")
    await page.get_by_text("请简述。", exact=True).last.wait_for()
    await (
        page.locator("[data-testid=answer-bubble]")
        .filter(has_text="同类问题")
        .last.wait_for()
    )
    await capture("ask")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--dist", type=Path, default=ROOT / "app/frontend/dist")
    args = parser.parse_args()
    assert args.repeats > 0
    results = collections.defaultdict(list)
    with tempfile.TemporaryDirectory() as folder:
        dist = Path(folder) / "dist"
        shutil.copytree(args.dist, dist, symlinks=True)
        assert Distribution.load(dist) is not None, (
            "Build the matching production frontend first"
        )
        data = Path(folder) / "seed"
        routes = seed(data)
        for index in range(args.repeats):
            for sync, gzip in [
                (False, False),
                (True, False),
                (False, True),
                (True, True),
            ]:
                mode = f"{int(sync)}{int(gzip)}"

                def emit(n, label, values, mode=mode, index=index, gzip=gzip):
                    if label == "cold" and n == 100:
                        assert bool(values.get("encode_us")) == gzip
                    results[mode, n, label].append(values)
                    print(
                        json.dumps(
                            {
                                "index": index,
                                "mode": mode,
                                "n": n,
                                "label": label,
                                **values,
                            }
                        ),
                        flush=True,
                    )

                async with measured(data, dist, sync, gzip) as (ui, meter):
                    print(json.dumps({"browser": ui.browser.version}), flush=True)
                    for n in routes:
                        page = await cold_page(ui)
                        try:
                            await scenario(page, meter, routes, n, sync, emit)
                        finally:
                            await page.context.close()

    assert len(results) == 4 * (5 + 5 + 7)
    for (mode, n, label), samples in results.items():
        assert len(samples) == args.repeats
        keys = sorted({k for s in samples for k in s})
        print(
            json.dumps(
                {
                    "median": len(samples),
                    "mode": mode,
                    "n": n,
                    "label": label,
                    **{
                        k: statistics.median(s.get(k, 0) for s in samples) for k in keys
                    },
                }
            )
        )

    if args.repeats >= 3:
        for action in ("cold", "reload", "ask"):
            before, after = (
                statistics.median(
                    sample["total"] for sample in results[mode, 100, action]
                )
                for mode in ("00", "11")
            )
            assert after < before, (action, before, after)


if __name__ == "__main__":
    asyncio.run(main())
