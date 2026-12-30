"""Standalone stdio endpoint. Only the parent process knows the current branch."""

import json
import os
import socket
import sys

TOOLS = [
    {
        "name": "list_references",
        "description": "列出本会话当前持有的有效会话引用。按项目和设备区分同名会话，仍有歧义时询问用户。",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "send_message",
        "description": "向持有引用的会话发消息，可附带其他引用。无需等待送达回执，明确失败时 Curio 会通知你，请勿因未收到回复就重发。向同一会话滚动 60 秒最多自动唤醒 3 次，超限保留来信，频率回落自动继续。运行中引导不计次数，请合并相关问题，避免催问。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "目标的 reference"},
                "content": {"type": "string", "minLength": 1, "maxLength": 12000},
                "references": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 20,
                },
            },
            "required": ["to", "content"],
            "additionalProperties": False,
        },
    },
]


def execute(request):
    params = request.get("params", {})
    if request["method"] == "initialize":
        return {
            "protocolVersion": params["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "curio-sessions", "version": "1"},
        }
    if request["method"] == "tools/list":
        return {"tools": TOOLS}
    if request["method"] != "tools/call":
        return {}
    with socket.socket(socket.AF_INET if os.name == "nt" else socket.AF_UNIX) as client:
        if os.name == "nt":
            client.connect(("127.0.0.1", int(os.environ["CURIO_TASK_PORT"])))
            client.sendall(os.environ["CURIO_TASK_GRANT"].encode())
        else:
            client.connect(os.environ["CURIO_TASK_SOCKET"])
        client.sendall(
            json.dumps(
                [params["name"], params.get("arguments", {})], ensure_ascii=False
            ).encode()
            + b"\n"
        )
        with client.makefile("rb") as stream:
            return json.loads(stream.readline())


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if "id" in request:
            try:
                result = execute(request)
            except (ValueError, KeyError, OSError):
                result = {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": "Curio 通道中断，结果未知，请勿重复发送。",
                        }
                    ],
                }
            print(
                json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}),
                flush=True,
            )
