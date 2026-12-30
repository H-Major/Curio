"""Install only the public, disposable localhost issuer in the browser user's store."""

import base64
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

from listeners import LaunchError
from private_files import is_link

_HINT = (
    "无法配置当前用户的本机证书信任。请检查系统安全提示和用户信任库权限，"
    "或手动指定受信证书。未降低 HTTPS 校验要求。"
)


def _run(args: list[str], *, content: bytes = b"") -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            args,
            input=content,
            capture_output=True,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LaunchError(_HINT) from exc


def _checked(args: list[str]) -> bytes:
    result = _run(args)
    if result.returncode:
        raise LaunchError(_HINT)
    return result.stdout


# Only DER of a public certificate passes through stdin. No Windows-side
# temporary files, paths from WSL, elevated process or machine-wide writes.
_WINDOWS = r"""
$ErrorActionPreference = 'Stop'
$action = '{action}'
$der = [Console]::In.ReadToEnd().Trim()
$cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new(
    [Convert]::FromBase64String($der))
$store = [Security.Cryptography.X509Certificates.X509Store]::new('Root', 'CurrentUser')
try {{
    if ($action -eq 'check') {{ $store.Open('ReadOnly') }}
    else {{ $store.Open('ReadWrite') }}
    function Find-CurioCertificate {{
        foreach ($item in $store.Certificates) {{
            if ([Convert]::ToBase64String($item.RawData) -ceq $der) {{ return $item }}
        }}
    }}
    $found = Find-CurioCertificate
    if ($action -eq 'add' -and !$found) {{ $store.Add($cert) }}
    if ($action -eq 'remove' -and $found) {{ $store.Remove($found) }}
    if (Find-CurioCertificate) {{ [Console]::Write('present') }}
    else {{ [Console]::Write('absent') }}
}} finally {{ $store.Close() }}
"""


def _windows(shell: str, action: str, der: bytes) -> bool:
    result = _run(
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            _WINDOWS.format(action=action),
        ],
        content=base64.b64encode(der),
    )
    answer = result.stdout.strip()
    if result.returncode or answer not in (b"present", b"absent"):
        raise LaunchError(_HINT)
    return answer == b"present"


def _mac(action: str, folder: Path, hostname: str = "localhost") -> bool:
    security = "/usr/bin/security"
    issuer = str(folder / "issuer.pem")
    policy = ["-p", "ssl", "-s", hostname]
    if action == "remove":
        _checked([security, "remove-trusted-cert", issuer])
        return False
    if action == "add":
        keychain = (
            _checked([security, "login-keychain", "-d", "user"])
            .decode()
            .strip()
            .strip('"')
        )
        if not PurePosixPath(keychain).is_absolute():
            raise LaunchError(_HINT)
        _checked(
            [
                security,
                "add-trusted-cert",
                "-r",
                "trustRoot",
                *policy,
                "-k",
                keychain,
                issuer,
            ]
        )
    return (
        _run(
            [
                security,
                "verify-cert",
                "-L",
                *policy,
                "-c",
                str(folder / f"{hostname}.pem"),
            ]
        ).returncode
        == 0
    )


def _nss(action: str, der: bytes, hostname: str = "localhost") -> bool:
    exe = shutil.which("certutil") or shutil.which("nsscertutil")
    if not exe:
        raise LaunchError(
            "本机浏览器需要 NSS certutil。请安装 libnss3-tools（Debian/Ubuntu）"
            "或 nss-tools（Fedora），或手动配置证书。"
        )
    # Chromium 146+ still prefers the old database if it already exists.
    home = Path.home()
    folder = home / ".pki/nssdb"
    newer = home / ".local/share/pki/nssdb"
    if not folder.exists() and (newer / "cert9.db").exists():
        folder = newer
    if is_link(folder):
        raise LaunchError(_HINT)
    args = [exe, "-d", "sql:" + str(folder)]
    db = folder / "cert9.db"
    if not db.exists():
        if action != "add":
            return False
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        _checked([*args, "-N", "--empty-password"])
    nickname = f"Curio-{hostname}-" + hashlib.sha256(der).hexdigest()
    selector = ["-n", nickname]
    if (
        action == "add"
        and _run([*args, "-A", *selector, "-t", "C,,"], content=der).returncode
    ):
        raise LaunchError(_HINT)
    result = _run([*args, "-L", *selector, "-r"])
    if result.returncode:
        # A locked or unreadable store must not trigger a new issuance.
        _checked([*args, "-L"])
        return False
    if result.stdout != der:
        raise LaunchError(_HINT)
    if action == "remove":
        _checked([*args, "-D", *selector])
        return False
    return any(
        fields[0] == nickname.encode() and b"C" in fields[1].split(b",")[0]
        for line in _checked([*args, "-L"]).splitlines()
        if len(fields := line.split()) == 2
    )


def windows_shell() -> str | None:
    if sys.platform == "win32":
        from importlib import import_module

        system = Path(import_module("win32api").GetSystemDirectory())
        return str(system / "WindowsPowerShell/v1.0/powershell.exe")
    if sys.platform == "linux" and (
        os.getenv("WSL_INTEROP")
        or os.getenv("WSL_DISTRO_NAME")
        # WSL systemd units can run Windows binaries without shell variables.
        or Path("/proc/sys/fs/binfmt_misc/WSLInterop").is_file()
    ):
        system = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
        if Path(system).is_file():
            return system
        found = shutil.which("powershell.exe")
        if (
            found
            and Path(found).is_absolute()
            and found.lower().endswith(
                "/windows/system32/windowspowershell/v1.0/powershell.exe"
            )
        ):
            return found
        raise LaunchError(
            "请检查 WSL Windows 互操作及 Windows PowerShell，或手动配置证书。"
        )
    return None


def trust(action: str, folder: Path, der: bytes, hostname: str = "localhost") -> bool:
    if action not in {"check", "add", "remove"}:
        raise ValueError
    if shell := windows_shell():
        try:
            present = _windows(shell, action, der)
        except LaunchError as exc:
            # The OS may have committed the removal before its helper timed out.
            # Reopen read-only once. Never repeat a certificate store mutation.
            if action != "remove" or not isinstance(
                exc.__cause__, subprocess.TimeoutExpired
            ):
                raise
            present = _windows(shell, "check", der)
    elif sys.platform == "darwin":
        present = _mac(action, folder, hostname)
    elif sys.platform == "linux":
        present = _nss(action, der, hostname)
    else:
        raise LaunchError(_HINT)
    if action != "check" and present != (action == "add"):
        raise LaunchError(_HINT)
    return present
