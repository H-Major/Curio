"""Fixed stdio MCP server exposing only the restricted read_attachment tool.

Forwards every call over the private Curio channel with the per-run token.
Never accesses filesystem paths or SQLite directly.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from typing import Any

TOOL = {
    "name": "read_attachment",
    "description": (
        "Read an authorized user attachment by attachment_id. "
        "Supports optional page (PDF/PPTX), sheet (XLSX), line_start/line_end (text/code/XLSX), "
        "and ocr=true for scanned PDF pages or images."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "attachment_id": {"type": "string"},
            "page": {"type": "integer", "minimum": 1},
            "sheet": {"type": "string"},
            "line_start": {"type": "integer", "minimum": 1},
            "line_end": {"type": "integer", "minimum": 1},
            "ocr": {"type": "boolean"},
        },
        "required": ["attachment_id"],
        "additionalProperties": False,
    },
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
    },
}


def call_broker(sock_path: str, token: str, arguments: Any) -> dict[str, Any]:
    req = json.dumps({"token": token, "arguments": arguments}, ensure_ascii=False) + "\n"
    if os.name == "nt":
        connection = socket.create_connection(("127.0.0.1", int(os.environ["CURIO_READER_PORT"])), timeout=5)
    else:
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    with connection as conn:
        conn.settimeout(35.0)
        if os.name != "nt":
            conn.connect(sock_path)
        conn.sendall(req.encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            buf = conn.recv(65536)
            if not buf:
                break
            chunks.append(buf)
            if b"\n" in buf:
                break
    raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
    if not raw:
        return {"ok": False, "message": "读取服务无响应"}
    return json.loads(raw)


def main() -> None:
    os.umask(0o077)
    sock_path = os.environ.get("CURIO_READER_SOCK", "")
    token = os.environ.get("CURIO_READER_TOKEN", "")
    channel = os.environ.get("CURIO_READER_CHANNEL", "")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(msg, dict) or "id" not in msg:
            continue
        mid = msg["id"]
        method = msg.get("method")
        if method == "initialize":
            params = msg.get("params") or {}
            result: Any = {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "curio-attachments", "version": "1.0.0"},
            }
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        elif method == "ping":
            result = {}
        elif method == "tools/call":
            params = msg.get("params") or {}
            if params.get("name") != TOOL["name"]:
                result = {
                    "isError": True,
                    "content": [{"type": "text", "text": "仅允许调用 read_attachment"}],
                }
            else:
                try:
                    # OpenCode shares the stdio server across a Location. Only
                    # the native transport supplies the session ID, never tool arguments.
                    key = token
                    if channel:
                        meta = params.get("_meta")
                        sid = (
                            meta.get("ai.opencode/sessionID")
                            if isinstance(meta, dict)
                            else None
                        )
                        if not isinstance(sid, str) or not sid:
                            raise ValueError("Missing native session")
                        key = f"{channel}:{sid}"
                    resp = call_broker(sock_path, key, params.get("arguments"))
                except (OSError, TimeoutError, json.JSONDecodeError, ValueError):
                    resp = {"ok": False, "message": "附件读取通道暂不可用"}
                if resp.get("ok"):
                    meta = resp.get("meta") or {}
                    header = f"[meta: {json.dumps(meta, ensure_ascii=False)}]\n" if meta else ""
                    result = {
                        "isError": False,
                        "content": [{"type": "text", "text": header + str(resp.get("text", ""))}],
                    }
                else:
                    result = {
                        "isError": True,
                        "content": [{"type": "text", "text": str(resp.get("message", "读取失败"))}],
                    }
        else:
            sys.stdout.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "error": {"code": -32601, "message": "Method not found"},
                    }
                )
                + "\n"
            )
            sys.stdout.flush()
            continue

        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
