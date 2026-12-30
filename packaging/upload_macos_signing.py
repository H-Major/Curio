"""Upload the local macOS release signing materials to GitHub Actions."""

import argparse
import base64
import os
import subprocess
from pathlib import Path

from runtime_assets import BuildError
from signing import APPLE_KEYS, configuration

SIGNING_DIR = Path(__file__).resolve().parents[1] / "macos-signing"
SIGNING_FILES = {
    "APPLE_CERT_BASE64": "developer-id.p12",
    "APPLE_NOTARY_KEY_BASE64": "notary-key.p8",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="Target GitHub repository (OWNER/REPO)")
    args = parser.parse_args()

    try:
        values = {key: os.environ.get(key, "") for key in APPLE_KEYS}
        for key, filename in SIGNING_FILES.items():
            path = SIGNING_DIR / filename
            try:
                data = path.read_bytes()
            except OSError:
                raise BuildError(f"无法读取签名文件：{path}") from None
            if not data:
                raise BuildError(f"签名文件为空：{path}")
            values[key] = base64.b64encode(data).decode("ascii")
        values = configuration(values, APPLE_KEYS)
    except BuildError as error:
        parser.exit(1, f"{error}\n")

    # Only pass the GitHub CLI the value it is uploading, via stdin.
    gh_env = {key: value for key, value in os.environ.items() if key not in APPLE_KEYS}
    for key, value in values.items():
        try:
            subprocess.run(
                ["gh", "secret", "set", key, "--repo", args.repo, "--app", "actions"],
                input=value.encode("utf-8"), env=gh_env, check=True,
            )
        except FileNotFoundError:
            parser.exit(1, "未找到 GitHub CLI（gh）。\n")
        except subprocess.CalledProcessError:
            parser.exit(1, f"上传 {key} 失败。修复后可重跑并覆盖已写入的 Secrets。\n")
    print(f"已为 {args.repo} 设置六项 macOS 签名与公证 Actions Secrets。")


if __name__ == "__main__":
    main()
