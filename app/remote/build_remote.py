"""Build the local agent and/or a self-contained relay with production assets."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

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


def check_projection(python, *, update=False):
    # Use the backend environment, including the target runtime when packaging.
    generated = subprocess.check_output(
        [
            python,
            "-I",
            "-B",
            "-c",
            (
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "from remote.projection import manifest; sys.stdout.buffer.write(manifest())"
            ),
            ROOT.parent / "backend/src",
        ]
    )
    path = ROOT / "protocol/projection.json"
    if update:
        path.write_bytes(generated)
    elif not path.exists() or path.read_bytes() != generated:
        raise SystemExit(
            "Remote projection is stale. Run from the repository root: "
            "uv run --project app/backend python app/remote/build_remote.py sync-projection "
            "and review the protocol diff before rebuilding."
        )


def link_digest():
    # Include the embedded projection and linker inputs, but not relay or test sources.
    inputs = [ROOT / name for name in ("go.mod", "go.sum", "protocol/projection.json")]
    for folder in (
        "cmd/curio-link",
        "internal/node",
        "internal/direct",
        "internal/wire",
        "protocol",
    ):
        inputs.extend(
            path
            for path in sorted((ROOT / folder).glob("*.go"))
            if not path.name.endswith("_test.go")
        )
    version = json.loads((FRONT / "package.json").read_bytes())["version"]
    digest = hashlib.sha256(f"{sys.platform}:{platform.machine()}:{version}".encode())
    digest.update(Path(__file__).read_bytes())
    for path in inputs:
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def link_signature(binary, digest):
    stat = binary.stat()
    return f"{digest}:{stat.st_size}:{stat.st_mtime_ns}".encode()


def build_link(binary, go, env, *, automatic, stage=None):
    digest = link_digest()
    stamp = binary.with_name(binary.name + ".stamp")
    if automatic:
        if (
            binary.is_file()
            and stamp.is_file()
            and stamp.read_bytes() == link_signature(binary, digest)
        ):
            return
        if not Path(go).is_file():
            if binary.exists():
                raise SystemExit("Install Go 1.26+ to refresh the outdated curio-link.")
            print(
                "Remote connection unavailable. Install Go 1.26+ to build curio-link.",
                file=sys.stderr,
            )
            return
        print("Building curio-link...", flush=True)
    if stage is not None:
        binary = stage / binary.name
        stamp = stage / stamp.name
    compile_go(ROOT, "curio-link", binary, go, env)
    if digest != link_digest():
        raise SystemExit("curio-link inputs changed during compilation.")
    stamp.write_bytes(link_signature(binary, digest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "target",
        choices=["auto", "client", "site", "all", "sync-projection"],
        default="all",
        nargs="?",
    )
    parser.add_argument(
        "--stage-link",
        type=Path,
        help="Stage a development reload before the old agent exits.",
    )
    args = parser.parse_args()
    if args.stage_link and args.target != "auto":
        parser.error("--stage-link requires auto")
    target = args.target
    if target == "sync-projection":
        check_projection(sys.executable, update=True)
        return
    if target == "auto":
        if args.stage_link is None and os.environ.get("CURIO_BUILD_REMOTE") == "1":
            target = "client"
        elif (
            os.environ.get("CURIO_LINK_PATH")
            or os.environ.get("CURIO_BUILD_REMOTE") == "0"
        ):
            return
    if target != "site":
        check_projection(sys.executable)
    suffix = ".exe" if os.name == "nt" else ""
    go = shutil.which("go") or str(Path.home() / ".local/go/bin" / ("go" + suffix))
    pnpm = shutil.which("pnpm")
    if target != "auto" and not pnpm:
        parser.error("pnpm not found")
    env = dict(os.environ, VITE_USE_MOCK="false")
    if target in ("client", "all"):
        subprocess.run([pnpm, "build:mount"], cwd=FRONT, env=env, check=True)
    if target != "site":
        build_link(
            ROOT / "bin" / ("curio-link" + suffix),
            go,
            env,
            automatic=target == "auto",
            stage=args.stage_link,
        )
    if target in ("site", "all"):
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
    try:
        main()
    except subprocess.CalledProcessError as exc:
        # The compiler or projection exporter already printed the cause.
        raise SystemExit(exc.returncode) from None
