"""Check a local instance using the launch protocol, without persisting credentials."""

import argparse
import json
import os
import ssl
import sys
from getpass import getpass

import httpx
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect
from websockets.typing import Origin

from db import Settings, uid
from listeners import LoopbackTransport, local_hostname, local_origin
from local_https import probe_context


def realtime(client: httpx.Client, site: str, context: ssl.SSLContext | None, **options):
    return connect(
        "ws" + site.removeprefix("http") + "/api/v1/ws",
        origin=Origin(site),
        ssl=context,
        proxy=None,
        address=("127.0.0.1", client.base_url.port or (443 if context else 80)),
        **options,
    )


def probe(client: httpx.Client, site: str, context: ssl.SSLContext | None):
    ready = client.get("health/ready")
    if ready.status_code != 204 or ready.content or ready.cookies:
        raise RuntimeError("服务未就绪")
    if client.get("settings").status_code != 401:
        raise RuntimeError("匿名访问检查失败")
    try:
        with realtime(client, site, context):
            raise RuntimeError("匿名实时连接被接受")
    except InvalidStatus as exc:
        if exc.response.status_code != 403:
            raise RuntimeError("握手检查失败") from None
    protocol = "HTTPS/WSS" if context else "HTTP/WS"
    print(f"{protocol} 探活、匿名业务拒绝和实时握手检查通过。")


def prompt(client: httpx.Client, site: str, context: ssl.SSLContext | None):
    if (
        not sys.stdin.isatty()
        or input("会在测试账号创建对话并可能产生费用，输入 RUN 继续 ") != "RUN"
    ):
        return
    session = client.get("auth/session").raise_for_status().json()
    client.headers["X-CSRF-Token"] = session["csrf_token"]
    view = (
        client.post(
            "auth/login",
            json={
                "email": getpass("测试邮箱 "),
                "password": getpass("密码 "),
                "remember": False,
            },
        )
        .raise_for_status()
        .json()
    )
    client.headers.update(
        {"X-CSRF-Token": view["csrf_token"], "X-Session-Id": view["session"]["id"]}
    )
    try:
        client.headers["X-Harness-Contract"] = "2"
        settings = client.get("settings").raise_for_status().json()
        if not settings["first_use_confirmed"]:
            raise RuntimeError("请先用测试账号在工作台确认模型选择。")
        harness = settings["last_root_harness_id"] or input("测试 Harness ID ").strip()
        if not harness:
            raise RuntimeError("请选择测试账号已配置的 Harness。")
        catalog = client.get("projects").raise_for_status().json()
        client.headers["X-Library-Id"] = catalog["library_id"]
        branch = (
            client.post(
                "trees",
                json={
                    "harness_id": harness,
                    "title": "Smoke",
                    "project_id": catalog["projects"][0]["id"],
                },
                headers={
                    "Idempotency-Key": uid(),
                    "X-Catalog-Revision": str(catalog["catalog_revision"]),
                },
            )
            .raise_for_status()
            .json()["tree"]["root_branch_id"]
        )
        cookies = client.build_request("GET", "ws").headers["cookie"]
        with realtime(
            client, site, context, additional_headers={"Cookie": cookies}
        ) as socket:
            socket.send(
                json.dumps(
                    {
                        "type": "auth",
                        "csrf_token": view["csrf_token"],
                        "session_id": view["session"]["id"],
                        "library_id": catalog["library_id"],
                    }
                )
            )
            if json.loads(socket.recv(timeout=5))["type"] != "auth.ok":
                raise RuntimeError
            socket.send(json.dumps({"type": "subscribe", "branch_ids": [branch]}))
            while json.loads(socket.recv(timeout=10))["type"] != "subscribed":
                pass
            rid = (
                client.post(
                    f"branches/{branch}/questions",
                    headers={"Idempotency-Key": uid()},
                    json={
                        "harness_id": harness,
                        "question": "请只回答数字，1+1 等于几？",
                        "tip_version_id": None,
                    },
                )
                .raise_for_status()
                .json()["run_id"]
            )
            chunks = []
            while True:
                event = json.loads(socket.recv(timeout=120))
                if event.get("run_id") != rid:
                    continue
                if event["type"] == "run.delta":
                    chunks.append(event["delta"])
                if event["type"] == "run.status" and event["status"] in (
                    "completed",
                    "cancelled",
                    "failed",
                    "interrupted",
                ):
                    break
            snap = client.get("runs/" + rid).raise_for_status().json()
            if (
                snap["status"] != "completed"
                or not chunks
                or "".join(chunks) != snap["text"]
            ):
                raise RuntimeError
            client.get(f"branches/{branch}/usage").raise_for_status()
            print(f"已核对 {len(chunks)} 个分片、终态和用量。")
    finally:
        client.post("auth/logout", json={}).raise_for_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode", choices=("production", "development"), default="production"
    )
    parser.add_argument("--port", type=int)
    parser.add_argument(
        "--prompt",
        action="store_true",
        help="Use a dedicated test account for one real prompt",
    )
    args = parser.parse_args()
    try:
        https = Settings().https
        context = probe_context(args.mode) if https else None
        port = args.port
        if port is None:
            port = int(
                os.getenv("CURIO_DEV_PORT", "8100")
                if args.mode == "development"
                else os.getenv("CURIO_PORT", "8000")
            )
        if not 1 <= port <= 65535:
            raise ValueError
        site = local_origin(local_hostname(args.mode), port, https=https)
        with httpx.Client(
            base_url=site + "/api/v1/",
            headers={"Origin": site},
            transport=LoopbackTransport(verify=context, trust_env=False),
            trust_env=False,
        ) as http:
            probe(http, site, context)
            if args.prompt:
                prompt(http, site, context)
    except Exception:  # noqa: BLE001 - keep the request and account private.
        sys.exit("检查未通过，请核对实例、CURIO_HTTPS、端口和当前授权。")
