# PyInstaller evaluates this file on macOS. The app hosts only the native client.
import json
from pathlib import Path

base = Path(SPECPATH)
version = json.loads((base.parent / "frontend/package.json").read_bytes())["version"]
analysis = Analysis(
    [str(base / "start.py")],
    pathex=[str(base / "src")],
    hiddenimports=["webview.platforms.cocoa", "WebKit", "Foundation", "AppKit"],
    excludes=["webview.platforms.qt", "webview.platforms.winforms", "webview.platforms.gtk"],
)
archive = PYZ(analysis.pure)
exe = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="Curio",
          console=False, argv_emulation=False)
collection = COLLECT(exe, analysis.binaries, analysis.datas, name="Curio")
app = BUNDLE(
    collection, name="Curio.app", version=version, bundle_identifier="org.curiotree.desktop",
    icon=str(base.parents[1] / ".local/macos/Curio.icns"),
    info_plist={
        "NSAppTransportSecurity": {
            "NSExceptionDomains": {
                "localhost": {"NSExceptionAllowsInsecureHTTPLoads": True},
                "curio-dev.localhost": {"NSExceptionAllowsInsecureHTTPLoads": True},
            },
        },
        "NSMicrophoneUsageDescription": "在你开始语音输入后，Curio 使用麦克风将说话内容转成文字。",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
    },
)
