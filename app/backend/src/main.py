import argparse
import os
import secrets
import sys
from pathlib import Path

import uvicorn

from db import Settings

_SESSION = "_CURIOTREE_RELOAD_SESSION"


def development_app():
    # Remove the supervisor's ephemeral cookie before any ACP process can inherit it.
    cookie = os.environ.pop(_SESSION)
    from api import build

    return build(session_cookie=cookie)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--reload", action="store_true", help="Reload backend Python sources"
    )
    reload = parser.parse_args().reload
    if reload:
        os.environ[_SESSION] = secrets.token_urlsafe(32)
    uvicorn.run(
        "main:development_app" if reload else "api:build",
        factory=True,
        reload=reload,
        reload_dirs=[str(Path(__file__).resolve().parent)] if reload else None,
        loop="asyncio:ProactorEventLoop" if sys.platform == "win32" else "auto",
        host="127.0.0.1",
        port=Settings().port,
        workers=1,
        access_log=False,
        proxy_headers=False,
    )
