"""Production build receipt shared by the server and the standalone packager."""

import hashlib
import json
import re
import stat
from pathlib import Path

from private_files import is_link

ASSET_PATH = re.compile(
    r"assets/[a-zA-Z0-9_.$+-]+\.(?:js|mjs|css|woff2?|ttf|svg|png|webp|jpg|wasm)"
)
PUBLIC_ASSETS = {
    "favicon.svg": "image/svg+xml",
    "apple-touch-icon.png": "image/png",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "icon-maskable-512.png": "image/png",
    "manifest.webmanifest": "application/manifest+json",
    "notosanssc-OFL.txt": "text/plain",
    "resource-han-rounded-OFL.txt": "text/plain",
}
RECEIPT = "curio-build.json"
MAX_BUILD_BYTES = 128 * 1024 * 1024


def _regular(path: Path, limit: int) -> bytes:
    info = path.lstat()
    if is_link(path) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
        raise ValueError("Invalid production resource file")
    with path.open("rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Production resources exceed the size limit")
    return data


def load_build(root: Path, version: str) -> tuple[bytes, dict[str, bytes]]:
    if is_link(root) or is_link(root / "assets"):
        raise ValueError("Production resource directory must not be a link")
    raw = _regular(root / RECEIPT, 2_000_000)
    receipt = json.loads(raw)
    if (
        not isinstance(receipt, dict)
        or receipt.get("version") != version
        or receipt.get("mock") is not False
        or not isinstance(receipt.get("assets"), dict)
        or "index.html" not in receipt["assets"]
    ):
        raise ValueError("Expected a matching non-Mock production build receipt")
    files: dict[str, bytes] = {}
    remaining = MAX_BUILD_BYTES
    for name, expected in receipt["assets"].items():
        if name != "index.html" and name not in PUBLIC_ASSETS and not ASSET_PATH.fullmatch(name):
            raise ValueError("Invalid production asset name")
        data = _regular(root / name, remaining)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Production asset digest mismatch: {name}")
        remaining -= len(data)
        files[name] = data
    if not files["index.html"] or not any(name.endswith(".js") for name in files):
        raise ValueError("Production build is missing HTML or JavaScript")
    return raw, files
