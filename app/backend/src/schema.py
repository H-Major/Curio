import json
from pathlib import Path
from tempfile import TemporaryDirectory

from api import build
from contracts import client_events, server_events
from db import Settings
from workspace import build as workspace_app

if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        cfg = Settings(data=Path(tmp))
        app = build(settings=cfg)
        # Offline schema assembly never mounts a real workspace on a listener.
        app.include_router(workspace_app(cfg).router)
        for name, model in [
            ("openapi", app.openapi()),
            ("ws-client", client_events.json_schema()),
            ("ws-server", server_events.json_schema()),
        ]:
            Path(name + ".json").write_text(
                json.dumps(model, ensure_ascii=False, indent=2) + "\n"
            )
