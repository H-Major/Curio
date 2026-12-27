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
from pydantic import ValidationError

import app_paths
from db import Settings
from identity.storage import StorageError, require_owned
from listeners import (
    DEVELOPMENT_HOST,
    LaunchError,
    LocalTLS,
    local_hostname,
    tls_prefix,
)
from local_trust import trust
from private_files import is_link, write_private

RENEW_BEFORE = timedelta(days=30)
_INVALID = "本机 HTTPS 文件不完整或权限异常。请检查个人 HTTPS 目录，或手动配置证书。"


def manual(mode: str = "production") -> bool:
    prefix = tls_prefix(mode)
    return any(prefix + name in os.environ for name in ("CERT", "KEY", "CA"))


def _private(path: Path, *, directory: bool = False):
    if directory:
        if is_link(path):
            raise LaunchError(_INVALID)
        path.mkdir(mode=0o700, exist_ok=True)
    require_owned(path)
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    if (
        (
            os.name != "nt"
            and (mode & 0o077 or (directory and mode != 0o700 and app_paths.packaged()))
        )
        or (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise LaunchError(_INVALID)


def _home() -> None:
    base = app_paths.default_data_root()
    if app_paths.packaged():
        app_paths.check_writable_path(base)
        base.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    elif not base.is_absolute() or base.resolve().is_relative_to(app_paths.app_root()):
        raise LaunchError("请将本机用户目录放在仓库外。")
    _private(base, directory=True)


def tunnel_port(settings: Settings) -> int | None:
    if not settings.https:
        return None
    raw = os.getenv("CURIO_TUNNEL_PORT")
    if not raw or raw == "off":
        return None
    if not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 65535:
        raise LaunchError("CURIO_TUNNEL_PORT 须为 1 至 65535 的端口号或 off。")
    return int(raw)


def launch_settings(mode: str = "production") -> Settings:
    overrides = {}
    if local_hostname(mode) == DEVELOPMENT_HOST:
        raw = os.getenv("CURIO_DEV_PORT", "8100")
        if not re.fullmatch(r"[0-9]{1,5}", raw) or not 1 <= int(raw) <= 65535:
            raise LaunchError("CURIO_DEV_PORT 须在 1 至 65535 范围内。")
        overrides["port"] = int(raw)
    try:
        settings = Settings(**overrides)
    except ValidationError as exc:
        if any(error["loc"] == ("https",) for error in exc.errors()):
            raise LaunchError("CURIO_HTTPS 须为 on 或 off。") from None
        raise
    if "CURIO_DATA" not in os.environ:
        if tunnel_port(settings) is not None:
            raise LaunchError(
                "配置隧道时须显式指定 CURIO_DATA，不能使用默认实例。"
            )
        # Only launcher entry points opt into this new account-only location.
        _home()
        settings.data = app_paths.default_instance_dir()
        os.environ["CURIO_DATA"] = str(settings.data)
    return settings


def https_folder(data: Path, hostname: str = "localhost") -> Path:
    base = app_paths.default_https_root()
    if app_paths.packaged():
        app_paths.check_writable_path(base)
    data = data.resolve()
    if data.is_relative_to(base.resolve()) or base.resolve().is_relative_to(data):
        raise LaunchError("本机 HTTPS 目录与实例数据目录不能相互包含。")
    # Keep existing production certificates in place. A path cannot contain NUL.
    identity = os.fsencode(os.path.normcase(data))
    if hostname != "localhost":
        identity += b"\0" + hostname.encode("ascii")
    return base / hashlib.sha256(identity).hexdigest()


def probe_context(mode: str = "production") -> ssl.SSLContext:
    """Smoke checks never issue certificates, read server keys or change browser trust."""
    if manual(mode):
        return ssl.create_default_context(cafile=os.getenv(tls_prefix(mode) + "CA"))
    data = Path(
        os.environ.get("CURIO_DATA", app_paths.default_instance_dir())
    )
    if not (https_folder(data, local_hostname(mode)) / "active.json").is_file():
        return ssl.create_default_context()
    manager = ManagedHTTPS(data, mode)
    _private(manager.state)
    _, der = manager._read(json.loads(manager.state.read_bytes())["slot"])
    return ssl.create_default_context(cadata=der)


def _write(path: Path, data: bytes):
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _issuer_name(slot: str, hostname: str) -> x509.Name:
    # Preserve production names and fit both names within the 64 character CN limit.
    tag = "dev" if hostname == DEVELOPMENT_HOST else "localhost"
    return x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, f"Curio {tag} {slot}")]
    )


def _issue(
    folder: Path, now: datetime, hostname: str = "localhost"
) -> x509.Certificate:
    """One-use signing key, path length zero. Never serialize the issuer key."""
    issuer_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    issuer = _issuer_name(folder.name, hostname)
    usage = x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH])
    dns = x509.DNSName(hostname)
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
        .add_extension(x509.NameConstraints([dns], None), critical=True)
        .sign(issuer_key, hashes.SHA256())
    )
    leaf = (
        shared.subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])
        )
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, False, False, False, False),
            critical=True,
        )
        .add_extension(x509.SubjectAlternativeName([dns]), critical=False)
        .sign(issuer_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    _write(folder / "issuer.pem", ca.public_bytes(pem))
    _write(folder / f"{hostname}.pem", leaf.public_bytes(pem))
    _write(
        folder / f"{hostname}-key.pem",
        server_key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ),
    )
    return ca


class ManagedHTTPS:
    """The launcher holds the instance lock throughout issuance and renewal."""

    def __init__(self, data: Path, mode: str = "production"):
        self.hostname = local_hostname(mode)
        self.cert = f"{self.hostname}.pem"
        self.key = f"{self.hostname}-key.pem"
        self.root = https_folder(data, self.hostname)
        _home()
        _private(self.root.parent, directory=True)
        _private(self.root, directory=True)
        self.state = self.root / "active.json"
        self.expires = datetime.min.replace(tzinfo=UTC)
        self._replacement: ssl.SSLContext | None = None

    def attach(self, tls: LocalTLS):
        # Select a fully verified, immutable context for new handshakes.
        # Existing TLS and WSS connections keep their negotiated contexts.
        if tls.hostname != self.hostname:
            raise LaunchError("本机 HTTPS 站点与证书不匹配。")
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
        for file in ("issuer.pem", self.cert, self.key):
            _private(folder / file)
        pem = (folder / "issuer.pem").read_bytes()
        ca = x509.load_pem_x509_certificate(pem)
        if pem != ca.public_bytes(serialization.Encoding.PEM):
            raise LaunchError(_INVALID)
        der = ca.public_bytes(serialization.Encoding.DER)
        if hashlib.sha256(der).hexdigest() != digest or ca.subject != _issuer_name(
            name, self.hostname
        ):
            raise LaunchError(_INVALID)
        return folder, der

    def _retire(self, slot: str):
        # Only unpublished or superseded slots reach here. Keep the issuer
        # available for exact comparison if OS trust removal cannot be verified.
        folder, der = self._read(slot)
        try:
            (folder / self.key).unlink()
        finally:
            trust("remove", folder, der, self.hostname)
        (folder / self.cert).unlink()
        (folder / "issuer.pem").unlink()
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
            cert = folder / self.cert
            self.expires = x509.load_pem_x509_certificate(
                cert.read_bytes()
            ).not_valid_after_utc
            if self.expires > now:
                active = LocalTLS.from_files(
                    cert, folder / self.key, folder / "issuer.pem", self.hostname
                )
                if active_only:
                    return active
                if not trust("check", folder, der, self.hostname):
                    active = None
                elif self.expires - now > RENEW_BEFORE:
                    return active
        if active_only:
            raise LaunchError("当前实例的本机 HTTPS 证书尚未就绪。")
        folder = self.root / ("site-" + secrets.token_hex(16))
        folder.mkdir(mode=0o700)
        fresh = None
        try:
            ca = _issue(folder, now, self.hostname)
            issued = ca.public_bytes(serialization.Encoding.DER)
            slot = folder.name + ":" + hashlib.sha256(issued).hexdigest()
            self._read(slot)
            tls = LocalTLS.from_files(
                folder / self.cert,
                folder / self.key,
                folder / "issuer.pem",
                self.hostname,
            )
            # Only trust a freshly generated issuer. Never import a CA from disk,
            # from a backup or from a manually configured certificate chain.
            fresh = slot
            trust("add", folder, issued, self.hostname)
            write_private(self.state, {"slot": slot})
        except (LaunchError, OSError, ValueError):
            if fresh is None:
                shutil.rmtree(folder, ignore_errors=True)
            else:
                try:
                    self._retire(fresh)
                except (LaunchError, OSError, StorageError, ValueError):
                    print(
                        "未能确认已清理未启用的证书。请用 issuer.pem 核对当前用户的信任库。",
                        file=sys.stderr,
                    )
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
            except (OSError, LaunchError, StorageError, ValueError):
                print(
                    "本机 HTTPS 已续签。未能确认旧证书已清理，请用 issuer.pem 核对当前用户的信任库。",
                    file=sys.stderr,
                )
        return tls
