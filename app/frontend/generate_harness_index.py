"""Build the reviewed client forms from the driver-free Python registry."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "src/lib/harnessIndex.json"


def render():
    sys.path.insert(0, str(ROOT.parent / "backend/src"))
    from harness_plugins.registry import BUILTINS

    forms = {}
    for spec in BUILTINS.all():
        forms[spec.id] = {
            "display_name": spec.display_name,
            "icon_key": spec.icon_key,
            "features": spec.features.public(),
            "flow": {
                "native": "native",
                "device": "device",
                "provider": "provider",
                "key": "callback",
                "oauth_key": "confirm",
            }[spec.routes],
            "dualProgram": spec.program.paired,
            "login": "https://" + spec.login_host + spec.login_path if spec.login_host else "",
        }
        if spec.login_redirect:
            forms[spec.id]["redirect"] = spec.login_redirect
            forms[spec.id]["keyKind"] = spec.key_profile.kind
            forms[spec.id]["loginKind"] = spec.login_kind
        if browser := spec.browser_login:
            forms[spec.id]["browser"] = {
                "login": "https://" + spec.login_host + browser.path,
                "parameters": dict(browser.parameters),
            }
    return json.dumps(forms, ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != text:
            sys.exit("Refresh the frontend forms: python app/frontend/generate_harness_index.py")
    else:
        OUTPUT.write_text(text, encoding="utf-8", newline="\n")
