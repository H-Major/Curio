"""Private launch-time HTTPS identities. No application or account keys are used."""

import hashlib
import json
import os
import re
import secrets
import shutil
import ssl
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from db import ROOT, Settings
from identity.storage import require_owned
from listeners import LaunchError, LocalTLS
from local_trust import trust
from private_files import is_link, write_private

RENEW_BEFORE = timedelta(days=30)
_MANUAL = ("CURIOTREE_TLS_CERT", "CURIOTREE_TLS_KEY", "CURIOTREE_TLS_CA")
_INVALID = "本机 HTTPS 文件不完整或权限异常。请检查个人 HTTPS 目录，或手动配置证书。"


def manual() -> bool:
    return any(name in os.environ for name in _MANUAL)


def _private(path: Path, *, directory: bool = False):
    if directory:
        if is_link(path):
            raise LaunchError(_INVALID)
        path.mkdir(mode=0o700, exist_ok=True)
    require_owned(path)
    info = path.lstat()
    if (
        (os.name != "nt" and info.st_mode & 0o077)
        or (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise LaunchError(_INVALID)


def _home() -> Path:
    base = Path.home() / ".curiotree-local"
    if not base.is_absolute() or base.resolve().is_relative_to(ROOT.parents[1]):
        raise LaunchError("请将本机用户目录放在仓库外。")
    _private(base, directory=True)
    return base


def launch_settings() -> Settings:
    settings = Settings()
    if "CURIOTREE_DATA" not in os.environ:
        if settings.upgrade_legacy or os.getenv("CURIOTREE_TUNNEL_PORT"):
            raise LaunchError(
                "升级或配置隧道时须显式指定 CURIOTREE_DATA，不能使用默认实例。"
            )
        # Only launcher entry points opt into this new account-only location.
        # Offline commands and legacy installations must keep their own defaults.
        settings.data = _home() / "instance"
        os.environ["CURIOTREE_DATA"] = str(settings.data)
    return settings


def _folder(data: Path) -> Path:
    data = data.resolve()
    base = Path.home() / ".curiotree-local/https"
    if data.is_relative_to(base.resolve()) or base.resolve().is_relative_to(data):
        raise LaunchError("本机 HTTPS 目录与实例数据目录不能相互包含。")
    return base / hashlib.sha256(os.fsencode(os.path.normcase(data))).hexdigest()


def probe_context() -> ssl.SSLContext:
    """Smoke checks never issue certificates, read server keys or change browser trust."""
    if manual():
        return ssl.create_default_context(cafile=os.getenv("CURIOTREE_TLS_CA"))
    data = Path(
        os.environ.get("CURIOTREE_DATA", Path.home() / ".curiotree-local/instance")
    )
    if not (_folder(data) / "active.json").is_file():
        return ssl.create_default_context()
    manager = ManagedHTTPS(data)
    _private(manager.state)
    _, der = manager._read(json.loads(manager.state.read_bytes())["slot"])
    return ssl.create_default_context(cadata=der)


def _write(path: Path, data: bytes):
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _issue(folder: Path, now: datetime) -> x509.Certificate:
    """One-use signing key, path length zero. Never serialize the issuer key."""
    issuer_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "CurioTree localhost " + folder.name)]
    )
    usage = x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH])
    localhost = x509.DNSName("localhost")
    shared = (
        x509.CertificateBuilder()
        .issuer_name(issuer)
        .not_valid_before(now - timedelta(minutes=10))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(usage, critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
            critical=False,
        )
    )
    ca = (
        shared.subject_name(issuer)
        .public_key(issuer_key.public_key())
        .serial_number(x509.random_serial_number())
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(issuer_key.public_key()),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .add_extension(x509.NameConstraints([localhost], None), critical=True)
        .sign(issuer_key, hashes.SHA256())
    )
    leaf = (
        shared.subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        )
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, False, False, False, False),
            critical=True,
        )
        .add_extension(x509.SubjectAlternativeName([localhost]), critical=False)
        .sign(issuer_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    _write(folder / "issuer.pem", ca.public_bytes(pem))
    _write(folder / "localhost.pem", leaf.public_bytes(pem))
    _write(
        folder / "localhost-key.pem",
        server_key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ),
    )
    return ca


class ManagedHTTPS:
    """The launcher holds the instance lock throughout issuance and renewal."""

    def __init__(self, data: Path):
        self.root = _folder(data)
        _home()
        _private(self.root.parent, directory=True)
        _private(self.root, directory=True)
        self.state = self.root / "active.json"
        self.expires = datetime.min.replace(tzinfo=UTC)
        self._replacement: ssl.SSLContext | None = None

    def attach(self, tls: LocalTLS):
        # Select a fully verified, immutable context for new handshakes.
        # Existing TLS and WSS connections keep their negotiated contexts.
        self._replacement = None

        def choose(connection, _hostname, _initial):
            if self._replacement is not None:
                connection.context = self._replacement

        tls.server.sni_callback = choose

    def renew(self):
        if self.expires - datetime.now(UTC) <= RENEW_BEFORE:
            self.load()

    def _read(self, slot: str) -> tuple[Path, bytes]:
        if not re.fullmatch(r"site-[0-9a-f]{32}:[0-9a-f]{64}", slot):
            raise LaunchError(_INVALID)
        name, digest = slot.split(":")
        folder = self.root / name
        if not folder.is_dir():
            raise LaunchError(_INVALID)
        _private(folder, directory=True)
        for file in ("issuer.pem", "localhost.pem", "localhost-key.pem"):
            _private(folder / file)
        pem = (folder / "issuer.pem").read_bytes()
        ca = x509.load_pem_x509_certificate(pem)
        if pem != ca.public_bytes(serialization.Encoding.PEM):
            raise LaunchError(_INVALID)
        der = ca.public_bytes(serialization.Encoding.DER)
        if hashlib.sha256(der).hexdigest() != digest or ca.subject != x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "CurioTree localhost " + name)]
        ):
            raise LaunchError(_INVALID)
        return folder, der

    def _retire(self, previous: str):
        folder, der = self._read(previous)
        trust("remove", folder, der)
        for name in ("localhost-key.pem", "localhost.pem", "issuer.pem"):
            (folder / name).unlink()
        folder.rmdir()

    def load(self, *, active_only: bool = False) -> LocalTLS:
        try:
            return self._load(active_only)
        except (OSError, TypeError, ValueError, KeyError) as exc:
            raise LaunchError(_INVALID) from exc

    def _load(self, active_only: bool) -> LocalTLS:
        now = datetime.now(UTC)
        previous = None
        active = None
        if self.state.exists() or is_link(self.state):
            _private(self.state)
            previous = json.loads(self.state.read_bytes())["slot"]
            folder, der = self._read(previous)
            cert = folder / "localhost.pem"
            self.expires = x509.load_pem_x509_certificate(
                cert.read_bytes()
            ).not_valid_after_utc
            if self.expires > now:
                active = LocalTLS.from_files(
                    cert, folder / "localhost-key.pem", folder / "issuer.pem"
                )
                if active_only:
                    return active
                if not trust("check", folder, der):
                    active = None
                elif self.expires - now > RENEW_BEFORE:
                    return active
        if active_only:
            raise LaunchError("当前实例的本机 HTTPS 证书尚未就绪。")
        folder = self.root / ("site-" + secrets.token_hex(16))
        folder.mkdir(mode=0o700)
        fresh = None
        try:
            ca = _issue(folder, now)
            issued = ca.public_bytes(serialization.Encoding.DER)
            slot = folder.name + ":" + hashlib.sha256(issued).hexdigest()
            self._read(slot)
            tls = LocalTLS.from_files(
                folder / "localhost.pem",
                folder / "localhost-key.pem",
                folder / "issuer.pem",
            )
            # Only trust a freshly generated issuer. Never import a CA from disk,
            # from a backup or from a manually configured certificate chain.
            fresh = issued
            trust("add", folder, issued)
            write_private(self.state, {"slot": slot})
        except (LaunchError, OSError, ValueError):
            if fresh:
                try:
                    trust("remove", folder, fresh)
                except LaunchError:
                    print(
                        "清理未启用的本机证书信任失败，请检查用户信任库。",
                        file=sys.stderr,
                    )
            shutil.rmtree(folder, ignore_errors=True)
            if active:
                print(
                    "本机 HTTPS 续签失败，暂用仍受信且有效的证书，稍后重试。",
                    file=sys.stderr,
                )
                return active
            raise
        self.expires = ca.not_valid_after_utc
        if previous:
            self._replacement = tls.server
            try:
                self._retire(previous)
            except (OSError, LaunchError):
                print(
                    "本机 HTTPS 已续签，清理上一次的证书信任失败，请检查用户信任库。",
                    file=sys.stderr,
                )
        return tls
