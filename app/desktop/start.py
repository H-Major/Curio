"""Run from the desktop venv on Windows or from Curio.app on macOS."""

import json
import logging
import os
import platform
import subprocess
import sys
from pathlib import Path


def main():
    packaged = getattr(sys, "frozen", False)
    if packaged:
        # The bundle always lives under <checkout>/.local/macos. System
        # shortcuts point to it, so moving the checkout needs no embedded paths.
        root = Path(sys.executable).resolve().parents[5]
    else:
        root = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(root / "app/desktop/src"))

    if sys.argv[1:] != ["--attach"]:
        if packaged and sys.platform == "darwin":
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
        if not packaged or int(platform.mac_ver()[0].split(".")[0]) < 14:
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
    version = json.loads((root / "app/frontend/package.json").read_bytes())["version"]
    run(launch, root / ".local/windows/curio.ico", version)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - isolate optional native UI failures
        # The launcher falls back on EOF. No raw GUI exceptions or auth URLs.
        sys.exit(1)
