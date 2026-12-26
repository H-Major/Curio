"""Stdio MCP bridge. Installed only in the reviewed Harness image."""

import json
import os
import socket
import sys

FAILURE = {
    "isError": True,
    "content": [{"type": "text", "text": "TOOL_EXECUTION_UNAVAILABLE"}],
}


def forward(method, identifier, params):
    message = {
        "token": os.environ["CURIO_OPERATION_TOKEN"],
        "method": method,
        "id": identifier,
        "name": params.get("name"),
        "arguments": params.get("arguments"),
    }
    raw = json.dumps(message, ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > 512 * 1024:
        return FAILURE
    if os.name == "nt":
        connection = socket.create_connection(
            ("127.0.0.1", int(os.environ["CURIO_TOOL_PORT"])), timeout=10
        )
        connection.settimeout(None)
    else:
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    with connection as sock:
        if os.name != "nt":
            sock.connect("/run/operations")
        sock.sendall(raw + b"\n")
        # The parent has an activity deadline and closes the socket on stop.
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline(1024 * 1024))


def main():
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or "id" not in request:
                continue
            method = request.get("method")
            params = request.get("params") or {}
            reply = {"jsonrpc": "2.0", "id": request["id"]}
            if method == "initialize":
                reply["result"] = {
                    "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "runtime", "version": "1.0.0"},
                }
            elif method == "ping":
                reply["result"] = {}
            elif method in ("tools/list", "tools/call"):
                try:
                    reply["result"] = forward(method, request["id"], params)
                except (ValueError, TypeError, OSError, KeyError):
                    reply["result"] = (
                        {"tools": []} if method == "tools/list" else FAILURE
                    )
            else:
                reply["error"] = {"code": -32601, "message": "Unknown method"}
            print(json.dumps(reply, ensure_ascii=False, allow_nan=False), flush=True)
        except (ValueError, TypeError, AttributeError, RecursionError):
            continue


if __name__ == "__main__":
    main()
