"""Versioned, account-local answer attachments and private working files."""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
import zipfile
from contextlib import AsyncExitStack
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import unquote

from attachments import (
    ALL_TARGET_EXTENSIONS,
    MAX_FILE_BYTES,
    MAX_NEW_FILES,
    compute_file_sha256,
    discard_file,
    sniff_and_validate,
    unlink_private,
    validate_filename,
)
from db import Fault, canonical_id, file_io, now, require, uid
from private_files import is_link
from selectable import MD

PREFIX = "answer-files:"
current: ContextVar[Workspace | None] = ContextVar("answer_workspace", default=None)
MAX_ENTRIES = 2048
SKIP = {".git", ".venv", "node_modules", "__pycache__", ".cache", ".pytest_cache"}


def restore_entries(d):
    result = {}
    for key, raw in d.execute("""SELECT key,value_json FROM settings s
            JOIN runs r ON s.key='answer-files:' || r.answer_version_id
            WHERE r.status='completed'"""):
        doc = json.loads(raw)
        require(
            isinstance(doc, dict) and doc.keys() <= {"out", "work", "warnings"},
            "INVALID_BACKUP",
            422,
        )
        warnings = doc.get("warnings", [])
        require(
            isinstance(warnings, list)
            and len(warnings) <= 10
            and all(isinstance(w, str) and len(w) < 512 for w in warnings),
            "INVALID_BACKUP",
            422,
        )
        for field in ("out", "work"):
            ids = doc.get(field, [])
            require(
                isinstance(ids, list)
                and len(ids) <= MAX_ENTRIES
                and all(canonical_id(i) for i in ids),
                "INVALID_BACKUP",
                422,
            )
        result[key] = raw
    return result


def prune(d):
    d.execute("""DELETE FROM settings WHERE key GLOB 'answer-files:*' AND NOT EXISTS
        (SELECT 1 FROM runs WHERE answer_version_id=substr(settings.key,14)
         AND status='completed' AND NOT cancelled_by_user)""")


def rows(d, versions, field="out"):
    versions = list(versions)
    if not versions:
        return []
    return d.rows(
        """SELECT r.answer_version_id AS version_id, r.branch_id, r.question_version_id,
        q.message_id AS question_message_id, a.*, b.size_bytes,b.sha256,b.state AS blob_state
        FROM json_each(?) wanted JOIN settings s ON s.key='answer-files:' || wanted.value
        JOIN runs r ON r.answer_version_id=wanted.value AND r.status='completed' AND NOT r.cancelled_by_user
        JOIN message_versions q ON q.id=r.question_version_id
        JOIN json_each(s.value_json,?) entry JOIN attachments a ON a.id=entry.value
        JOIN attachment_blobs b ON b.id=a.blob_id
        ORDER BY wanted.key, entry.key""",
        json.dumps(versions),
        "$." + field,
    )


def warnings_by_version(d, versions):
    return {
        vid: json.loads(raw)
        for vid, raw in d.execute(
            """SELECT wanted.value,json_extract(s.value_json,'$.warnings')
        FROM json_each(?) wanted JOIN settings s ON s.key='answer-files:' || wanted.value
        WHERE json_array_length(s.value_json,'$.warnings') > 0""",
            json.dumps(list(versions)),
        )
    }


def by_version(d, versions):
    from records import attachment_dto

    result = {}
    for item in rows(d, versions):
        result.setdefault(item["version_id"], []).append(attachment_dto(item))
    return result


def path(d, branch, tip):
    """Walk exact predecessors including fork answers, never all attempts at a question."""
    return [
        r[0]
        for r in d.execute(
            """WITH RECURSIVE chain(b,v,depth) AS (
        SELECT ?,?,0
        UNION ALL
        SELECT CASE WHEN m.predecessor_version_id IS NULL THEN br.parent_id ELSE b END,
          coalesce(m.predecessor_version_id,a.message_version_id),chain.depth+1
        FROM chain JOIN branches br ON br.id=b
        LEFT JOIN message_versions mv ON mv.id=v
        LEFT JOIN messages m ON m.id=mv.message_id AND m.branch_id=b
        LEFT JOIN anchors a ON a.child_branch_id=b
        WHERE chain.depth<10000 AND (v IS NULL OR m.id IS NOT NULL) AND (m.predecessor_version_id IS NOT NULL OR br.parent_id IS NOT NULL)
    ) SELECT chain.v FROM chain JOIN runs r ON r.answer_version_id=chain.v AND r.branch_id=chain.b
      WHERE r.status='completed' AND NOT r.cancelled_by_user ORDER BY chain.depth""",
            branch,
            tip,
        )
    ]


def materials(d, branch, tip):
    from records import attachment_dto

    for item in rows(d, reversed(path(d, branch, tip))):
        yield (
            dict(
                attachment_dto(item),
                origin="generated",
                source_branch_id=item["branch_id"],
                source_question_message_id=item["question_message_id"],
                source_question_version_id=item["question_version_id"],
            ),
            dict(item, attachment_id=item["id"], generated=True),
        )


def link_order(text):
    result = {}
    for block in MD.parse(text):
        if block.type != "inline":
            continue
        for token in block.children or ():
            if token.type == "link_open":
                href = token.attrGet("href") or ""
                if isinstance(href, str) and href.startswith("outputs/"):
                    name = unquote(href[8:])
                    result.setdefault(name, len(result))
    return result


def _open_regular(root, relative):
    """Open each component relative to a pinned directory without following links."""
    require(
        relative.parts and not relative.anchor and ".." not in relative.parts,
        "INVALID_FILE",
        422,
    )
    if os.name == "nt":
        from windows_files import open_regular

        return open_regular(root / relative)
    with_root = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(root, with_root)
    try:
        for part in relative.parts[:-1]:
            sub = os.open(part, with_root, dir_fd=fd)
            os.close(fd)
            fd = sub
        source = os.open(
            relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
        )
    finally:
        os.close(fd)
    return source


def copy_regular(root, relative, dest):
    source = _open_regular(root, relative)
    with os.fdopen(source, "rb") as fh:
        before = os.fstat(source)
        require(
            stat.S_ISREG(before.st_mode)
            and before.st_nlink == 1
            and before.st_size <= MAX_FILE_BYTES,
            "INVALID_FILE",
            422,
        )
        with dest.open("xb") as writer:
            left = before.st_size
            while left:
                block = fh.read(min(left, 65536))
                require(block, "INVALID_FILE", 422)
                writer.write(block)
                left -= len(block)
        after = os.fstat(source)
        require(
            (before.st_size, before.st_ctime_ns) == (after.st_size, after.st_ctime_ns),
            "INVALID_FILE",
            422,
        )
        return before


def inspect_file(root, rel, dest, output):
    str(rel).encode("utf-8")
    info = copy_regular(root, rel, dest)
    if output:
        name, ext = validate_filename(rel.name, [*ALL_TARGET_EXTENSIONS, "zip"])
        require(
            name == rel.name and not name.startswith(".") and len(name.encode()) <= 255,
            "INVALID_FILE",
            422,
        )
        if ext == "zip":
            require(zipfile.is_zipfile(dest), "INVALID_FILE", 422)
            mime, preview = "application/zip", "none"
        else:
            mime, preview = sniff_and_validate(dest, ext)
    else:
        name = rel.as_posix()
        ext = "exec" if info.st_mode & 0o111 else "data"
        mime, preview = "application/octet-stream", "none"
        if not info.st_size:
            # The blob store accepts nonempty objects only.
            dest.write_bytes(b"\0")
            ext += ":empty"
    return (
        {
            "id": uid(),
            "name": name,
            "extension": ext,
            "media_type": mime,
            "preview_kind": preview,
        },
        compute_file_sha256(dest),
        dest.stat().st_size,
    )


def candidates(root, text, output):
    paths = []
    if is_link(root) or not root.is_dir():
        raise Fault("INVALID_FILE", 422)
    visited = 0
    for parent, dirs, files in os.walk(root):
        visited += 1
        require(
            visited <= MAX_ENTRIES and len(Path(parent).relative_to(root).parts) <= 64,
            "EXECUTION_RESOURCE_LIMIT",
            503,
        )
        excluded = SKIP | ({"outputs"} if Path(parent) == root else set())
        dirs[:] = (
            []
            if output
            else sorted(name for name in dirs if os.path.normcase(name) not in excluded)
        )
        if os.name == "nt":
            from windows_files import component

            require(
                all(component(name) for name in [*files, *dirs]), "INVALID_FILE", 422
            )
            require(
                not any(is_link(Path(parent) / name) for name in dirs),
                "INVALID_FILE",
                422,
            )
        for name in files:
            normalized = os.path.normcase(name)
            if not output and (normalized == ".env" or normalized.startswith(".env.")):
                continue
            paths.append((Path(parent) / name).relative_to(root))
            require(len(paths) <= MAX_ENTRIES, "EXECUTION_RESOURCE_LIMIT", 503)
    order = link_order(text) if paths and text else {}
    return sorted(paths, key=lambda p: (order.get(p.name, len(order)), str(p)))


class Workspace:
    """One admitted answer. No writable path is shared between runs."""

    def __init__(self, jobs, ticket):
        self.jobs = jobs
        self.store = jobs.store
        self.ticket = ticket
        self.stack = AsyncExitStack()
        self.items = []
        self.objects = {}
        self.warnings = []
        self.delivery_failed = False
        self.expected_outputs: dict[str, str] = {}
        self.manifest = {"out": [], "work": []}
        self.created = []
        self.pending_commit = False
        self.private = True
        self.native_inputs = False
        self.sources = {}
        self.temp = []
        self.base = None

    async def __aenter__(self):
        self.token = current.set(self)
        return self

    async def __aexit__(self, *exc):
        current.reset(self.token)
        try:
            # On uncertain DB failure leave recovery to startup_sweep.
            if not self.pending_commit:
                for obj in self.created:
                    discard_file(obj)
            for tmp in self.temp:
                self.store.release_temp(tmp)
        finally:
            await self.stack.aclose()

    def make(self):
        if self.base:
            return
        # Linux charges tmpfs writes to the command resource group. Windows
        # uses an ACL-restricted scratch directory, pending disk-budget tests.
        scratch = (
            "/dev/shm"
            if os.name == "posix" and self.private and Path("/dev/shm").is_dir()
            else None
        )
        self.base = Path(
            self.stack.enter_context(
                tempfile.TemporaryDirectory(
                    dir=scratch, prefix="curio-files-", ignore_cleanup_errors=True
                )
            )
        )
        self.work = self.base / "work"
        self.out = self.work / "outputs"
        self.inputs = self.base / "inputs"
        self.packages = self.base / "packages"
        for folder in (self.work, self.out, self.inputs, self.packages):
            folder.mkdir(mode=0o700)

    async def prepare(self, r, materials, private):
        if self.base:
            return
        self.private = private
        self.make()
        self.ticket.check()
        from timeline.reducer import current as execution

        e = execution.get()
        if private and e and e.directory:
            self.work = Path(e.directory["path"])
            self.native_inputs = True
        if private and (not e or not e.directory or e.restore_work):

            def lookup(d):
                versions = path(d, r["branch_id"], r["question_version_id"])
                return rows(d, versions[:1], "work")

            for entry in await self.jobs.db.read(lookup):
                rel = Path(entry["name"])
                require(
                    not rel.anchor
                    and ".." not in rel.parts
                    and rel.parts
                    and rel.parts[0] != "outputs",
                    "INVALID_BACKUP",
                    422,
                )
                if os.name == "nt":
                    from windows_files import component

                    require(
                        all(map(component, rel.parts))
                        and rel.parts[0].casefold() != "outputs",
                        "INVALID_BACKUP",
                        422,
                    )
                target = self.work / rel
                require(
                    not any(is_link(p) for p in (target, *target.parents))
                    and not target.exists(),
                    "DIRECTORY_CHANGED",
                )
                if os.name == "nt":
                    require(not target.exists(), "INVALID_BACKUP", 422)
                target.parent.mkdir(parents=True, exist_ok=True)
                await self.copy(entry, target)
                if entry["extension"].endswith(":empty"):
                    target.write_bytes(b"")
                if entry["extension"].startswith("exec"):
                    target.chmod(0o700)
        await self.add_inputs(materials)

    def discard_inputs(self, materials):
        for aid, entry in materials.items():
            if canonical_id(aid) and Path(entry["name"]).name == entry["name"]:
                folder = self.inputs / aid
                dest = folder / entry["name"]
                self.sources.pop(dest, None)
                if not is_link(folder):
                    unlink_private(dest)
                    if folder.exists():
                        folder.rmdir()

    async def add_inputs(self, materials, *, created=None):
        private = self.private
        for aid, entry in materials.items():
            if entry["blob_state"] != "available":
                continue
            require(
                canonical_id(aid)
                and Path(entry["name"]).name == entry["name"]
                and entry["name"] not in ("", ".", ".."),
                "INVALID_FILE",
                422,
            )
            if os.name == "nt":
                from windows_files import component

                require(component(entry["name"]), "INVALID_FILE", 422)
            folder = self.inputs / aid
            folder.mkdir()
            if created is not None:
                created[aid] = entry
            dest = folder / entry["name"]
            if private and not self.native_inputs:
                self.sources[dest] = entry
            else:
                await self.copy(entry, dest)
                dest.chmod(0o400)
        self.ticket.check()

    async def stage_inputs(self):
        # The native answer and the runtime tool consume only these copies.
        for dest, entry in list(self.sources.items()):
            self.ticket.check()
            await self.copy(entry, dest)
            dest.chmod(0o400)
            self.sources.pop(dest, None)

    async def copy(self, entry, target):
        async with self.store.leases.lease(entry["blob_id"]):
            src = await file_io(
                self.store.verify_or_quarantine, entry["blob_id"], entry["sha256"]
            )
            require(src is not None, "ATTACHMENT_MISSING", 410)
            await file_io(shutil.copyfile, src, target)

    def check_delivery(self):
        """Only validated, staged outputs can satisfy a declared deliverable."""
        if not self.delivery_failed and not self.expected_outputs:
            return
        missing = self.expected_outputs.copy()
        for item, _ in self.items:
            if item["id"] not in self.manifest["out"]:
                continue
            for name in (item["name"], Path(item["name"]).stem):
                if name in missing and item["media_type"].startswith(missing[name]):
                    del missing[name]
        if self.delivery_failed or missing:
            require(self.manifest["out"], "DELIVERY_FAILED", 503)
            self.warnings.append("部分后台任务未成功交付，请查看执行详情。")

    async def collect(self, r):
        if not self.base:
            return
        for field, root in [("out", self.out), ("work", self.work)]:
            if field == "work" and not self.private:
                continue
            output = field == "out"
            try:
                paths = await file_io(
                    candidates,
                    root,
                    r["partial_text"] if output else "",
                    output,
                )
            except (Fault, OSError):
                self.warnings.append("文件过多或无法保存")
                continue
            for rel in paths:
                if output and len(self.manifest[field]) >= MAX_NEW_FILES:
                    self.warnings.append("交付文件超过数量上限")
                    break
                self.ticket.check()
                tmp = self.store.tmp_dir / uid()
                self.temp.append(tmp)
                self.store._active_tmp_files.add(tmp)
                try:
                    size = (root / rel).lstat().st_size
                    if size > MAX_FILE_BYTES:
                        raise Fault("FILE_TOO_LARGE", 413)
                    if self.ticket.output:
                        self.ticket.output.reserve_file(size + 4096)
                    item, sha, size = await file_io(
                        inspect_file, root, rel, tmp, output
                    )
                except (
                    OSError,
                    ValueError,
                    Fault,
                    UnicodeError,
                    zipfile.BadZipFile,
                ) as exc:
                    if len(self.warnings) < 5:
                        reason = (
                            "容量不足"
                            if isinstance(exc, Fault) and exc.code == "STORAGE_LIMIT"
                            else "文件无效或超过限制"
                        )
                        name = (
                            rel.name.encode("utf8", "replace").decode()
                            if output
                            else "工作文件"
                        )
                        self.warnings.append(f"{name} · {reason}")
                    continue
                from harness_plugins import activity

                activity.progress("file")
                self.objects.setdefault(sha, (tmp, size))
                self.items.append((item, sha))
                self.manifest[field].append(item["id"])
        self.check_delivery()
        if not r["partial_text"].strip():
            require(self.manifest["out"], "EMPTY_RESPONSE", 503)
        for sha in sorted(self.objects):
            tmp, size = self.objects[sha]
            await self.stack.enter_async_context(self.store._sha_lock(sha))
            existing = await self.jobs.db.read(
                lambda d, sha=sha: d.value(
                    "SELECT id FROM attachment_blobs WHERE sha256=?", sha
                )
            )
            blob = existing or uid()
            if not existing or not await file_io(
                self.store.verify_or_quarantine, blob, sha
            ):
                target = self.store.publish(tmp, blob)
                if not existing:
                    self.created.append(target)
            self.objects[sha] = (blob, size)
        self.ticket.check()
        if self.items or self.warnings:
            r["_files"] = self

    def save(self, d, version):
        self.pending_commit = True
        for sha, (blob, size) in self.objects.items():
            d.execute(
                """INSERT INTO attachment_blobs(id,sha256,size_bytes,state,created_at)
                VALUES(?,?,?,'available',?) ON CONFLICT(id) DO UPDATE SET state='available'""",
                blob,
                sha,
                size,
                now(),
            )
        for item, sha in self.items:
            d.insert(
                "attachments",
                **item,
                blob_id=self.objects[sha][0],
                created_at=now(),
                upload_id=None,
            )
        d.insert(
            "settings",
            key=PREFIX + version,
            value_json=json.dumps(dict(self.manifest, warnings=self.warnings)),
        )


def awaiting_files():
    workspace = current.get()
    return bool(
        workspace
        and workspace.base
        and not workspace.out.is_symlink()
        and workspace.out.is_dir()
        and any(workspace.out.iterdir())
    )
