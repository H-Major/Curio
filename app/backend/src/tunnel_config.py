"""Machine-local loopback tunnel port preference, independent of workspace data."""

import os
import re
from pathlib import Path

from pydantic import Field

from app_paths import LaunchError
from contracts import Contract
from db import Fault
from private_files import is_link, write_private

TUNNEL_PORT_FILE = "tunnel-port.json"
DEFAULT_TUNNEL_PORT = 8001


def env_tunnel_port() -> tuple[bool, int | None]:
    raw = os.getenv("CURIO_TUNNEL_PORT")
    if not raw:
        return False, None
    if raw == "off":
        return True, None
    if not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 65535:
        raise LaunchError("CURIO_TUNNEL_PORT 须为 1 至 65535 的端口号或 off。")
    return True, int(raw)


class TunnelPort(Contract):
    port: int | None = Field(default=None, ge=1, le=65535, strict=True)

    @classmethod
    def load(cls, path: Path) -> "TunnelPort":
        try:
            if not is_link(path):
                return cls.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            pass
        return cls(port=None)

    def save(self, path: Path) -> bytes:
        try:
            return write_private(path, self.model_dump())
        except OSError as exc:
            raise Fault("TUNNEL_PORT_SAVE_FAILED", 503) from exc


class UpdateTunnelPort(TunnelPort):
    previous: int | None = Field(default=None, ge=1, le=65535, strict=True)


class TunnelPortStatus(TunnelPort):
    saved_port: int | None = None
    active_port: int | None = None
    tunnel_active: bool
    env_override: bool
    local_port: int
    restart_required: bool
