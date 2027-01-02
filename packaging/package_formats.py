"""Platform wrappers around the assembled Curio application tree."""

import json
import plistlib
import shutil
import subprocess
import sys
import tarfile
import zipfile
from contextlib import nullcontext
from pathlib import Path
from string import Template

from runtime_assets import BuildError, regular

HERE = Path(__file__).resolve().parent
MAC_DESKTOP_APP = Path("Contents/Helpers/Curio.app")
FORMATS = {
    "windows-x64": ("inno", "portable-zip"),
    "windows-arm64": ("inno", "portable-zip"),
    "linux-x64": ("appimage", "deb", "tar-gz"),
    "linux-arm64": ("appimage", "deb", "tar-gz"),
    "macos-arm64": ("dmg",),
}
REQUIRED = {
    "inno": ("iscc",),
    "appimage": ("appimagetool",),
    "deb": ("nfpm",),
    "dmg": ("codesign", "hdiutil", "SetFile", "tiffutil"),
}


def mac_bundle(stage, app, version):
    contents = app / "Contents"
    resources = contents / "Resources"
    shutil.copytree(stage, resources, symlinks=True)
    (contents / "MacOS").mkdir()
    (resources / "Curio").replace(contents / "MacOS/Curio")
    shutil.copy2(resources / "assets/Curio.icns", resources / "Curio.icns")
    info = plistlib.loads((HERE / "macos/Info.plist.tmpl").read_bytes())
    info.update(CFBundleShortVersionString=version, CFBundleVersion=version)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))

    desktop = app / MAC_DESKTOP_APP / "Contents"
    (desktop / "MacOS").mkdir(parents=True)
    (desktop / "Resources").mkdir()
    (resources / "CurioDock").replace(desktop / "MacOS/Curio")
    shutil.copy2(resources / "python/bin/python3", desktop / "MacOS/CurioWindow")
    shutil.copy2(resources / "Curio.icns", desktop / "Resources/Curio.icns")
    # Keep the native window's bundle identity while using the outer app's Python libraries.
    libraries = f"../../../../Resources/python/lib/python{sys.version_info.major}.{sys.version_info.minor}"
    (desktop / "Resources/CurioWindow._pth").write_text(
        f"{libraries}\n{libraries}/lib-dynload\n{libraries}/site-packages\n", encoding="utf-8"
    )
    # Python looks beside its executable. Keep the regular file in Resources
    # so codesign does not treat the configuration as nested executable code.
    (desktop / "MacOS/CurioWindow._pth").symlink_to("../Resources/CurioWindow._pth")
    info.pop("LSUIElement")
    info["CFBundleIdentifier"] = "org.curiotree.desktop.window"
    (desktop / "Info.plist").write_bytes(plistlib.dumps(info))
    return resources, contents / "MacOS/Curio"


def make_package(fmt, stage, output, work, version, tools, webview, env, *, target, apple_signing=None):
    if fmt == "portable-zip":
        base = f"Curio-{version}-{target}"
        product = output / f"{base}-portable.zip"
        with zipfile.ZipFile(product, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for path in sorted(stage.rglob("*")):
                archive.write(path, Path(base) / path.relative_to(stage))
    elif fmt == "tar-gz":
        arch = {"linux-x64": "x86_64", "linux-arm64": "arm64"}[target]
        base = f"Curio-{version}-linux-{arch}"
        product = output / (base + ".tar.gz")
        with tarfile.open(product, "x:gz", compresslevel=6) as archive:
            archive.add(stage, arcname=base)
    elif fmt == "appimage":
        arch = "aarch64" if target == "linux-arm64" else "x86_64"
        product = output / f"Curio-{version}-linux-{arch}.AppImage"
        appdir = work / "Curio.AppDir"
        shutil.copytree(stage, appdir, symlinks=True)
        for name in ("AppRun", "curio.desktop"):
            shutil.copy2(HERE / "linux" / name, appdir / name)
        (appdir / "AppRun").chmod(0o755)
        shutil.copy2(stage / "assets/curio.png", appdir / "curio.png")
        (appdir / ".DirIcon").symlink_to("curio.png")
        command = [tools["appimagetool"], "--no-appstream"]
        if runtime := env.get("APPIMAGETOOL_RUNTIME_FILE"):
            command.extend(("--runtime-file", runtime))
        subprocess.run([*command, appdir, product], cwd=work,
                       env=env | {"ARCH": arch, "APPIMAGE_EXTRACT_AND_RUN": "1"}, check=True)
    elif fmt == "deb":
        arch = "arm64" if target == "linux-arm64" else "amd64"
        product = output / f"Curio-{version}-linux-{arch}.deb"
        desktop = work / "curio.desktop"
        template = (HERE / "linux/curio.desktop").read_text(encoding="utf-8")
        desktop.write_text(template.replace("Exec=curio\n", "Exec=/usr/bin/curio\n"), encoding="utf-8")
        config = work / "nfpm.yaml"
        values = {"arch": arch, "version": version, "stage": str(stage) + "/", "desktop": str(desktop),
                  "icon": str(stage / "assets/curio.png")}
        template = Template((HERE / "linux/nfpm.yaml").read_text(encoding="utf-8"))
        config.write_text(template.substitute({key: json.dumps(value) for key, value in values.items()}),
                          encoding="utf-8")
        subprocess.run([tools["nfpm"], "package", "--packager", "deb", "--config",
                        config, "--target", product], cwd=work, env=env, check=True)
    elif fmt == "inno":
        if webview is None:
            raise BuildError("安装器缺少已校验的 WebView2 Bootstrapper。")
        base = f"Curio-{version}-{target}-setup"
        arch = "arm64" if target == "windows-arm64" else "x64compatible"
        product = output / (base + ".exe")
        subprocess.run([tools["iscc"], "/Q", f"/DCurioArch={arch}", f"/DCurioVersion={version}", f"/DStageDir={stage}",
                        f"/DWebViewPath={webview}", f"/O{output}", f"/F{base}", HERE / "windows/curio.iss"],
                       cwd=work, env=env, check=True)
    elif fmt == "dmg":
        product = output / f"Curio-{version}-macos-arm64.dmg"
        app = work / "Curio.app"
        mac_bundle(stage, app, version)
        session = apple_signing.session(tools["codesign"]) if apple_signing else nullcontext()
        with session as signing:
            if signing:
                signing.sign_app(app)
            else:
                subprocess.run([tools["codesign"], "--force", "--deep", "--sign", "-", app],
                               cwd=work, env=env, check=True)
            subprocess.run([tools["uv"], "run", "--locked", "--python", "3.12", "--script",
                            HERE / "macos/dmg.py", app, product], cwd=work, env=env, check=True)
            subprocess.run([tools["hdiutil"], "verify", product], cwd=work, env=env, check=True)
            if signing:
                signing.notarize(product)
    else:
        raise BuildError(f"未知输出格式：{fmt}")
    if regular(product).st_size == 0:
        raise BuildError(f"{fmt} 生成了空产物。")
    return product
