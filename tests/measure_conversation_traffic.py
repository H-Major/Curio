"""NET-07. Run from app/backend with PYTHONPATH=tests:src:../.. and Playwright.

Uses loopback only. Never opens the user's data directory or logs request payloads.
Produces one JSON line of counters per action, plus per-scenario medians.
"""

import argparse
import collections
import json
import os
import re
import select
import shutil
import socket
import socketserver
import statistics
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import uvicorn
from playwright.sync_api import sync_playwright
from test_api import Browser

import branch_sync
from api import build
from db import Settings

ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT / "app/frontend"
HOST = "127.0.0.1"
BUBBLE = '[data-testid="question-bubble"]'
SCROLL = "[data-message-scroll]"


def seed(data):
    source = (ROOT / "docs/产品设计/产品需求文档.md").read_text(encoding="utf-8")[
        :16000
    ]
    assert len(source) == 16000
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


def unused_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


class Relay(socketserver.BaseRequestHandler):
    """Count actual HTTP/1.1 bytes, including framing, without disabling the browser cache."""

    def handle(self):
        src = self.request
        meter = self.server
        assert isinstance(meter, Meter)
        kind = "assets"
        try:
            with socket.create_connection((HOST, meter.frontend)) as dst:
                while True:
                    ready = select.select([src, dst], [], [], 60)[0]
                    if not ready:
                        break
                    for sock in ready:
                        data = sock.recv(65536)
                        if not data:
                            return
                        if sock == src and kind != "ws":
                            match = re.match(
                                rb"(?:GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD) ([^ ]+)",
                                data,
                            )
                            if match:
                                path = match[1]
                                kind = "api" if path.startswith(b"/api/") else "assets"
                                if path.startswith(b"/api/v1/ws"):
                                    kind = "ws"
                                    meter.sockets.add(src)
                                elif re.fullmatch(rb"/api/v1/branches/[^/?]+", path):
                                    meter.stats["full"] += 1
                                elif b"/sync" in path:
                                    meter.stats["sync"] += 1
                                elif b"/versions/" in path:
                                    meter.stats["versions"] += 1
                        meter.stats[kind + ("_up" if sock == src else "_down")] += len(
                            data
                        )
                        (dst if sock == src else src).sendall(data)
        except OSError:
            pass
        finally:
            meter.sockets.discard(src)


class Meter(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__((HOST, 0), Relay)
        self.stats = collections.Counter()
        self.sockets = set()
        self.frontend = unused_port()
        self.origin = f"http://{HOST}:{self.server_address[1]}"

    def disconnect(self):
        assert self.sockets
        for connection in list(self.sockets):
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


@contextmanager
def instance(seed_path, sync, gzip):
    with tempfile.TemporaryDirectory() as tmp, Meter() as meter:
        data = Path(tmp) / "data"
        shutil.copytree(seed_path, data)
        cfg = Settings(
            data=data,
            provider="fake",
            port=unused_port(),
            frontend_port=meter.server_address[1],
        )
        app = build(cfg, branch_sync=sync, compression=gzip)
        encode = app.state.json_encoding.encode
        compare = branch_sync.compare
        project = branch_sync.project

        async def timed_encode(request, response):
            start = time.perf_counter_ns()
            result = await encode(request, response)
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

        app.state.json_encoding.encode = timed_encode
        server = uvicorn.Server(
            uvicorn.Config(
                app, host=HOST, port=cfg.port, log_level="error", access_log=False
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        worker = threading.Thread(target=meter.serve_forever, daemon=True)
        worker.start()
        env = {
            **os.environ,
            "CURIOTREE_DATA": str(data),
            "CURIOTREE_PORT": str(cfg.port),
            "CURIOTREE_FRONTEND_PORT": str(meter.frontend),
            "CURIOTREE_LAN_ADDRESSES": "[]",
        }
        front = subprocess.Popen(
            ["node", "dev-server.mjs", "--prepared"],
            cwd=FRONT,
            env=env,
            stdout=subprocess.DEVNULL,
        )
        try:
            for _ in range(300):
                time.sleep(0.05)
                if not thread.is_alive() or front.poll() is not None:
                    raise RuntimeError("Test server exited")
                if server.started:
                    try:
                        socket.create_connection(
                            (HOST, meter.frontend), timeout=0.5
                        ).close()
                        break
                    except OSError:
                        pass
            else:
                raise RuntimeError("Test server not ready")
            with (
                patch.object(branch_sync, "compare", checked_compare),
                patch.object(branch_sync, "project", timed_project),
            ):
                yield meter
        finally:
            server.should_exit = True
            front.terminate()
            meter.shutdown()
            front.wait(timeout=15)
            thread.join(timeout=15)
            assert not thread.is_alive()


def scenario(page, meter, routes, count, sync, emit):
    root, tree, child = routes[count]
    question = page.locator(BUBBLE)
    field = page.locator('textarea[aria-label="输入问题"]').last
    pane = page.locator(SCROLL)
    pending = set()
    errors = []
    # A launcher update stream stays open across actions. The relay counts
    # every byte, but waiting for the stream to finish would never settle.
    page.on(
        "request",
        lambda r: pending.add(r) if r.resource_type != "eventsource" else None,
    )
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

    def capture(label=None):
        question.first.wait_for()
        field.wait_for()
        for _ in range(30):
            page.wait_for_timeout(250)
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
            raise AssertionError((count, label, "did not settle"))
        assert not pending and not errors, (count, label, errors)
        if label:
            if label == "cold":
                assert not page.locator('script[src*="@vite/client"]').count(), (
                    "dev server fallback"
                )
            values = dict(meter.stats)
            values["total"] = sum(
                v for k, v in values.items() if k.endswith(("_up", "_down"))
            )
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

    def open_branch(branch):
        page.goto(f"{meter.origin}/trees/{tree}/branches/{branch}")
        question.first.wait_for()

    def switch(branch):
        page.locator("#branch-row-" + branch).click()
        page.locator(f'section[data-branch-id="{branch}"] {BUBBLE}').first.wait_for()

    meter.stats.clear()
    open_branch(root)
    capture("cold")
    assert question.count() == (min(count, 20) if sync else count)
    page.reload()
    capture("reload")
    meter.disconnect()
    capture("reconnect")
    if count == 100:
        pane.evaluate("e=>e.scrollTop=0")
        pane.hover()
        page.mouse.wheel(0, -120)
        if sync:
            question.nth(39).wait_for()
        capture("earlier")
        assert question.count() == (40 if sync else 100)
    switch(routes[1 if count != 1 else 20][0])
    capture()
    switch(root)
    capture("switch_back")
    if child:
        open_branch(child)
        capture()
        page.locator("[data-testid=jump-parent-button]").click()
        page.locator("[data-anchor-ids]").first.wait_for()
        capture("locate")
        assert question.count() == (20 if sync else 100)
        if sync:
            page.locator("[data-testid=scroll-to-bottom-button]").click()
            page.get_by_text("样本第 100 轮", exact=True).first.wait_for()
            capture()
    field.fill("请简述。")
    page.wait_for_timeout(500)
    started = time.perf_counter_ns()
    field.press("Enter")
    page.get_by_text("请简述。", exact=True).last.wait_for()
    page.locator("[data-testid=answer-bubble]").filter(
        has_text="同类问题"
    ).last.wait_for()
    capture("ask")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    assert args.repeats > 0
    subprocess.run(
        ["node", "dev-server.mjs", "--prepare"],
        check=True,
        cwd=FRONT,
        stdout=subprocess.DEVNULL,
    )
    results = collections.defaultdict(list)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        data = Path(folder) / "seed"
        routes = seed(data)
        browser = pw.chromium.launch()
        print(json.dumps({"browser": browser.version}))
        for index in range(args.repeats):
            for sync, gzip in [
                (False, False),
                (True, False),
                (False, True),
                (True, True),
            ]:
                mode = f"{int(sync)}{int(gzip)}"

                def emit(n, label, values, mode=mode, index=index):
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

                with instance(data, sync, gzip) as meter:
                    for n in routes:
                        page = browser.new_page(viewport={"width": 1360, "height": 850})
                        try:
                            scenario(page, meter, routes, n, sync, emit)
                        finally:
                            page.context.close()
        browser.close()
    for (mode, n, label), samples in results.items():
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


if __name__ == "__main__":
    main()
