"""Check the final, optionally stapled disk image before computing release hashes."""

import json
import plistlib
import subprocess
import tempfile
from pathlib import Path

from package_formats import MAC_DESKTOP_APP
from runtime_assets import BuildError, digest, regular
from smoke import CORE_IMPORTS, DESKTOP_IMPORTS, isolated_environment


# CORE_IMPORTS puts the mounted app's backend on sys.path.
MACOS_IMPORTS = CORE_IMPORTS + """
import asyncio
from development import host

if host.MACOS_RELEASED:
    project = Path.home() / "开发项目"
    project.mkdir()
    directory = asyncio.run(host.call("resolve", path=str(project)))
    assert Path(directory["path"]).samefile(project)
"""


def verify_contents(volume, version, node_hash, codesign, env, *, smoke):
    app = volume / "Curio.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    shortcut = volume / "Applications"
    if not shortcut.is_symlink() or shortcut.readlink() != Path("/Applications"):
        raise BuildError("DMG 缺少指向 /Applications 的安装替身。")
    if app.is_symlink() or not app.is_dir():
        raise BuildError("DMG 缺少 Curio.app。")
    subprocess.run([codesign, "--verify", "--deep", "--strict", app], env=env, check=True, timeout=120)
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    marker = json.loads((resources / "curio-package.json").read_bytes())
    expected = {"target": "macos-arm64", "format": "dmg", "version": version, "node_sha256": node_hash}
    if (info.get("CFBundleExecutable") != "Curio"
            or info.get("CFBundleShortVersionString") != version or info.get("CFBundleVersion") != version
            or any(marker.get(key) != value for key, value in expected.items())):
        raise BuildError("DMG 中的应用版本、平台或运行时清单不匹配。")
    node = resources / "runtime/node/node"
    regular(node)
    if digest(node) != node_hash:
        raise BuildError("DMG 内置 Node 与审定摘要不一致。")
    subprocess.run([codesign, "--verify", "--strict", node], env=env, check=True, timeout=30)
    launcher = contents / "MacOS/Curio"
    regular(launcher)
    if not smoke:
        return
    folder = volume.parent
    env = isolated_environment(env, folder / "home", folder / "data", 0)
    if subprocess.check_output([launcher, "--version"], env=env, cwd=folder, timeout=15).strip() != version.encode():
        raise BuildError("DMG 启动程序版本与发布版本不一致。")
    # Developer ID signing enables library validation after the staging smoke.
    python = resources / "python/bin/python3"
    desktop = app / MAC_DESKTOP_APP / "Contents/MacOS/Curio"
    if subprocess.check_output([desktop, "--version"], env=env, cwd=folder, timeout=15).strip() != version.encode():
        raise BuildError("程序坞入口未找到当前安装的 Curio 启动程序。")
    subprocess.run([python, "-I", "-B", "-c", MACOS_IMPORTS, resources],
                   cwd=folder, env=env, check=True, timeout=60)
    env.update(CURIO_APP_ROOT=str(resources), CURIO_DESKTOP_SITE=str(resources / "desktop-site"))
    subprocess.run([desktop, "-I", "-B", "-c", DESKTOP_IMPORTS, resources],
                   cwd=folder, env=env, check=True, timeout=60)


def verify_dmg(product, version, node_hash, tools, env, *, smoke=True):
    # Never detach a user's existing /Volumes/Curio mount.
    with tempfile.TemporaryDirectory(prefix="curio-dmg-") as tmp:
        volume = Path(tmp).resolve() / "mounted"
        tool = tools["hdiutil"]
        subprocess.run([tool, "attach", "-readonly", "-nobrowse", "-mountpoint", volume, product],
                       env=env, check=True, timeout=120)
        try:
            verify_contents(volume, version, node_hash, tools["codesign"], env, smoke=smoke)
        finally:
            subprocess.run([tool, "detach", volume], env=env, check=True, timeout=60)
    print("DMG 成品签名、安装替身、版本与内置 Node 复验通过。", flush=True)
