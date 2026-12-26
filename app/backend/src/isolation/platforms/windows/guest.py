"""Runs inside AppContainer. The host accepts only pre-bound route indexes."""

import base64
import http.client
import itertools
import json
import os
import socket
import subprocess
import sys
import threading

output = threading.Lock()
sockets = {}
ids = itertools.count(1)
capacity = threading.BoundedSemaphore(32)


def frame(**message):
    with output:
        sys.stdout.buffer.write(json.dumps(message).encode() + b"\n")
        sys.stdout.buffer.flush()


def relay(client, index, sites):
    key = next(ids)
    try:
        with client:
            if sites:
                client.settimeout(8)
                header = bytearray()
                while len(header) < 16384 and not header.endswith(b"\r\n\r\n"):
                    part = client.recv(1)
                    if not part:
                        return
                    header.extend(part)
                verb, target, _ = header.split(b"\r\n", 1)[0].decode("ascii").split(" ")
                if verb != "CONNECT" or target.lower() not in sites:
                    return
                index = sites[target.lower()]
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                client.settimeout(None)
            sockets[key] = client
            frame(id=key, open=index)
            while data := client.recv(65536):
                frame(id=key, data=base64.b64encode(data).decode())
    except (OSError, ValueError):
        pass
    finally:
        if sockets.pop(key, None) is not None:
            frame(id=key, end=True)
        capacity.release()


def background(callback, *args):
    threading.Thread(target=callback, args=args, daemon=True).start()


def listen(index, port, sites=None):
    server = socket.socket()
    if sys.platform != "win32":
        raise OSError("Windows guest required")
    server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    server.bind(("127.0.0.1", port))
    server.listen(6)

    def accept():
        while True:
            conn, _ = server.accept()
            if not capacity.acquire(False):
                conn.close()
            else:
                background(relay, conn, index, sites)

    background(accept)
    return server.getsockname()[1]


def manage(cmd):
    conn = http.client.HTTPConnection("127.0.0.1", cmd["port"], timeout=12)
    try:
        conn.request(
            cmd["method"], cmd["path"], body=cmd["body"], headers=cmd["headers"]
        )
        response = conn.getresponse()
        data = response.read(2 * 1024**2 + 1)
        if len(data) > 2 * 1024**2:
            raise ValueError
        frame(status=response.status, body=base64.b64encode(data).decode())
    except (OSError, ValueError, http.client.HTTPException):
        frame(status=0)
    finally:
        conn.close()


def receive(child):
    while True:
        raw = sys.stdin.buffer.readline(3 * 1024**2)
        if not raw:
            os._exit(1)
        msg = json.loads(raw)
        if "manager" in msg:
            background(manage, msg["manager"])
            continue
        key = msg["id"]
        data = base64.b64decode(msg.get("data", ""), validate=True)
        try:
            if key == 0:
                if data:
                    child.stdin.write(data)
                    child.stdin.flush()
                else:
                    child.stdin.close()
            elif dest := sockets.get(key):
                if data:
                    dest.sendall(data)
                else:
                    dest.shutdown(socket.SHUT_RDWR)
        except (OSError, ValueError):
            pass


def run():
    with open(sys.argv[1], encoding="utf-8") as stream:
        plan = json.load(stream)
    env = dict(os.environ)
    sites = {}
    for index, route in enumerate(plan["routes"]):
        if site := route.get("site"):
            sites[site.lower() + ":443"] = index
        else:
            port = listen(index, route["port"])
            if name := route.get("variable"):
                if name == "web":
                    proxy = "http://127.0.0.1:" + str(port)
                    env.update(HTTPS_PROXY=proxy, HTTP_PROXY=proxy)
                else:
                    env[name] = str(port)
    if sites:
        proxy = "http://127.0.0.1:" + str(listen(None, 0, sites))
        env.update(HTTPS_PROXY=proxy, NO_PROXY="127.0.0.1,localhost")
    child = subprocess.Popen(
        plan["command"],
        env=env,
        cwd=plan["work"],
        stdin=-1,
        stdout=-1,
        stderr=-2 if plan.get("merge") else -3,
    )
    frame(ready=True)
    background(receive, child)
    assert child.stdout is not None
    while block := os.read(child.stdout.fileno(), 65536):
        frame(id=0, data=base64.b64encode(block).decode())
    status = child.wait()
    frame(exit=True)
    # No interpreter shutdown while a daemon is inside a blocking pipe read.
    os._exit(status if 0 <= status <= 255 else 1)


if __name__ == "__main__":
    run()
