"""Small real ASGI and signed-in client fixtures. Never use the user's data root."""

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from api import build
from db import ROOT, Settings
from listeners import Entry

LOCAL = "https://localhost:8000"
PUBLIC = "https://chat.example.org"
API = "/api/v1"


def bundle(tmp: Path):
    root = tmp / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_bytes(b'<script src="/assets/ui.js"></script>')
    (root / "assets/ui.js").write_bytes(b"void 0")
    manifest = {
        "version": json.loads((ROOT.parent / "frontend/package.json").read_bytes())[
            "version"
        ],
        "mock": False,
        "assets": {
            p: hashlib.sha256((root / p).read_bytes()).hexdigest()
            for p in ("index.html", "assets/ui.js")
        },
    }
    (root / "curiotree-build.json").write_text(json.dumps(manifest))
    return root


def application(tmp: Path, **kwargs):
    return build(
        settings=Settings(data=tmp / "state", provider="fake"),
        dist=bundle(tmp),
        tunnel_configured=True,
        **kwargs,
    )


def browser(app, entry="local", *, base=None):
    return TestClient(
        Entry(app, entry),
        base_url=base or (LOCAL if entry == "local" else PUBLIC),
        client=("127.0.0.1", 40000),
    )
