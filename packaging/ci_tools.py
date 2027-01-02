"""Provision verified packaging tools on native GitHub Actions runners."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from runtime_assets import MIB, BuildError, cached_download, regular, sources

MANIFEST = Path(__file__).with_name("ci-tools.json")
INNO_MINIMUM = (6, 7, 1)


def load_tools(target, path=MANIFEST):
    manifest = json.loads(path.read_bytes())
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise BuildError("CI 工具清单版本无效。")
    rows = manifest[target]
    if target == "windows-x64":
        version = rows["inno"]["version"]
        if not re.fullmatch(r"6\.[0-9]+\.[0-9]+", version) or tuple(map(int, version.split("."))) < INNO_MINIMUM:
            raise BuildError("CI 需要 Inno Setup 6.7.1 或更新的 6.x 版本。")
        filenames = {"inno": f"innosetup-{version}.exe"}
    else:
        version = rows["nfpm"]["version"]
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise BuildError("nFPM 版本无效。")
        arch = "aarch64" if target == "linux-arm64" else "x86_64"
        nfpm_arch = "arm64" if target == "linux-arm64" else "x86_64"
        filenames = {"appimagetool": f"appimagetool-{arch}.AppImage",
                     "appimage-runtime": f"runtime-{arch}", "nfpm": f"nfpm_{version}_Linux_{nfpm_arch}.tar.gz"}
    if rows.keys() != filenames.keys():
        raise BuildError(f"{target} 的 CI 工具清单不完整。")
    return {name: sources(rows[name], filename, mirror=False, limit=64 * MIB)
            for name, filename in filenames.items()}


def supported_iscc(path):
    if not path or not path.is_file():
        return False
    # ISCC.exe can report file version 0.0.0.0. Check the engine with ISPP,
    # using the same Ver/EncodeVer comparison as the branded installer.
    minimum = ", ".join(map(str, INNO_MINIMUM))
    probe = f"""#if Ver < EncodeVer({minimum}) || Ver >= EncodeVer(7, 0, 0)
#error "Unsupported Inno Setup compiler version"
#endif
[Setup]
AppName=Curio
AppVersion=1
DefaultDirName={{tmp}}\\Curio
OutputDir=.
"""
    try:
        result = subprocess.run([path, "/Q", "/O-", "-"], input=probe, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Cannot run {path}: {exc}", file=sys.stderr)
        return False
    return result.returncode == 0


def setup_inno(tool, out):
    search = shutil.which("iscc")
    default = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
    for path in (Path(search) if search else None, default / "Inno Setup 6/ISCC.exe"):
        if supported_iscc(path):
            return path.parent

    destination = out / "Inno Setup 6"
    installer = cached_download(tool, out / "downloads")
    subprocess.run([installer, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                    "/CURRENTUSER", f"/DIR={destination}"], check=True, timeout=240)
    if not supported_iscc(destination / "ISCC.exe"):
        raise BuildError(f"Inno Setup 安装后未通过 6.7.1 至 6.x 编译检查：{destination / 'ISCC.exe'}")
    return destination


def setup_linux(tools, out):
    downloads = out / "downloads"
    for name in ("appimagetool", "appimage-runtime"):
        file = out / name
        shutil.copyfile(cached_download(tools[name], downloads), file)
        file.chmod(0o755)
    archive = cached_download(tools["nfpm"], downloads)
    with tarfile.open(archive, "r:gz") as bundle:
        member = bundle.getmember("nfpm")
        if not member.isfile() or not 0 < member.size <= 128 * MIB:
            raise BuildError("nFPM 归档的可执行文件无效。")
        with bundle.extractfile(member) as source, (out / "nfpm").open("wb") as target:
            shutil.copyfileobj(source, target)
    (out / "nfpm").chmod(0o755)
    regular(out / "nfpm")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True, choices=("windows-x64", "linux-x64", "linux-arm64"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--github-path", type=Path)
    args = parser.parse_args()
    try:
        tools = load_tools(args.target)
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=True)
        tool_path = setup_inno(tools["inno"], out) if args.target == "windows-x64" else setup_linux(tools, out)
        if args.github_path:
            with args.github_path.open("a", encoding="utf-8") as stream:
                stream.write(f"{tool_path}\n")
        else:
            print(tool_path)
    except (BuildError, KeyError, ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as exc:
        print(f"CI 工具准备失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
