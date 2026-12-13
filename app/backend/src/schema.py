import json
from pathlib import Path
from tempfile import TemporaryDirectory

from api import build
from contracts import client_events, server_events
from db import Settings

if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        app = build(Settings(data=Path(tmp)))
        for name, model in [
            ("openapi", app.openapi()),
            ("ws-client", client_events.json_schema()),
            ("ws-server", server_events.json_schema()),
        ]:
            Path(name + ".json").write_text(
                json.dumps(model, ensure_ascii=False, indent=2) + "\n"
            )
