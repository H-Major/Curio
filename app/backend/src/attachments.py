"""Local immutable attachment blob storage, streaming validation, leases, and GC."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import os
import re
import shutil
import stat
import struct
import weakref
import zipfile
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app_paths import app_root, packaged
from db import Fault, canonical_id, current_principal, file_io, require, uid
from identity.storage import StorageError
from private_files import is_link
from workspaces import paths
from workspaces.capacity import current_upload

MAX_NEW_FILES = 10
MAX_FILE_BYTES = 104_857_600  # 100 MiB
STREAM_CHUNK_BYTES = 65_536
MAX_ZIP_UNCOMPRESSED = 512 * 1024 * 1024
MAX_ZIP_RATIO = 120
MAX_IMAGE_PIXELS = 40_000_000
MAX_GIF_PREVIEW_BYTES = 20 * 1024**2
MAX_GIF_FRAMES = 500
MAX_GIF_TOTAL_PIXELS = 1_000_000_000

TEXT_EXTENSIONS: tuple[str, ...] = (
    "txt",
    "md",
    "json",
    "xml",
    "yaml",
    "yml",
    "csv",
    "tsv",
)
SOURCE_EXTENSIONS: tuple[str, ...] = ("py", "ts")
IMAGE_EXTENSIONS: tuple[str, ...] = ("png", "jpg", "jpeg", "webp")
VIDEO_EXTENSIONS: tuple[str, ...] = ("mp4", "mov")
OOXML_EXTENSIONS: tuple[str, ...] = ("docx", "xlsx", "pptx")
LEGACY_OFFICE_EXTENSIONS: tuple[str, ...] = ("doc", "xls", "ppt")
PDF_EXTENSIONS: tuple[str, ...] = ("pdf",)

READER_EXTENSIONS: tuple[str, ...] = (
    *TEXT_EXTENSIONS,
    *OOXML_EXTENSIONS,
    *LEGACY_OFFICE_EXTENSIONS,
    *PDF_EXTENSIONS,
    *IMAGE_EXTENSIONS,
    *SOURCE_EXTENSIONS,
)

MIME_BY_EXT: dict[str, str] = {
    "zip": "application/zip",
    "txt": "text/plain",
    "md": "text/markdown",
    "json": "application/json",
    "xml": "application/xml",
    "yaml": "application/yaml",
    "yml": "application/yaml",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "py": "text/x-python",
    "ts": "text/typescript",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "doc": "application/msword",
    "xls": "application/vnd.ms-excel",
    "ppt": "application/vnd.ms-powerpoint",
}
KNOWN_EXTENSIONS = tuple(MIME_BY_EXT)

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"


def _has_python_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


@dataclass(frozen=True)
class ToolEnv:
    tools_dir: Path | None
    tessdata_dir: Path | None
    pdftotext: str | None
    pdftoppm: str | None
    pdfinfo: str | None
    tesseract: str | None
    catdoc: str | None
    xls2csv: str | None
    catppt: str | None
    reader_launcher: str | None
    has_docx: bool
    has_openpyxl: bool
    has_pptx: bool
    has_pillow: bool

    @classmethod
    def detect(cls, cfg: Any) -> ToolEnv:
        from isolation import platforms

        platform = platforms.current()
        dev_tools = None if packaged() else app_root() / ".local/attachment-verify"
        candidate_dirs: list[Path] = []
        if getattr(cfg, "tools_dir", None):
            candidate_dirs.append(Path(cfg.tools_dir))
        candidate_dirs.append(Path(cfg.data) / "tools")
        if dev_tools is not None:
            candidate_dirs.append(dev_tools / "tools")

        def find_bin(name: str) -> str | None:
            if platform and not getattr(platform.reader, "external_tools", True):
                return None
            for d in candidate_dirs:
                p = d / name
                if p.is_file() and os.access(p, os.X_OK):
                    return str(p)
                # The bundled Poppler directory may only link the two renderers
                # into tools/. The broker mounts this adjacent office tree too.
                if name == "pdfinfo":
                    info = d.parent / "office" / "usr" / "bin" / "pdfinfo"
                    if (
                        (d / "pdftotext").is_file()
                        and info.is_file()
                        and os.access(info, os.X_OK)
                    ):
                        return str(info)
            return shutil.which(name)

        tessdata: Path | None = None
        tess_candidates: list[Path] = []
        if getattr(cfg, "tessdata_dir", None):
            tess_candidates.append(Path(cfg.tessdata_dir))
        if env_td := os.environ.get("TESSDATA_PREFIX"):
            tess_candidates.append(Path(env_td))
        tess_candidates.append(Path(cfg.data) / "tessdata")
        if dev_tools is not None:
            tess_candidates.append(dev_tools / "tessdata")
        if os.name == "posix":
            tess_candidates.extend(
                [
                    Path("/usr/share/tesseract-ocr/4.00/tessdata"),
                    Path("/usr/share/tesseract-ocr/5/tessdata"),
                    Path("/usr/share/tessdata"),
                ]
            )
        for td in tess_candidates:
            if (td / "eng.traineddata").is_file():
                tessdata = td
                break

        found_tools_dir: Path | None = None
        for d in candidate_dirs:
            if d.is_dir():
                found_tools_dir = d
                break

        return cls(
            tools_dir=found_tools_dir,
            tessdata_dir=tessdata,
            pdftotext=find_bin("pdftotext"),
            pdftoppm=find_bin("pdftoppm"),
            pdfinfo=find_bin("pdfinfo"),
            tesseract=find_bin("tesseract"),
            catdoc=find_bin("catdoc"),
            xls2csv=find_bin("xls2csv"),
            catppt=find_bin("catppt"),
            reader_launcher=platform.reader.launcher() if platform else None,
            has_docx=_has_python_module("docx"),
            has_openpyxl=_has_python_module("openpyxl"),
            has_pptx=_has_python_module("pptx"),
            has_pillow=_has_python_module("PIL"),
        )

    @property
    def ocr_ready(self) -> bool:
        return bool(self.tesseract and self.tessdata_dir)

    @property
    def pdf_ready(self) -> bool:
        return bool(self.pdftotext)

    def reader_extensions(self, *, fake: bool = False) -> list[str]:
        if fake:
            return list(READER_EXTENSIONS)
        exts: list[str] = [*TEXT_EXTENSIONS, *SOURCE_EXTENSIONS, *IMAGE_EXTENSIONS]
        if self.has_docx:
            exts.append("docx")
        if self.has_openpyxl:
            exts.append("xlsx")
        if self.has_pptx:
            exts.append("pptx")
        if self.catdoc:
            exts.append("doc")
        if self.xls2csv:
            exts.append("xls")
        if self.catppt:
            exts.append("ppt")
        if self.pdf_ready:
            exts.append("pdf")
        return [e for e in READER_EXTENSIONS if e in set(exts)]

    def files_capability(self, *, fake: bool = False) -> dict[str, Any]:
        exts = self.reader_extensions(fake=fake)
        return {
            "enabled": True,
            "max_new_files": MAX_NEW_FILES,
            "max_file_bytes": MAX_FILE_BYTES,
            "reader_ready": True if fake else bool(exts),
            "ocr_ready": True if fake else self.ocr_ready,
            "read_events": False,
            # Format hints for clients, independent of upload admission.
            "extensions": list(KNOWN_EXTENSIONS),
            "source_extensions": [e for e in SOURCE_EXTENSIONS if e in exts],
        }

    def model_files_capability(
        self,
        *,
        vision: bool,
        fake: bool = False,
    ) -> dict[str, Any]:
        exts = self.reader_extensions(fake=fake)
        native_images = list(IMAGE_EXTENSIONS) if vision else []
        if vision or fake or (self.ocr_ready and self.has_pillow):
            readable = list(exts)
        else:
            readable = [e for e in exts if e not in IMAGE_EXTENSIONS]
        return {
            "vision": vision,
            "native_image_extensions": native_images,
            "readable_extensions": readable,
        }


def validate_filename(name: str) -> tuple[str, str]:
    if not isinstance(name, str):
        raise Fault("INVALID_FILE", 422)
    clean = name.strip()
    if (
        not clean
        or clean.endswith(".")
        or len(clean.encode("utf-8")) > 255
        or "/" in clean
        or "\\" in clean
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in clean)
    ):
        raise Fault("INVALID_FILE", 422)
    if os.name == "nt":
        from windows_files import component

        require(component(clean), "INVALID_FILE", 422)
    return clean, Path(clean).suffix[1:].lower()


def _is_symlink_anywhere(path: Path, stop_at: Path) -> bool:
    cur = path
    stop_resolved = stop_at.resolve()
    while True:
        if is_link(cur):
            return True
        if cur == stop_resolved or cur == cur.parent:
            break
        cur = cur.parent
    return False


def _validate_ole2_encryption(data: bytes, ext: str) -> None:
    # Check standard OLE2 Office encryption markers in directory entries / stream headers.
    if b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e" in data:
        raise Fault("ENCRYPTED_FILE", 422)
    if b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00i\x00o\x00n\x00I\x00n\x00f\x00o" in data:
        raise Fault("ENCRYPTED_FILE", 422)
    if ext == "doc" and len(data) >= 524:
        # Word FIB flag at offset 0x200 + 11 (bit 0x01 = fEncrypted) in typical 512-byte sector 0
        for pos in (0x20B, 0x40B):
            if pos < len(data) and data[pos - 11 : pos - 9] == b"\xec\xa5":
                flags = struct.unpack_from("<H", data, pos - 1)[0]
                if flags & 0x0100:
                    raise Fault("ENCRYPTED_FILE", 422)
    if ext == "xls" and b"\x2f\x00" in data[:8192]:
        # BIFF FILEPASS record (0x002F) immediately after BOF indicates encryption
        idx = data.find(b"\x09\x08")
        if 0 <= idx < 4096 and b"\x2f\x00" in data[idx : idx + 64]:
            raise Fault("ENCRYPTED_FILE", 422)


def _has_video_header(head: bytes, size: int, ext: str) -> bool:
    """Recognize MP4 and QuickTime atom headers without decoding the media."""
    offset = 0
    while offset + 8 <= len(head):
        length, kind = struct.unpack_from(">I4s", head, offset)
        header_size = 8
        if length == 1:
            if offset + 16 > len(head):
                return False
            length = struct.unpack_from(">Q", head, offset + 8)[0]
            header_size = 16
        elif length == 0:
            length = size - offset
        if not header_size <= length <= size - offset:
            return False
        if kind == b"ftyp":
            payload_size = length - header_size
            return payload_size >= 8 and payload_size % 4 == 0
        if ext == "mov" and kind in (b"moov", b"mdat"):
            # Older QuickTime files can omit the file type atom.
            return length > header_size
        if kind not in (b"free", b"skip", b"wide"):
            return False
        offset += length
    return False


def gif_preview_allowed(image) -> bool:
    """Bound decoding work without scanning all frames up front or flattening the GIF."""
    from PIL import ImageSequence

    pixels = 0
    for index, frame in enumerate(ImageSequence.Iterator(image)):
        area = frame.width * frame.height
        pixels += area
        if (
            index >= MAX_GIF_FRAMES
            or not 0 < area <= MAX_IMAGE_PIXELS
            or pixels > MAX_GIF_TOTAL_PIXELS
        ):
            return False
        frame.load()
    return True


def sniff_and_validate(path: Path, ext: str) -> tuple[str, str]:
    """Validate file header/container and encryption flags without extracting learning text.

    Returns (media_type, preview_kind).
    """
    try:
        st = path.stat()
    except OSError:
        raise Fault("INVALID_FILE", 422) from None
    if st.st_size <= 0:
        raise Fault("EMPTY_FILE", 422)
    if st.st_size > MAX_FILE_BYTES:
        raise Fault("FILE_TOO_LARGE", 413)

    media_type = MIME_BY_EXT.get(ext)
    if media_type is None:
        return "application/octet-stream", "none"
    if ext == "zip":
        require(zipfile.is_zipfile(path), "INVALID_FILE", 422)
        return media_type, "none"

    with path.open("rb") as fh:
        head = fh.read(min(st.st_size, 65_536))

    if ext in TEXT_EXTENSIONS or ext in SOURCE_EXTENSIONS:
        if b"\x00" in head:
            raise Fault("INVALID_FILE", 422)
        # Validate UTF-8 across the whole file for <= 4 MiB, or head + tail for larger files
        try:
            if st.st_size <= 4 * 1024 * 1024:
                path.read_bytes().decode("utf-8")
            else:
                head.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            # Handle multi-byte char split at 64 KiB boundary for large files
            try:
                head[:-4].decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                raise Fault("INVALID_FILE", 422) from None
        return media_type, "text"

    # GIF preview is independent of native model input and reader support.
    if ext == "gif":
        from PIL import Image

        require(head.startswith((b"GIF87a", b"GIF89a")), "INVALID_FILE", 422)
        if st.st_size > MAX_GIF_PREVIEW_BYTES:
            return media_type, "none"
        try:
            with Image.open(path, formats=["GIF"]) as image:
                return media_type, "image" if gif_preview_allowed(image) else "none"
        except Image.DecompressionBombError:
            return media_type, "none"
        except (OSError, ValueError, SyntaxError, IndexError, EOFError, struct.error):
            raise Fault("INVALID_FILE", 422) from None

    if ext in IMAGE_EXTENSIONS:
        if ext == "png" and not head.startswith(PNG_MAGIC):
            raise Fault("INVALID_FILE", 422)
        if ext in ("jpg", "jpeg") and not head.startswith(JPEG_MAGIC):
            raise Fault("INVALID_FILE", 422)
        if ext == "webp" and not (
            len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
        ):
            raise Fault("INVALID_FILE", 422)
        if _has_python_module("PIL"):
            from PIL import Image

            Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
            try:
                with Image.open(path) as img:
                    img.verify()
                    fmt = (img.format or "").upper()
                    expected = {
                        "png": {"PNG"},
                        "jpg": {"JPEG"},
                        "jpeg": {"JPEG"},
                        "webp": {"WEBP"},
                    }[ext]
                    if fmt not in expected:
                        raise Fault("INVALID_FILE", 422)
            except Fault:
                raise
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                raise Fault("INVALID_FILE", 422) from None
        return media_type, "image"

    if ext in VIDEO_EXTENSIONS:
        if not _has_video_header(head, st.st_size, ext):
            raise Fault("INVALID_FILE", 422)
        return media_type, "none"

    if ext == "pdf":
        if b"%PDF-" not in head[:1024]:
            raise Fault("INVALID_FILE", 422)
        # Check tail & head for /Encrypt dictionary
        tail = head
        if st.st_size > 65_536:
            with path.open("rb") as fh:
                fh.seek(max(0, st.st_size - 65_536))
                tail = fh.read(65_536)
        combined = head + b"\n" + tail
        if re.search(rb"/Encrypt\b", combined):
            raise Fault("ENCRYPTED_FILE", 422)
        return "application/pdf", "pdf"

    if ext in OOXML_EXTENSIONS:
        if head.startswith(OLE2_MAGIC):
            _validate_ole2_encryption(head, ext)
            raise Fault("INVALID_FILE", 422)
        if not zipfile.is_zipfile(path):
            raise Fault("INVALID_FILE", 422)
        required_entry = {
            "docx": "word/document.xml",
            "xlsx": "xl/workbook.xml",
            "pptx": "ppt/presentation.xml",
        }[ext]
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = set(zf.namelist())
                total_uncompressed = 0
                for info in zf.infolist():
                    if info.flag_bits & 0x1:
                        raise Fault("ENCRYPTED_FILE", 422)
                    total_uncompressed += info.file_size
                    if total_uncompressed > MAX_ZIP_UNCOMPRESSED:
                        raise Fault("INVALID_FILE", 422)
                if (
                    total_uncompressed > 50 * 1024 * 1024
                    and st.st_size > 0
                    and (total_uncompressed / st.st_size) > MAX_ZIP_RATIO
                ):
                    raise Fault("INVALID_FILE", 422)
                if required_entry not in names:
                    raise Fault("INVALID_FILE", 422)
        except Fault:
            raise
        except (zipfile.BadZipFile, OSError):
            raise Fault("INVALID_FILE", 422) from None
        return media_type, "none"

    if ext in LEGACY_OFFICE_EXTENSIONS:
        if not head.startswith(OLE2_MAGIC):
            raise Fault("INVALID_FILE", 422)
        _validate_ole2_encryption(head, ext)
        return media_type, "none"

    raise Fault("INVALID_FILE", 422)


class ReadLeaseManager:
    """Tracks in-flight read leases (preview, reader tools, backups) to protect physical GC."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._gc_paused = 0

    def active_total(self) -> int:
        return sum(self._counts.values())

    def has_lease(self, blob_id: str) -> bool:
        return self._counts.get(blob_id, 0) > 0

    def gc_is_paused(self) -> bool:
        return self._gc_paused > 0

    def acquire(self, blob_id: str) -> None:
        self._counts[blob_id] = self._counts.get(blob_id, 0) + 1

    def release(self, blob_id: str) -> None:
        cur = self._counts.get(blob_id, 0)
        if cur <= 1:
            self._counts.pop(blob_id, None)
        else:
            self._counts[blob_id] = cur - 1

    @asynccontextmanager
    async def lease(self, blob_id: str):
        self.acquire(blob_id)
        try:
            yield
        finally:
            self.release(blob_id)

    def pause_gc(self) -> None:
        self._gc_paused += 1

    def resume_gc(self) -> None:
        self._gc_paused = max(0, self._gc_paused - 1)


@contextmanager
def _replaceable(path: Path):
    """Allow one unlink or atomic replacement of a private, immutable file."""
    if os.name != "nt":
        yield
        return
    from windows_files import pinned

    # Windows requires the read-only attribute cleared even for os.replace.
    # Keep ancestors fixed. Only change attributes while holding the leaf too.
    with pinned(path.parent, directory=True):
        original = None
        try:
            with pinned(path):
                info = paths.file(path)
                if info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                    path.chmod(0o600)
                    original = info
        except FileNotFoundError:
            pass
        try:
            yield
        except BaseException:
            if original is not None:
                with suppress(FileNotFoundError), pinned(path):
                    if os.path.samestat(original, paths.file(path)):
                        path.chmod(0o400)
            raise


def unlink_private(path: Path):
    with suppress(FileNotFoundError), _replaceable(path):
        path.unlink()


def discard_file(path: Path) -> bool:
    """Best-effort cleanup. A locked object remains eligible for a later sweep."""
    try:
        unlink_private(path)
    except (OSError, ValueError, Fault, StorageError):
        return False
    return True


class BlobStore:
    """Manages immutable content blobs under CURIO_DATA/attachments/."""

    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        self.owner_id = getattr(cfg, "owner_id", None)
        self.root: Path = Path(cfg.attachments_dir).absolute()
        if self.owner_id is not None:
            require(
                canonical_id(self.owner_id)
                and self.root.parent.name == self.owner_id
                and self.root == cfg.data.absolute() / "attachments",
                "WORKSPACE_UNAVAILABLE",
                503,
            )
        self.tmp_dir = self.root / ".tmp"
        self.objects_dir = self.root / "objects"
        self.quarantine_dir = self.root / "quarantine"
        self.leases = ReadLeaseManager()
        self._sha_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        self._active_uploads: dict[str, asyncio.Event] = {}
        self._active_tmp_files: set[Path] = set()
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        for d in (self.root, self.tmp_dir, self.objects_dir, self.quarantine_dir):
            if self.owner_id is None:
                d.mkdir(parents=True, exist_ok=True, mode=0o700)
            else:
                paths.directory(d, create=True, private=False)

    def object_path(self, blob_id: str) -> Path:
        if self.owner_id is not None:
            require(canonical_id(blob_id), "NOT_FOUND", 404)
            paths.directory(self.objects_dir, private=False)
            candidate = self.objects_dir / blob_id
            if os.path.lexists(candidate):
                paths.file(candidate)
            return candidate
        if "/" in blob_id or "\\" in blob_id or ".." in blob_id or not blob_id:
            raise Fault("PERMISSION_DENIED", 403)
        return self.objects_dir / blob_id

    def active_upload_count(self) -> int:
        return len(self._active_uploads)

    def active_temporaries(self) -> frozenset[Path]:
        return frozenset(self._active_tmp_files)

    def register_upload_cancel(self, upload_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._active_uploads[upload_id] = ev
        return ev

    def cancel_upload(self, upload_id: str) -> None:
        ev = self._active_uploads.get(upload_id)
        if ev:
            ev.set()

    def unregister_upload(self, upload_id: str) -> None:
        self._active_uploads.pop(upload_id, None)

    def cancel_all_uploads(self) -> None:
        for ev in self._active_uploads.values():
            ev.set()

    def _sha_lock(self, sha256_hex: str) -> asyncio.Lock:
        lock = self._sha_locks.get(sha256_hex)
        if lock is None:
            lock = asyncio.Lock()
            self._sha_locks[sha256_hex] = lock
        return lock

    async def stream_to_temp(
        self,
        chunks: AsyncIterator[bytes],
        declared_size: int,
        cancel_event: asyncio.Event,
    ) -> tuple[Path, str, int]:
        if self.owner_id is not None:
            transfer = current_upload.get()
            require(
                transfer and transfer.owner == self.owner_id and declared_size == transfer.size,
                "UPLOAD_CONFLICT",
            )
            try:
                actor = current_principal.get()
                if actor and actor.site.entry == "remote":
                    # Transfer.io enforces inactivity on reads, including relay flow control.
                    return await self._write_temp(
                        chunks, declared_size, cancel_event, remote=True
                    )
                async with asyncio.timeout(self.cfg.upload_timeout):
                    return await self._write_temp(chunks, declared_size, cancel_event)
            except TimeoutError:
                raise Fault("UPLOAD_INTERRUPTED", 409) from None
        return await self._write_temp(chunks, declared_size, cancel_event)

    async def _write_temp(
        self,
        chunks: AsyncIterator[bytes],
        declared_size: int,
        cancel_event: asyncio.Event,
        *,
        remote: bool = False,
    ) -> tuple[Path, str, int]:
        self.ensure_dirs()
        tmp_path = self.tmp_dir / f"{uid()}.part"
        self._active_tmp_files.add(tmp_path)
        hasher = hashlib.sha256()
        total = 0
        limit = min(declared_size, MAX_FILE_BYTES)
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(tmp_path, flags, 0o600)
            with os.fdopen(fd, "wb") as fh:
                async for chunk in chunks:
                    if cancel_event.is_set():
                        raise Fault("UPLOAD_INTERRUPTED", 409)
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_FILE_BYTES:
                        raise Fault("FILE_TOO_LARGE", 413)
                    if total > limit:
                        raise Fault("SIZE_MISMATCH", 422)
                    hasher.update(chunk)
                    if remote:
                        async with asyncio.timeout(self.cfg.upload_timeout):
                            await file_io(fh.write, chunk)
                    else:
                        await file_io(fh.write, chunk)
                async with asyncio.timeout(self.cfg.upload_timeout if remote else None):
                    await file_io(fh.flush)
                    await file_io(os.fsync, fh.fileno())
            if cancel_event.is_set():
                raise Fault("UPLOAD_INTERRUPTED", 409)
            if total == 0:
                raise Fault("EMPTY_FILE", 422)
            if total != declared_size:
                raise Fault("SIZE_MISMATCH", 422)
            return tmp_path, hasher.hexdigest(), total
        except OSError as exc:
            self.release_temp(tmp_path)
            if exc.errno == errno.ENOSPC:
                if self.owner_id is not None:
                    raise Fault("STORAGE_LIMIT", 507) from None
                raise Fault("STORAGE_FULL", 507) from None
            raise Fault("UPLOAD_INTERRUPTED", 409) from None
        except BaseException:
            self.release_temp(tmp_path)
            raise

    def release_temp(self, tmp_path: Path) -> None:
        self._active_tmp_files.discard(tmp_path)
        discard_file(tmp_path)

    def publish(self, tmp_path: Path, blob_id: str) -> Path:
        """Caller holds the digest lock. Never unlink the old object first."""
        target = self.object_path(blob_id)
        require(tmp_path.parent == self.tmp_dir, "INVALID_FILE", 422)
        require(not self.leases.has_lease(blob_id), "UPLOAD_CONFLICT")
        if os.name == "nt":
            from windows_files import pinned

            with pinned(tmp_path):
                paths.file(tmp_path)
                tmp_path.chmod(0o400)
        else:
            tmp_path.chmod(0o400)
        with _replaceable(target):
            os.replace(tmp_path, target)
        return target

    async def commit_content(
        self,
        tmp_path: Path,
        sha256_hex: str,
        size_bytes: int,
        db_commit: Callable[[str], Any],
    ) -> Any:
        """Under per-sha256 lock, deduplicate or move temp file into objects/{blob_id}."""
        lock = self._sha_lock(sha256_hex)
        async with lock:
            new_blob_id = uid()
            moved_new = None
            try:
                existing_id, existing_state = await db_commit_lookup(db_commit, sha256_hex)
                if existing_id:
                    existing_path = self.object_path(existing_id)
                    needs_restore = (
                        existing_state != "available"
                        or not existing_path.is_file()
                        or existing_path.is_symlink()
                        or not await file_io(
                            verify_file_sha256, existing_path, sha256_hex
                        )
                    )
                    if needs_restore:
                        self.publish(tmp_path, existing_id)
                    else:
                        discard_file(tmp_path)
                    self._active_tmp_files.discard(tmp_path)
                    return await db_commit(existing_id)

                moved_new = self.publish(tmp_path, new_blob_id)
                self._active_tmp_files.discard(tmp_path)
                return await db_commit(new_blob_id)
            except BaseException:
                if moved_new is not None and not self.leases.has_lease(new_blob_id):
                    discard_file(moved_new)
                self.release_temp(tmp_path)
                raise

    def verify_or_quarantine(
        self,
        blob_id: str,
        expected_sha256: str,
    ) -> Path | None:
        path = self.object_path(blob_id)
        if _is_symlink_anywhere(path, self.root) or not path.is_file():
            return None
        if verify_file_sha256(path, expected_sha256):
            return path
        # Corrupt file: isolate into quarantine
        self.ensure_dirs()
        qpath = self.quarantine_dir / f"{blob_id}-{uid()[:8]}"
        with suppress(OSError):
            path.chmod(0o600)
            os.replace(path, qpath)
        return None

    async def gc_pending_blobs(self, db: Any) -> int:
        # Only after the mutation succeeded is its now-deleted target allowed
        # to be absent. Keep the actor, owner, task and library guards in force.
        from db import resource_check

        token = resource_check.set(None)
        try:
            return await self._collect_unreferenced(db)
        finally:
            resource_check.reset(token)

    async def _collect_unreferenced(self, db: Any) -> int:
        if self.leases.gc_is_paused():
            return 0
        pending = await db.read(
            lambda d: d.rows(
                """SELECT b.id, b.sha256 FROM attachment_blobs b
                WHERE b.state='pending_delete'
                AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.blob_id=b.id)"""
            )
        )
        deleted = 0
        for row in pending:
            blob_id = row["id"]
            sha = row["sha256"]
            async with self._sha_lock(sha):
                if self.leases.gc_is_paused() or self.leases.has_lease(blob_id):
                    continue
                still_unreferenced = await db.read(
                    lambda d, bid=blob_id: bool(
                        d.value(
                            """SELECT 1 FROM attachment_blobs b
                            WHERE b.id=? AND b.state='pending_delete'
                            AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.blob_id=b.id)""",
                            bid,
                        )
                    )
                )
                if not still_unreferenced:
                    continue
                path = self.object_path(blob_id)
                if not discard_file(path):
                    continue
                await db.call(
                    lambda d, bid=blob_id: d.execute(
                        """DELETE FROM attachment_blobs
                        WHERE id=? AND state='pending_delete'
                        AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.blob_id=?)""",
                        bid,
                        bid,
                    )
                )
                deleted += 1
        return deleted

    async def startup_sweep(self, db: Any) -> None:
        self.ensure_dirs()
        # 1. Remove orphaned temp files (not currently active)
        for p in list(self.tmp_dir.iterdir()):
            if p not in self._active_tmp_files:
                with suppress(OSError):
                    if p.is_dir() and not is_link(p):
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        discard_file(p)
        # 2. Mark any unreferenced blobs as pending_delete and GC
        await db.call(
            lambda d: d.execute(
                """UPDATE attachment_blobs SET state='pending_delete'
                WHERE state!='pending_delete'
                AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.blob_id=attachment_blobs.id)"""
            )
        )
        await self.gc_pending_blobs(db)
        # 3. Remove orphaned physical files in objects/ not tracked by DB
        tracked = set(
            await db.read(
                lambda d: [r["id"] for r in d.rows("SELECT id FROM attachment_blobs")]
            )
        )
        for p in list(self.objects_dir.iterdir()):
            if p.name not in tracked and not self.leases.has_lease(p.name):
                discard_file(p)


async def db_commit_lookup(db_commit: Callable[[str], Any], sha256_hex: str):
    # db_commit carries an optional `.lookup` attribute for existing sha256 checks
    lookup = getattr(db_commit, "lookup", None)
    if lookup is None:
        return None, None
    return await lookup(sha256_hex)


def verify_file_sha256(path: Path, expected_sha256: str) -> bool:
    hasher = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            while chunk := fh.read(STREAM_CHUNK_BYTES):
                hasher.update(chunk)
    except OSError:
        return False
    return hasher.hexdigest() == expected_sha256


def compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(STREAM_CHUNK_BYTES):
            hasher.update(chunk)
    return hasher.hexdigest()


def require_available_blob(
    store: BlobStore,
    blob_id: str,
    sha256_hex: str,
    state: str,
    mark_missing_cb: Callable[[str], None] | None = None,
) -> Path:
    require(state == "available", "ATTACHMENT_MISSING", 410)
    verified = store.verify_or_quarantine(blob_id, sha256_hex)
    if verified is None:
        if mark_missing_cb is not None:
            mark_missing_cb(blob_id)
        raise Fault("ATTACHMENT_MISSING", 410)
    return verified
