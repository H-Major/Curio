"""Run from the desktop venv on Windows or from Curio.app on macOS."""

import logging
import os
import platform
import stat
import subprocess
import sys
from pathlib import Path


def bundled_site(root: Path, source: Path) -> Path | None:
    raw = os.environ.get("CURIO_APP_ROOT")
    if raw is None:
        return None
    marker = root / "curio-package.json"
    site = root / "desktop-site"
    if (
        Path(raw) != root
        or Path(os.environ.get("CURIO_DESKTOP_SITE", "")) != site
        or any(p.is_symlink() or p.is_junction() for p in (site, source, *source.parents))
        or marker.is_junction()
        or not stat.S_ISREG(marker.lstat().st_mode)
        or not site.is_dir()
    ):
        raise ValueError("Invalid desktop installation")
    return site


def main():
    frozen = getattr(sys, "frozen", False)
    site = None
    if frozen:
        # The bundle always lives under <checkout>/.local/macos. System
        # shortcuts point to it, so moving the checkout needs no embedded paths.
        root = Path(sys.executable).resolve().parents[5]
    else:
        root = Path(__file__).resolve().parents[2]
        source = root / "app/desktop/src"
        site = bundled_site(root, source)
        sys.path.insert(0, str(source))
        if site is not None:
            sys.path.insert(1, str(site))

    if sys.argv[1:] != ["--attach"]:
        if frozen and sys.platform == "darwin":
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("_PYI_", "PYINSTALLER_", "DYLD_"))
            }
            subprocess.Popen(
                [str(root / "scripts/macos/open-curio.command")],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        return
    if sys.platform == "darwin":
        if (not frozen and site is None) or int(platform.mac_ver()[0].split(".")[0]) < 14:
            return
        os.umask(0o077)
    elif sys.platform != "win32":
        return
    else:
        from curio_desktop.runtime import evergreen

        if not evergreen():
            return

    from curio_desktop.policy import Launch
    from curio_desktop.window import run

    logging.disable(logging.CRITICAL)
    launch = Launch.parse(sys.stdin.buffer.readline(16384))
    if sys.platform == "darwin" and site is not None:
        icon = root / "Curio.icns"
    else:
        icon = root / ("assets/curio.ico" if site is not None else ".local/windows/curio.ico")
    run(launch, icon, root / "app/desktop/assets/fonts")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - isolate optional native UI failures
        # The launcher falls back on EOF. No raw GUI exceptions or auth URLs.
        sys.exit(1)
