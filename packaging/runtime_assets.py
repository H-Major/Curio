"""Pinned downloads and extraction for the native release builder."""

import hashlib
import http.client
import json
import os
import posixpath
import re
import runpy
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

MIB = 1024 * 1024
SHA256 = re.compile(r"[0-9a-f]{64}")
PY_VERSION = re.compile(r"3\.12\.[0-9]+")
PY_PLATFORMS = {
    "windows-x64": "x86_64-pc-windows-msvc",
    "windows-arm64": "aarch64-pc-windows-msvc",
    "linux-x64": "x86_64-unknown-linux-gnu",
    "linux-arm64": "aarch64-unknown-linux-gnu",
    "macos-arm64": "aarch64-apple-darwin",
}


class BuildError(Exception):
    pass


def linked(path):
    return path.is_symlink() or path.is_junction()


def regular(path):
    info = path.lstat()
    if linked(path) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise BuildError(f"需要独立的普通文件：{path}")
    return info


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def https(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise BuildError("下载来源必须为 HTTPS 且不得内嵌凭据。")
    return url


@dataclass(frozen=True)
class Download:
    filename: str
    urls: tuple[str, ...]
    checksum: str | None
    limit: int

    def verify(self, path):
        if regular(path).st_size > self.limit:
            raise BuildError(f"{self.filename} 超过下载大小上限。")
        if self.checksum is None:
            verify_microsoft(path)
        elif digest(path) != self.checksum:
            raise BuildError(f"{self.filename} 的 SHA-256 不匹配。")


def sources(row, name, *, mirror, limit, signed=False):
    checksum = row["sha256"]
    if row["filename"] != name or not (
        (isinstance(checksum, str) and SHA256.fullmatch(checksum)) or (signed and checksum is None)
    ):
        raise BuildError(f"运行时清单文件名或摘要无效：{name}")
    primary, mirrors = row["urls"], row.get("cn_urls", [])
    if not isinstance(primary, list) or not primary or not isinstance(mirrors, list):
        raise BuildError(f"运行时清单下载源无效：{name}")
    vetted = tuple(https(url) for url in primary)
    china = tuple(https(url) for url in mirrors)
    return Download(name, china + vetted if mirror else vetted, checksum, limit)


def load_manifest(path, target, mirror):
    try:
        manifest = json.loads(path.read_bytes())
        if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
            raise BuildError("未知运行时清单版本。")
        if manifest["python"].keys() != PY_PLATFORMS.keys():
            raise BuildError("运行时清单须覆盖所有目标平台。")
        runtimes = {}
        for name, platform in PY_PLATFORMS.items():
            row = manifest["python"][name]
            version, tag = row["version"], row["release_tag"]
            if not PY_VERSION.fullmatch(version) or not re.fullmatch(r"[0-9]{8}", tag):
                raise BuildError(f"Python 发行版本无效：{name}")
            if row["strip_prefix"] != "python":
                raise BuildError("Python 归档根必须为 python/。")
            filename = f"cpython-{version}+{tag}-{platform}-install_only_stripped.tar.gz"
            runtimes[name] = (version, sources(row, filename, mirror=mirror, limit=256 * MIB))
        webview = sources(manifest["webview2"], "MicrosoftEdgeWebview2Setup.exe",
                          mirror=False, limit=16 * MIB, signed=True)
        return *runtimes[target], webview
    except (KeyError, AttributeError, ValueError, TypeError) as exc:
        raise BuildError("运行时清单字段无效。") from exc


class HTTPSRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_file(url, path, limit):
    client = urllib.request.build_opener(HTTPSRedirects())
    with client.open(https(url), timeout=45) as response, path.open("wb") as stream:
        https(response.geturl())
        while chunk := response.read(MIB):
            if stream.tell() + len(chunk) > limit:
                raise BuildError("响应超过下载大小上限。")
            stream.write(chunk)


def cached_download(source, cache):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / source.filename
    try:
        source.verify(path)
        return path
    except (OSError, BuildError):
        pass
    failures = []
    # Failed downloads never replace a previously verified artifact.
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        staged = Path(tmp) / source.filename
        for url in source.urls:
            try:
                download_file(url, staged, source.limit)
                source.verify(staged)
                staged.replace(path)
                return path
            except (OSError, http.client.HTTPException, BuildError) as exc:
                host = urllib.parse.urlsplit(url).hostname
                failures.append(f"{host}: {exc}")
    raise BuildError(f"无法取得已验证的 {source.filename}：" + "；".join(failures))


def build_environment():
    allowed = {
        "PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT",
        "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMDATA", "TMP", "TEMP", "TMPDIR",
        "LANG", "LC_ALL", "XDG_CACHE_HOME", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
        "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "CI", "GITHUB_ACTIONS", "APPIMAGETOOL_RUNTIME_FILE",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def verify_microsoft(path):
    powershell = shutil.which("powershell.exe")
    if os.name != "nt" or powershell is None:
        raise BuildError("需要 Windows PowerShell 校验 WebView2 Authenticode 签名。")
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command",
         ("$s = Get-AuthenticodeSignature -LiteralPath $env:CURIO_SIGNATURE_FILE; "
          "if ($s.Status -ne 'Valid' -or "
          "$s.SignerCertificate.Subject -notmatch '(^|,\\s*)O=Microsoft Corporation(,|$)') {exit 1}")],
        env=build_environment() | {"CURIO_SIGNATURE_FILE": str(path)}, timeout=90, check=False,
    )
    if result.returncode:
        raise BuildError("WebView2 安装引导程序的 Microsoft Authenticode 签名无效。")


def archive_path(name):
    path = PurePosixPath(name)
    if (
        not path.parts or path.is_absolute() or PureWindowsPath(name).drive
        or "\\" in name or ".." in path.parts or ":" in name
    ):
        raise BuildError(f"归档路径无效：{name}")
    return path


def extract_python(archive, destination):
    def python_filter(member, directory):
        if archive_path(member.name).parts[0] != "python":
            raise BuildError("Python 归档含预期目录以外的内容。")
        if member.issym():
            raw = PurePosixPath(member.linkname)
            if raw.is_absolute() or "\\" in member.linkname or ":" in member.linkname:
                raise BuildError("Python 归档含绝对链接。")
            target = posixpath.normpath(posixpath.join(posixpath.dirname(member.name), member.linkname))
            if archive_path(target).parts[0] != "python":
                raise BuildError("Python 归档链接离开运行时目录。")
        elif member.islnk() and archive_path(member.linkname).parts[0] != "python":
            raise BuildError("Python 归档硬链接离开运行时目录。")
        return tarfile.data_filter(member, directory)

    with tarfile.open(archive, "r:gz") as file:
        members = []
        size = 0
        for member in file:
            size += member.size
            if size > 1024 * MIB or len(members) >= 100_000:
                raise BuildError("Python 归档解包超限。")
            members.append(member)
        file.extractall(destination, members=members, filter=python_filter)


def node_download(backend, target, mirror):
    # Reuse the bootstrap constants, and compare against the managed runtime identity.
    import node_runtime

    name = target.replace("windows-", "win-").replace("macos-", "darwin-")
    catalog = runpy.run_path(str(backend / "isolation/platforms/catalog.py"))["NODE"]
    reviewed = catalog[target if target != "macos-arm64" else name]
    binary = "node.exe" if target.startswith("windows-") else "node"
    expected = node_runtime.EXECUTABLES[name]
    archive_hash = node_runtime.ARCHIVES[name]
    if (reviewed.version, reviewed.digest, reviewed.filename) != (node_runtime.VERSION, expected, binary) or not (
        SHA256.fullmatch(expected) and SHA256.fullmatch(archive_hash)
    ):
        raise BuildError("Node 引导清单与受审运行时不一致。")
    basename = f"node-v{node_runtime.VERSION}-{name}"
    filename = basename + (".zip" if binary == "node.exe" else ".tar.gz")
    suffix = f"/v{node_runtime.VERSION}/{filename}"
    urls = ("https://nodejs.org/dist" + suffix,)
    if mirror:
        urls = ("https://registry.npmmirror.com/-/binary/node" + suffix, *urls)
    binary_path = binary if binary == "node.exe" else "bin/node"
    return Download(filename, urls, archive_hash, 128 * MIB), f"{basename}/{binary_path}", expected


def install_node(archive, member, expected, binary):
    binary.parent.mkdir(parents=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as file:
            info = file.getinfo(member)
            if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16) or info.file_size > 128 * MIB:
                raise BuildError("Node 归档入口不是普通可执行文件。")
            with file.open(info) as source, binary.open("xb") as output:
                shutil.copyfileobj(source, output)
    else:
        with tarfile.open(archive, "r:gz") as file:
            info = file.getmember(member)
            if not info.isfile() or info.size > 128 * MIB:
                raise BuildError("Node 归档入口不是普通可执行文件。")
            with file.extractfile(info) as source, binary.open("xb") as output:
                shutil.copyfileobj(source, output)
    if digest(binary) != expected:
        raise BuildError("最终 Node 可执行程序未通过审定摘要校验。")
    binary.chmod(0o755)
