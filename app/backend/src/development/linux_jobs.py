"""Optional stdio MCP tool for intentionally detached development commands."""

import json
import os
import socket
import sys

TOOL = {
    "name": "start_background",
    "description": "Start a persistent program in the current project ONLY when the user explicitly requests background execution. Output and stop controls remain in Curio after this answer.",
    "inputSchema": {
        "type": "object",
        "properties": {"command": {"type": "string", "minLength": 1}},
        "required": ["command"],
        "additionalProperties": False,
    },
}


def execute(msg):
    if msg["method"] == "initialize":
        return {
            "protocolVersion": msg["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "curio-jobs", "version": "1"},
        }
    if msg["method"] == "tools/list":
        return {"tools": [TOOL]}
    if msg["method"] == "tools/call" and msg["params"]["name"] == TOOL["name"]:
        with socket.socket(
            socket.AF_INET if os.name == "nt" else socket.AF_UNIX
        ) as client:
            if os.name == "nt":
                client.connect(("127.0.0.1", int(os.environ["CURIO_TASK_PORT"])))
                client.sendall(os.environ["CURIO_TASK_GRANT"].encode())
            else:
                client.connect(os.environ["CURIO_TASK_SOCKET"])
            client.sendall(json.dumps(msg["params"]["arguments"]).encode() + b"\n")
            result = client.recv(256).decode()
        return {
            "content": [{"type": "text", "text": result or "Job unavailable"}],
            "isError": not result,
        }
    return {}


if __name__ == "__main__":
    for line in sys.stdin:
        request = json.loads(line)
        if "id" in request:
            print(
                json.dumps(
                    {"jsonrpc": "2.0", "id": request["id"], "result": execute(request)}
                ),
                flush=True,
            )
