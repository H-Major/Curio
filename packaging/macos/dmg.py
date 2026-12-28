# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["dmgbuild==2.0.0"]
# ///
"""Lay out a signed Curio.app and an Applications shortcut without driving Finder."""

import sys
from pathlib import Path


def layout(app: Path) -> dict:
    return {
        "format": "UDZO",
        "files": [str(app)],
        "icon": str(app / "Contents/Resources/Curio.icns"),
        "symlinks": {"Applications": "/Applications"},
        "background": str(Path(__file__).with_name("install.png")),
        "window_rect": ((160, 120), (680, 440)),
        "icon_locations": {app.name: (172, 222), "Applications": (508, 222)},
        "icon_size": 104,
        "text_size": 14,
        "show_toolbar": False,
        "show_sidebar": False,
        "show_status_bar": False,
    }


if __name__ == "__main__":
    from dmgbuild import build_dmg

    build_dmg(sys.argv[2], "Curio", settings=layout(Path(sys.argv[1])))
