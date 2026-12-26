"""Run the project intake on a private socket, separate from the Curio API."""

import os

import uvicorn
from account_programs.workers.common import atomic, ensure
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from fastapi.responses import FileResponse
from isolation.platforms.linux.supervisor import LOCAL_KEYS, local_socket

from .hq_project import intake

HOME = LOCAL_KEYS.parent
SOCKET = local_socket()
DB = HOME / "review.sqlite3"
PUBLIC = HOME / "execution.json"


def private(name):
    path = HOME / (name + ".ed25519")
    ensure(not path.is_symlink() and path.stat().st_mode & 0o077 == 0)
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())


def initialize():
    os.umask(0o077)
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    ensure(HOME.stat().st_uid == os.getuid() and not HOME.stat().st_mode & 0o077)
    config = HOME / "public.json"
    keys = {}
    for name in ("receipt", "execution"):
        file = HOME / (name + ".ed25519")
        if not file.exists() and not (config.exists() or DB.exists() or PUBLIC.exists()):
            with file.open("xb") as stream:
                stream.write(Ed25519PrivateKey.generate().private_bytes_raw())
        keys[name] = private(name).public_key().public_bytes_raw().hex()
    if config.exists():
        from harness_versions import metadata as md

        ensure(md.strict_json(config.read_bytes()) == keys)
    else:
        atomic(config, keys)


def serve():
    app = intake(DB, private("receipt"), check_source=False)

    @app.get("/execution.json")
    async def catalog():
        if not PUBLIC.is_file():
            raise HTTPException(404)
        return FileResponse(PUBLIC, media_type="application/json", headers={"Cache-Control": "no-store"})

    uvicorn.run(app, uds=str(SOCKET), access_log=False, proxy_headers=False, workers=1)


if __name__ == "__main__":
    serve()
