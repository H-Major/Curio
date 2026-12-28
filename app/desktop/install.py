"""Prepare the optional desktop installation using the existing platform setup."""

import os
import platform
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ASSETS = ROOT / "app/frontend/public"
ICON_RADIUS_RATIO = 8 / 32  # Aligns with favicon.svg (rx=8 on 32x32).


def rounded_icon(source: Path, size: int):
    from PIL import Image, ImageDraw

    image = Image.open(source).convert("RGBA")
    if image.size != (size, size):
        image = image.resize((size, size), Image.Resampling.LANCZOS)
    scale = 8 if size <= 64 else 4
    mask_size = size * scale
    mask = Image.new("L", (mask_size, mask_size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, mask_size - 1, mask_size - 1),
        radius=round(mask_size * ICON_RADIUS_RATIO),
        fill=255,
    )
    image.putalpha(mask.resize((size, size), Image.Resampling.BOX))
    return image


def write_windows_icon(source: Path, dest: Path):
    rounded_icon(source, 512).save(
        dest,
        format="ICO",
        sizes=[(px, px) for px in (16, 32, 48, 64, 128, 256)],
    )


def write_macos_icon(source: Path, dest: Path):
    from PIL import Image

    # Match the macOS 824 px icon body on a 1024 px canvas.
    canvas = Image.new("RGBA", (1024, 1024))
    canvas.paste(rounded_icon(source, 824), (100, 100))
    canvas.save(dest, format="ICNS")


def write_desktop_icons(source: Path, dest: Path, *, macos: bool = False):
    dest.mkdir(parents=True, exist_ok=True)
    rounded_icon(source, 192).save(dest / "curio.png", format="PNG")
    write_windows_icon(source, dest / "curio.ico")
    if macos:
        write_macos_icon(source, dest / "Curio.icns")


def sync(uv: str, mirror: bool, stage: Path):
    venv = HERE / ".venv"
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(venv))

    def run(*args):
        subprocess.run([uv, *args], env=env, cwd=HERE, check=True)

    if mirror:
        requirements = stage / "desktop.txt"
        run("venv", "--allow-existing", "--managed-python", "--python", "3.12", venv)
        run("export", "--frozen", "--no-emit-project", "-q", "-o", requirements)
        run(
            "pip",
            "install",
            "--python",
            venv,
            "--require-hashes",
            "--default-index",
            env["UV_DEFAULT_INDEX"],
            "-r",
            requirements,
        )
    else:
        run("sync", "--frozen", "--managed-python", "--python", "3.12")


def windows_shortcuts(tools: Path, folders=None):
    from win32com.client import Dispatch

    shell = Dispatch("WScript.Shell")
    owner = tools / "shortcut-id"
    if not owner.exists():
        with owner.open("x") as f:
            f.write(str(uuid4()))
    description = "Curio " + str(UUID(owner.read_text()))
    icon = tools / "curio.ico"
    write_windows_icon(ASSETS / "icon-512.png", icon)
    if folders is None:
        folders = [Path(shell.SpecialFolders(name)) for name in ("Programs", "Desktop")]
    for folder in folders:
        for name in ("Curio.lnk", f"{description}.lnk"):
            path = folder / name
            if path.is_symlink() or path.is_junction():
                continue
            shortcut = shell.CreateShortcut(str(path))
            if path.exists() and shortcut.Description != description:
                continue
            shortcut.TargetPath = str(
                Path(os.environ["SYSTEMROOT"]) / "System32/wscript.exe"
            )
            shortcut.Arguments = f'//NoLogo "{ROOT / "scripts/windows/open-curio.vbs"}"'
            shortcut.WorkingDirectory = str(ROOT)
            shortcut.IconLocation = str(icon)
            shortcut.Description = description
            shortcut.Save()
            break
        else:
            print(
                "Curio shortcut name is already in use. Existing shortcuts preserved."
            )


def mac_shortcuts(target: Path, tools: Path, home: Path):
    # A marker in the checkout lets us repair only our own dangling symlinks
    # after the user moves the repository.
    previous = tools / "shortcut-target"
    known = {str(target)}
    if previous.is_file():
        known.add(previous.read_text())
    for folder in (home / "Applications", home / "Desktop"):
        folder.mkdir(parents=True, exist_ok=True)
        for name in (target.name, "Curio (local)" + target.suffix):
            link = folder / name
            if link.is_symlink() and os.readlink(link) in known:
                if os.readlink(link) == str(target):
                    break
                link.unlink()
            if not os.path.lexists(link):
                link.symlink_to(target)
                break
        else:
            print("Curio 入口名称已被占用，原有项目已保留。")
    previous.write_text(str(target))


def bundle(tools: Path, stage: Path) -> Path:
    icon = tools / "Curio.icns"
    write_macos_icon(ASSETS / "icon-512.png", icon)
    subprocess.run(
        [
            HERE / ".venv/bin/python",
            "-I",
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            "--workpath",
            stage / "work",
            "--distpath",
            stage / "out",
            HERE / "Curio.spec",
        ],
        cwd=HERE,
        check=True,
    )
    destination = tools / "Curio.app"
    previous = stage / "previous.app"
    if destination.is_symlink():
        raise ValueError("Unexpected application link")
    if destination.exists():
        info = plistlib.loads((destination / "Contents/Info.plist").read_bytes())
        if info.get("CFBundleIdentifier") != "org.curiotree.desktop":
            raise ValueError("Existing application belongs to another installation")
        destination.rename(previous)
    try:
        (stage / "out/Curio.app").rename(destination)
    except OSError:
        if previous.exists():
            previous.rename(destination)
        raise
    return destination


def main():
    if sys.platform not in ("win32", "darwin"):
        return
    win = sys.platform == "win32"
    tools = ROOT / ".local" / ("windows" if win else "macos")
    uv = str(tools / "uv" / ("uv.exe" if win else "uv"))
    if win:
        sys.path.insert(0, str(HERE / "src"))
        from curio_desktop.runtime import evergreen

        windows_shortcuts(tools)
        if not evergreen():
            print(
                "WebView2 Runtime missing. Curio will use your browser. Optional installation: "
                "https://developer.microsoft.com/microsoft-edge/webview2/"
            )
    elif int(platform.mac_ver()[0].split(".")[0]) < 14:
        mac_shortcuts(ROOT / "scripts/macos/open-curio.command", tools, Path.home())
        return

    with tempfile.TemporaryDirectory(dir=tools) as directory:
        stage = Path(directory)
        sync(uv, "--mirror" in sys.argv, stage)
        if not win:
            mac_shortcuts(bundle(tools, stage), tools, Path.home())


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - isolate optional native UI failures
        sys.exit("Optional desktop setup failed. Browser access remains available.")
