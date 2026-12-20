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
    (root / "assets").mkdir(parents=True, exist_ok=True)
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
    app = build(
        settings=Settings(data=tmp / "state", provider="fake"),
        dist=bundle(tmp),
        tunnel_configured=True,
        **kwargs,
    )

    # M1 protocol tests stand in for M2's provisioning worker only.
    async def activate(identifier):
        with app.state.identity.store.transaction() as db:
            changed = db.execute(
                "UPDATE users SET state='active',revision=revision+1 WHERE id=? AND state='provisioning'",
                (identifier,),
            )
            db.execute("DELETE FROM maintenance_jobs WHERE user_id=?", (identifier,))
        return changed.rowcount == 1

    app.state.identity.provision = activate
    return app


def browser(app, entry="local", *, base=None):
    return TestClient(
        Entry(app, entry),
        base_url=base or (LOCAL if entry == "local" else PUBLIC),
        client=("127.0.0.1", 40000),
    )


def bootstrap(client):
    result = client.get(API + "/auth/session")
    assert result.status_code == 200
    return result.json()


def call(client, view, method, path, body=None, *, version=None, **headers):
    base = {
        "Origin": str(client.base_url).rstrip("/"),
        "X-CSRF-Token": view["csrf_token"],
    }
    if "session" in view:
        base["X-Session-Id"] = view["session"]["id"]
    if version is not None:
        base["If-Match"] = f'"{version}"'
    if method in {"POST", "PUT", "PATCH"} and body is None:
        body = {}
    return client.request(method, API + path, headers=base | headers, json=body)


def login(client, email, password, remember=True):
    result = call(
        client,
        bootstrap(client),
        "POST",
        "/auth/login",
        {"email": email, "password": password, "remember": remember},
    )
    assert result.status_code == 200, result.text
    return result.json()


def initialize(client, code, password, email="admin@example.org"):
    result = call(
        client,
        bootstrap(client),
        "POST",
        "/auth/setup",
        {
            "email": email,
            "password": password,
            "password_confirm": password,
            "setup_code": code,
        },
    )
    assert result.status_code == 201, result.text
    return login(client, email, password)
