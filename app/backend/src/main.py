import uvicorn

from api import build
from db import Settings

cfg = Settings()
app = build(cfg)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=cfg.port,
        workers=1,
        access_log=False,
        proxy_headers=False,
    )
