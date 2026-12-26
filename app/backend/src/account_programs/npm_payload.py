"""Shared file policy for disk and desktop copies of the dsh npm tree."""

from db import require

from .host_files import INVALID

REQUIRED = (
    "lib/bin.js",
    "node_modules/@deepseek-ai/dsh-base/cordis.patch.yml",
    "node_modules/@deepseek-ai/dsh-acp-app/cordis.patch.yml",
)
MANIFEST = "node_modules/@earendil-works/pi-ai/dist/providers/data/.manifest.json"
EXTENSIONS = frozenset(
    {
        ".js",
        ".json",
        ".mjs",
        ".cjs",
        ".wasm",
        ".node",
        ".yml",
        ".yaml",
        ".md",
        ".txt",
        ".css",
        ".html",
    }
)


def check_package(data):
    require(
        isinstance(data, dict)
        and data.get("name") == "@deepseek-ai/dsh"
        and isinstance(data.get("bin"), dict)
        and data["bin"].get("dsh") == "lib/bin.js",
        INVALID,
        422,
    )


def included(path):
    require(
        path.name.lower()
        not in {
            "credentials.json",
            "auth.json",
            "tokens.json",
            "settings.json",
            "config.json",
        }
        and path.suffix.lower() != ".pem",
        INVALID,
        422,
    )
    return path.suffix.lower() in EXTENSIONS
