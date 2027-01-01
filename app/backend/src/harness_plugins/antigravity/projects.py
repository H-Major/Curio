import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from ..project_files import rows


def projects():
    for folder in ("antigravity", "antigravity-cli"):
        db = Path.home() / ".gemini" / folder / "conversation_summaries.db"
        for (raw,) in rows(
            db, "SELECT DISTINCT workspace_uris FROM conversation_summaries"
        ):
            try:
                uris = json.loads(raw)
            except (ValueError, TypeError, RecursionError):
                continue
            if not isinstance(uris, list):
                continue
            for uri in uris:
                if not isinstance(uri, str):
                    continue
                try:
                    parts = urlsplit(uri)
                    if parts.scheme == "file" and parts.netloc in ("", "localhost"):
                        yield url2pathname(parts.path), None
                except (ValueError, OSError):
                    continue
