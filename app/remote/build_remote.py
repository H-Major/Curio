"""Build the local agent and/or a self-contained relay with production assets."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
FRONT = ROOT.parent / "frontend"


def stage_mount(source: Path, dest: Path):
    """Copy only the files in this build's remote mount manifest."""
    if source.is_symlink() or (source / "manifest.json").is_symlink():
        raise ValueError("invalid mount directory")
    raw = (source / "manifest.json").read_bytes()
    manifest = json.loads(raw)
    projection = (ROOT / "protocol/projection.json").read_bytes()
    if (
        manifest["mount"] != 1
        or manifest["projection_id"] != hashlib.sha256(projection).hexdigest()
        or manifest["api_protocol_major"]
        != json.loads(projection)["api_protocol_major"]
    ):
        raise ValueError("incompatible remote projection")
    dest.mkdir(parents=True, exist_ok=True)
    paths = set()
    for item in manifest["assets"]:
        name = item["path"]
        path = source / name
        if (
            not name.startswith("assets/")
            or name in paths
            or "\\" in name
            or ".." in name.split("/")
            or path.suffix in {".map", ".html"}
            or not path.resolve().is_relative_to(source.resolve())
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_size != item["size"]
        ):
            raise ValueError("invalid remote asset")
        paths.add(name)
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest / name)
    if not {manifest["entry"], *manifest["styles"]} <= paths:
        raise ValueError("missing remote asset")
    (dest / "manifest.json").write_bytes(raw)


def compile_go(directory, tool, binary, go, env):
    binary.parent.mkdir(parents=True, exist_ok=True)
    version = json.loads((FRONT / "package.json").read_bytes())["version"]
    flags = f"-s -w -X curio/remote/internal/wire.AppVersion={version}"
    if tool == "curio-link" and os.name == "nt":
        flags += " -H=windowsgui"
    if tool == "curio-relay":
        flags += f" -X curio/remote/internal/site.Version={version}"
    subprocess.run(
        [
            go,
            "build",
            "-trimpath",
            "-mod=readonly",
            "-ldflags",
            flags,
            "-o",
            binary,
            "./cmd/" + tool,
        ],
        cwd=directory,
        env=env | {"CGO_ENABLED": "0"},
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "target", choices=["client", "site", "all"], default="all", nargs="?"
    )
    args = parser.parse_args()
    go = shutil.which("go") or str(Path.home() / ".local/go/bin/go")
    pnpm = shutil.which("pnpm")
    if not pnpm:
        parser.error("pnpm not found")
    suffix = ".exe" if os.name == "nt" else ""
    env = dict(os.environ, VITE_USE_MOCK="false")
    if args.target != "site":
        subprocess.run([pnpm, "build:mount"], cwd=FRONT, env=env, check=True)
        compile_go(ROOT, "curio-link", ROOT / "bin" / ("curio-link" + suffix), go, env)
    if args.target != "client":
        subprocess.run([pnpm, "build:portal"], cwd=FRONT, env=env, check=True)
        # Clean embedding directory on every build. Never mix two portal versions.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("go.mod", "go.sum"):
                shutil.copyfile(ROOT / name, work / name)
            for name in ("cmd/curio-relay", "internal", "protocol"):
                shutil.copytree(
                    ROOT / name, work / name, ignore=shutil.ignore_patterns("portal")
                )
            shutil.copytree(FRONT / "portal-dist", work / "internal/relay/portal")
            compile_go(
                work, "curio-relay", ROOT / "bin" / ("curio-relay" + suffix), go, env
            )


if __name__ == "__main__":
    main()
