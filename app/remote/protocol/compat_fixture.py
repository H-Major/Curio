"""Build the RC-18 alternate agent in isolation, leaving the shipped manifest intact."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
destination = root / "bin"
destination.mkdir(exist_ok=True)
schema = json.loads((root / "protocol/projection.json").read_bytes())
schema["api_protocol_major"] = 2
operation = next(
    op
    for op in schema["operations"]
    if op["method"] == "GET" and op["template"] == "/projects"
)
operation["template"] = "/projects-v2"
body = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
(destination / "projection-v2.json").write_bytes(body)
with TemporaryDirectory() as tmp:
    staging = Path(tmp)
    for name in ("go.mod", "go.sum"):
        shutil.copyfile(root / name, staging / name)
    for name in ("protocol", "cmd/curio-link", "internal/node", "internal/direct", "internal/wire"):
        shutil.copytree(root / name, staging / name)
    (staging / "protocol/projection.json").write_bytes(body)
    subprocess.run(
        [
            "go",
            "build",
            "-mod=readonly",
            "-o",
            destination / "curio-link-v2",
            "./cmd/curio-link",
        ],
        cwd=tmp,
        check=True,
    )
