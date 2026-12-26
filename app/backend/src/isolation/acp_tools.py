"""MCP over an existing ACP connection. Never accept an endpoint from a peer."""

import json
import secrets

from acp.schema import AcpMcpServer

from db import Fault, require
from reader_mcp import TOOL, tool_result

DENIED = "PERMISSION_DENIED"


class Tools:
    def __init__(self, turn, exchange, authorize):
        self.exchange = exchange
        self.authorize = authorize
        self.routes = {}
        self.servers = []
        if turn.operations:
            self.add("runtime", turn.operations.path, turn.operations.token)
        if turn.reader and turn.token:
            self.add("curio-attachments", turn.reader, turn.token)

    def add(self, name, path, token):
        require(path and token, DENIED, 403)
        key = secrets.token_hex(24)
        self.routes[key] = (name, path, token)
        self.servers.append(
            AcpMcpServer.model_validate({"name": name, "serverId": key})
        )

    async def handle(self, packet, sid, ready):
        try:
            self.authorize()
            require(isinstance(packet, dict), DENIED, 403)
            name, path, token = self.routes[packet["serverId"]]
            method, key = packet["method"], packet["requestId"]
            params = packet.get("params", {})
            require(
                isinstance(key, str)
                and 0 < len(key) <= 512
                and isinstance(params, dict)
                and method in ("server/discover", "tools/list", "tools/call")
                and ("sessionId" not in packet or (sid and packet["sessionId"] == sid)),
                DENIED,
                403,
            )
            if method == "tools/call":
                # Discovery can precede session/new. Calls must be attributed
                # to this precise session and its live prompt.
                require(sid and ready and packet.get("sessionId") == sid, DENIED, 403)
                key = packet["toolCallId"]
                require(isinstance(key, str) and 0 < len(key) <= 512, DENIED, 403)
            if method == "server/discover":
                return {
                    "result": {
                        "resultType": "complete",
                        "ttlMs": 0,
                        "cacheScope": "private",
                        "supportedVersions": ["2026-07-28"],
                        "capabilities": {"tools": {}},
                    }
                }
            reader = name == "curio-attachments"
            if reader and method == "tools/list":
                return self.reply({"tools": [TOOL]})
            request = {"token": token, "arguments": params.get("arguments")}
            if reader:
                require(params.get("name") == TOOL["name"], DENIED, 403)
            else:
                request.update(method=method, id=key, name=params.get("name"))
            data = json.dumps(request, ensure_ascii=False, allow_nan=False).encode()
            require(len(data) <= 512 * 1024, DENIED, 403)
            result = json.loads(await self.exchange(path, data))
            self.authorize()
            return self.reply(tool_result(result) if reader else result)
        except (Fault, KeyError, TypeError, ValueError, OSError, RuntimeError):
            return {"error": {"code": -32602, "message": DENIED}}

    @staticmethod
    def reply(result):
        if "tools" in result:
            result.update(ttlMs=0, cacheScope="private")
        return {"result": {**result, "resultType": "complete"}}
