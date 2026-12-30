"""Optional Windows Authenticode and macOS Developer ID signing."""

import base64
import binascii
import contextlib
import json
import os
import secrets
import shlex
import shutil
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

from runtime_assets import BuildError

WINDOWS_KEYS = ("WINDOWS_SIGN_CERT_BASE64", "WINDOWS_SIGN_CERT_PASSWORD")
APPLE_KEYS = (
    "APPLE_CERT_BASE64", "APPLE_CERT_PASSWORD", "APPLE_SIGN_IDENTITY",
    "APPLE_NOTARY_KEY_BASE64", "APPLE_NOTARY_KEY_ID", "APPLE_NOTARY_ISSUER_ID",
)
SIGNING_DIAGNOSTICS = (
    "unable to build chain to self-signed root",
    "errSecInternalComponent",
    "errSecAuthFailed",
    "User interaction is not allowed",
    "no identity found",
    "The timestamp service is not available",
    "Permission denied",
    "Operation not permitted",
    "resource fork, Finder information, or similar detritus not allowed",
    "main executable failed strict validation",
    "code object is not signed at all",
)
ENTITLEMENTS = Path(__file__).resolve().parent / "macos/entitlements.plist"
MACHO = {
    bytes.fromhex(magic) for magic in (
        "feedface", "cefaedfe", "feedfacf", "cffaedfe", "cafebabe", "bebafeca", "cafebabf", "bfbafeca",
    )
}


def configuration(environ, keys):
    values = {key: environ.get(key, "") for key in keys}
    if not any(values.values()):
        return None
    missing = [key for key, value in values.items() if not value]
    if missing:
        raise BuildError("签名配置缺少：" + "、".join(missing))
    return values


def decode(path, value):
    try:
        data = base64.b64decode("".join(value.split()), validate=True)
    except (ValueError, binascii.Error):
        raise BuildError("签名材料的 Base64 无效。") from None
    if not data:
        raise BuildError("签名材料为空。")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode=0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def run_signing(label, command, env, *, timeout=180, check=True):
    # Report only fixed diagnostic strings. Commands and raw output can contain credentials.
    try:
        result = subprocess.run(command, env=env, capture_output=True, timeout=timeout, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise BuildError(f"{label}无法完成。") from None
    if check and result.returncode:
        stderr = (result.stderr or b"").lower()
        details = "、".join(message for message in SIGNING_DIAGNOSTICS if message.lower().encode() in stderr)
        suffix = f" {details}" if details else ""
        raise BuildError(f"{label}失败（退出码 {result.returncode}）。{suffix}")
    return result


class WindowsSigning:
    def __init__(self, values, environ, env):
        self.values = values
        self.env = env
        self.timestamp = environ.get("WINDOWS_SIGN_TIMESTAMP_URL") or "https://timestamp.digicert.com"
        try:
            url = urllib.parse.urlsplit(self.timestamp)
            valid = (url.scheme in ("https", "http") and url.hostname and url.username is None
                     and url.fragment == "" and not any(char.isspace() for char in self.timestamp))
        except ValueError:
            valid = False
        if not valid:
            raise BuildError("Windows 时间戳服务需要不含凭据的 HTTP(S) 地址。")
        self.tool = shutil.which("signtool.exe", path=env.get("PATH"))
        if not self.tool:
            sdk = Path(environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Windows Kits/10/bin"
            candidates = [path for path in sdk.glob("*/x64/signtool.exe")
                          if all(part.isdecimal() for part in path.parent.parent.name.split("."))]
            if candidates:
                self.tool = max(candidates, key=lambda path: tuple(map(int, path.parent.parent.name.split("."))))
        if not self.tool:
            raise BuildError("找不到 Windows SDK 的 signtool.exe。")

    def sign(self, product):
        with tempfile.TemporaryDirectory(prefix="curio-sign-") as tmp:
            certificate = Path(tmp) / "curio.pfx"
            decode(certificate, self.values["WINDOWS_SIGN_CERT_BASE64"])
            run_signing("Windows Authenticode 签名", [
                self.tool, "sign", "/f", certificate, "/p", self.values["WINDOWS_SIGN_CERT_PASSWORD"],
                "/fd", "sha256", "/tr", self.timestamp, "/td", "sha256", product,
            ], self.env)
        run_signing("Windows Authenticode 复验",
                    [self.tool, "verify", "/pa", product], self.env)


class AppleSigning:
    def __init__(self, values, env):
        self.values = values
        self.env = env

    @contextlib.contextmanager
    def session(self, codesign):
        with tempfile.TemporaryDirectory(prefix="curio-sign-") as tmp:
            directory = Path(tmp)
            certificate, key = directory / "curio.p12", directory / "notary.p8"
            decode(certificate, self.values["APPLE_CERT_BASE64"])
            decode(key, self.values["APPLE_NOTARY_KEY_BASE64"])
            keychain = directory / "curio.keychain-db"
            password = secrets.token_urlsafe()
            original_keychains = None
            try:
                run_signing("创建 Apple 签名钥匙串",
                            ["security", "create-keychain", "-p", password, keychain], self.env)
                run_signing("解锁 Apple 签名钥匙串",
                            ["security", "unlock-keychain", "-p", password, keychain], self.env)
                run_signing("导入 Apple 签名证书", [
                    "security", "import", certificate, "-k", keychain,
                    "-P", self.values["APPLE_CERT_PASSWORD"], "-T", "/usr/bin/codesign",
                ], self.env)
                run_signing("配置 Apple 签名证书权限", [
                    "security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:",
                    "-s", "-k", password, keychain,
                ], self.env)
                if self.env.get("GITHUB_ACTIONS") == "true":
                    search = ["security", "list-keychains", "-d", "user"]
                    current = run_signing("读取 Apple 钥匙串搜索列表", search, self.env)
                    original_keychains = shlex.split(os.fsdecode(current.stdout))
                    run_signing("注册 CI 签名钥匙串",
                                [*search, "-s", keychain, *original_keychains], self.env)
                yield AppleSession(codesign, keychain, key, self.values, self.env)
            finally:
                if original_keychains is not None:
                    run_signing("恢复 Apple 钥匙串搜索列表",
                                [*search, "-s", *original_keychains], self.env, check=False)
                if keychain.exists():
                    run_signing("清理 Apple 签名钥匙串",
                                ["security", "delete-keychain", keychain], self.env, check=False)


class AppleSession:
    def __init__(self, codesign, keychain, key, values, env):
        self.command = [codesign, "--force", "--timestamp", "--keychain", keychain,
                        "--sign", values["APPLE_SIGN_IDENTITY"]]
        self.key = key
        self.values = values
        self.env = env

    def sign_app(self, app):
        codesign = self.command[0]
        cmd = [*self.command, "--options", "runtime"]
        entitlements = ["--entitlements", ENTITLEMENTS]
        contents = app / "Contents"
        for path in sorted((contents / "Resources").rglob("*")):
            # Re-signing the upstream Developer ID executable would invalidate
            # the reviewed Node digest used by the offline launcher.
            if path == contents / "Resources/runtime/node/node":
                run_signing("复验 Node 原厂签名", [codesign, "--verify", "--strict", path], self.env)
                continue
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as stream:
                is_macho = stream.read(4) in MACHO
            if is_macho:
                # Shared libraries inherit the host executable's entitlements.
                options = [] if path.suffix in (".dylib", ".so") else entitlements
                run_signing(f"签名内置 Mach-O {path.name}", [*cmd, *options, path], self.env)
        run_signing("签名 Curio 启动程序",
                    [*cmd, *entitlements, contents / "MacOS/Curio"], self.env)
        run_signing("签名 Curio 窗口解释器",
                    [*cmd, *entitlements, contents / "Helpers/Curio.app/Contents/MacOS/CurioWindow"], self.env)
        run_signing("签名 Curio 桌面窗口",
                    [*cmd, *entitlements, contents / "Helpers/Curio.app"], self.env)
        run_signing("签名 Curio.app", [*cmd, *entitlements, app], self.env)
        run_signing("复验 Curio.app 签名",
                    [codesign, "--verify", "--deep", "--strict", app], self.env)

    def notarize(self, dmg):
        run_signing("签名 DMG", [*self.command, dmg], self.env)
        run_signing("复验 DMG 签名", [self.command[0], "--verify", "--strict", dmg], self.env)
        result = run_signing("Apple 公证", [
            "xcrun", "notarytool", "submit", dmg, "--key", self.key,
            "--key-id", self.values["APPLE_NOTARY_KEY_ID"],
            "--issuer", self.values["APPLE_NOTARY_ISSUER_ID"], "--wait", "--output-format", "json",
        ], self.env, timeout=1200)
        try:
            accepted = json.loads(result.stdout).get("status") == "Accepted"
        except (ValueError, AttributeError):
            accepted = False
        if not accepted:
            raise BuildError("Apple 未接受 DMG 公证申请。")
        run_signing("装订 Apple 公证票据", ["xcrun", "stapler", "staple", dmg], self.env)
        run_signing("复验 Apple 公证票据", ["xcrun", "stapler", "validate", dmg], self.env)
