"""RC-09. Exercise a real relay with six independent control channels.

Run with uv run --project app/backend --frozen python app/remote/tests/relay_queue.py
after building bin/curio-relay. No Curio instance, public port or live account needed.
"""

import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import struct
import tempfile
from contextlib import AsyncExitStack
from uuid import UUID, uuid4

import httpx
from websockets.asyncio.client import connect

root = Path(__file__).resolve().parents[1]
version = json.loads((root / "protocol/versions.json").read_bytes())[0]["value"]


def uid():
    return str(uuid4())


def frame(link, kind, seq, body=b""):
    return (
        struct.pack(
            "!IBBH16sIIQ", 36 + len(body), kind, 0, 0, UUID(link).bytes, 1, 1, seq
        )
        + body
    )


async def send(ws, event, data):
    await ws.send(json.dumps({"type": event, "id": uid(), "data": data}))


async def receive(ws, event):
    async with asyncio.timeout(6):
        while True:
            msg = json.loads(await ws.recv())
            if msg["type"] == event:
                return msg["data"]


async def exercise(origin, tls, stack):
    url = origin + "/relay/v1/"
    client = await stack.enter_async_context(
        httpx.AsyncClient(base_url=url, verify=tls, trust_env=False)
    )
    credential = secrets.token_urlsafe(32)
    result = await client.post(
        "accounts",
        json={
            "enrollment_id": uid(),
            "pass": credential,
            "recovery": secrets.token_urlsafe(32),
        },
    )
    result.raise_for_status()
    controls = []
    data_ws = {}

    async def channel(path, token, ticket=None):
        headers = {"Authorization": "Bearer " + token}
        if ticket:
            headers["X-Relay-Ticket"] = ticket
        return await stack.enter_async_context(
            connect(
                "wss" + url[5:] + path,
                ssl=tls,
                proxy=None,
                max_queue=256,
                close_timeout=1,
                additional_headers=headers,
            )
        )

    for i in range(6):
        reply = (
            (
                await client.post(
                    "sessions",
                    json={"kind": "pass", "client": "node", "credential": credential},
                )
            )
            .raise_for_status()
            .json()
        )
        machine = {
            "machine_id": uid(),
            "host_epoch": uid(),
            "version": version,
            "name": str(i),
            "policy": {"relay": True},
        }
        ws = await channel("control", reply["token"])
        await send(
            ws,
            "hello",
            {
                "version": version,
                "machine_id": machine["machine_id"],
                "allow_inbound": True,
                "host": machine,
            },
        )
        await receive(ws, "welcome")
        controls.append((machine, ws, reply["token"]))
    client.headers["Origin"] = origin
    login = (
        (
            await client.post(
                "sessions",
                json={"kind": "pass", "client": "web", "credential": credential},
            )
        )
        .raise_for_status()
        .json()
    )
    view = uid()
    client.headers.update(
        {
            "X-Session-Id": login["login_id"],
            "X-CSRF-Token": login["csrf_token"],
            "X-Curio-View": view,
        }
    )
    assert len((await client.get("machines")).json()["items"]) == 6

    async def usage():
        return (await client.get("usage")).raise_for_status().json()

    async def open_channel(i, ready):
        data_ws[i] = await channel("data", controls[i][2], ready["ticket"])

    async def answer(i):
        data = data_ws[i]
        req = await asyncio.wait_for(data.recv(), 3)
        assert req[4] == 2 and json.loads(req[40:])["kind"] == "workspace"
        link = links[i]
        for packet in (
            frame(link, 3, 1, b'{"status":200,"headers":{}}'),
            frame(link, 4, 2, payload),
            frame(link, 5, 3),
        ):
            await data.send(packet)
        async with asyncio.timeout(5):
            while (await client.get("links/" + link)).raise_for_status().json()[
                "state"
            ] != "ready":
                await asyncio.sleep(0.02)

    links = []
    payload = b'{"library_id":"fixture"}'
    import hashlib

    projection = hashlib.sha256(
        (root / "protocol/projection.json").read_bytes()
    ).hexdigest()
    for i, (machine, ws, _) in enumerate(controls):
        req = {"machine_id": machine["machine_id"], "view_id": view, "version": version}
        res = (await client.post("links", json=req)).raise_for_status().json()
        links.append(res["link_id"])
        assert (await client.post("links", json=req)).json()["link_id"] == links[i]
        offer = await receive(ws, "offer")
        await send(ws, "accept", dict(offer, projection_id=projection, version=version))
        await open_channel(i, await receive(ws, "relay.ready"))
        if i < 3:
            await answer(i)
        else:
            assert (await receive(ws, "waiting"))["position"] == i - 2
    state = await usage()
    assert (state["active"], state["waiting"], state["used_bytes"]) == (
        3,
        3,
        3 * len(payload),
    ), state

    async def release(i):
        assert (await client.delete("links/" + links[i])).status_code == 204

    await release(3)
    await asyncio.sleep(10.1)
    await release(0)
    # Fourth remaining node cannot reach the data plane. The fifth must
    # receive a fresh ticket automatically after the reservation deadline.
    old = await receive(controls[4][1], "relay.ready")
    assert old["reservation_id"]
    assert (await usage())["active"] == 2
    await asyncio.sleep(10.1)
    ready = await receive(controls[5][1], "relay.ready")
    assert ready["reservation_id"] != old["reservation_id"]
    await open_channel(5, ready)
    await answer(5)
    state = await usage()
    assert (state["active"], state["waiting"], state["used_bytes"]) == (
        3,
        0,
        4 * len(payload),
    ), state
    print(
        "RC-09: six nodes, duplicate view, FIFO, cancellation, ticket expiry and exact billing passed"
    )


async def main():
    exe = root / "bin" / ("curio-relay.exe" if os.name == "nt" else "curio-relay")
    with tempfile.TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            endpoint = "127.0.0.1:" + str(sock.getsockname()[1])
        origin = "https://" + endpoint
        args = ["--config", str(Path(tmp) / "site.toml")]
        init = await asyncio.create_subprocess_exec(
            exe,
            "init",
            *args,
            "--origin",
            origin,
            "--listen",
            endpoint,
            "--auth-mode",
            "none",
            stdout=asyncio.subprocess.DEVNULL,
        )
        assert await init.wait() == 0
        tls = ssl.create_default_context(cafile=Path(tmp) / "data" / "https.pem")
        site = await asyncio.create_subprocess_exec(exe, "serve", *args)
        try:
            async with asyncio.timeout(6):
                while True:
                    try:
                        _, w = await asyncio.open_connection(
                            "127.0.0.1", int(endpoint.split(":")[1])
                        )
                        w.close()
                        break
                    except OSError:
                        await asyncio.sleep(0.05)
            async with AsyncExitStack() as stack:
                await exercise(origin, tls, stack)
        finally:
            if site.returncode is None:
                site.terminate()
            await site.wait()


if __name__ == "__main__":
    asyncio.run(main())
