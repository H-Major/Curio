"""Read native metadata and selected history under the delegated account."""

import json
import sys
from pathlib import Path


def run(selection):
    if selection is None:
        from harness_plugins.project_index import collect

        return {"projects": collect()}

    from development.session_import import read, scan

    # worker.enter has already verified the bound directory before exec.
    found, unavailable = scan(Path.cwd())
    return {
        "sessions": [row.model_dump() for row, _ in found.values()],
        "unavailable": unavailable,
        "turns": {
            key: [pair.model_dump() for pair in read(found[key][1])]
            for key in selection
            if key in found
        },
    }


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    print(json.dumps(run(json.loads(sys.argv[1])), ensure_ascii=False))
