"""Trusted attachment reader broker: per-run authorization, IPC server, and sandboxed worker execution."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import signal
import sys
import tempfile
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from attachments import BlobStore, ToolEnv
from db import Fault, require
from identity.security import RateLimit
from workspaces.capacity import Capacity

ALLOWED_TOOL_ARGS = frozenset({"attachment_id", "page", "sheet", "line_start", "line_end", "ocr"})
WORKER_PATH = Path(__file__).resolve().with_name("reader_worker.py")
MCP_PATH = Path(__file__).resolve().with_name("reader_mcp.py")


@dataclass
class AuthorizedBlob:
    attachment_id: str
    blob_id: str
    sha256: str
    extension: str
    state: str


@dataclass
class RunGrant:
    run_id: str
    branch_id: str
    generation: int
    token: str
    attachments: dict[str, AuthorizedBlob]
    active: bool = True
    children: set[str] = field(default_factory=set)
    delivered: bool = False


def _validate_tool_args(args: Any) -> dict[str, Any] | None:
    if not isinstance(args, dict):
        return None
    if not set(args.keys()).issubset(ALLOWED_TOOL_ARGS):
        return None
    aid = args.get("attachment_id")
    if not isinstance(aid, str) or not aid or "/" in aid or "\\" in aid or len(aid) > 64:
        return None
    clean: dict[str, Any] = {"attachment_id": aid}
    for key in ("page", "line_start", "line_end"):
        if key in args and args[key] is not None:
            val = args[key]
            if type(val) is not int or val < 1 or val > 100_000:
                return None
            clean[key] = val
    if "line_start" in clean and "line_end" in clean and clean["line_end"] < clean["line_start"]:
        return None
    if "sheet" in args and args["sheet"] is not None:
        val = args["sheet"]
        if not isinstance(val, str) or not val or len(val) > 128 or any(ord(c) < 32 for c in val):
            return None
        clean["sheet"] = val
    if "ocr" in args and args["ocr"] is not None:
        if type(args["ocr"]) is not bool:
            return None
        clean["ocr"] = args["ocr"]
    return clean


def _probe_bwrap(bwrap_bin: str | None) -> bool:
    if not bwrap_bin or sys.platform != "linux":
        return False
    import subprocess

    try:
        res = subprocess.run(
            [
                bwrap_bin,
                "--unshare-all",
                "--ro-bind",
                "/",
                "/",
                "--",
                "/bin/echo",
                "curio-reader",
            ],
            capture_output=True,
            timeout=3,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == b"curio-reader"
    except (OSError, subprocess.SubprocessError):
        return False


class ReaderBroker:
    """Authenticates MCP read_attachment calls against live run grants and spawns sandboxed workers."""

    def __init__(
        self, store: BlobStore, tool_env: ToolEnv, timeout: float = 30.0,
        *, capacity: Capacity | None = None,
    ) -> None:
        self.capacity = capacity
        self.owner_id = getattr(store.cfg, "owner_id", None)
        require(self.owner_id is None or capacity is not None, "WORKSPACE_UNAVAILABLE", 503)
        self.store = store
        self.tool_env = tool_env
        self.timeout = timeout
        self._grants_by_token: dict[str, RunGrant] = {}
        self._tokens_by_run: dict[str, str] = {}
        self._native_sessions: dict[str, str] = {}
        self._active_procs: dict[str, set[asyncio.subprocess.Process]] = {}
        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._sock_path: Path | None = None
        self._server: asyncio.AbstractServer | None = None
        self._bwrap_usable: bool | None = None

    @property
    def sock_path(self) -> Path | None:
        return self._sock_path

    @property
    def ready(self) -> bool:
        return bool(self._server and self._bwrap_usable and self.tool_env.bwrap)

    def active_reader_count(self) -> int:
        return sum(len(s) for s in self._active_procs.values())

    async def recheck(self, bwrap: str | None) -> None:
        # Harness protection is independent. Never run the parser in direct mode.
        self.tool_env = replace(self.tool_env, bwrap=bwrap)
        if self._server is None:
            await self.start()
        else:
            self._bwrap_usable = await asyncio.to_thread(_probe_bwrap, bwrap)

    async def start(self) -> None:
        if self._server is not None:
            return
        if sys.platform != "linux":
            return
        self._bwrap_usable = await asyncio.to_thread(_probe_bwrap, self.tool_env.bwrap)
        if not self._bwrap_usable:
            return
        try:
            self._tmp = tempfile.TemporaryDirectory(prefix="curio-reader-")
            os.chmod(self._tmp.name, 0o700)
            self._sock_path = Path(self._tmp.name) / "broker.sock"
            self._server = await asyncio.start_unix_server(
                self._handle_client, path=str(self._sock_path)
            )
            os.chmod(self._sock_path, 0o600)
        except OSError:
            # A failed reader transport must not prevent text-only conversations.
            await self.close()

    async def close(self) -> None:
        self.revoke_all()
        if self._server is not None:
            self._server.close()
            with suppress(Exception):
                await self._server.wait_closed()
            self._server = None
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None
            self._sock_path = None

    def register_run(
        self,
        run_id: str,
        branch_id: str,
        generation: int,
        authorized: list[AuthorizedBlob],
        *,
        session_token: str | None = None,
    ) -> str:
        self.revoke_run(run_id)
        token = session_token or secrets.token_urlsafe(32)
        require(token not in self._grants_by_token, "PERMISSION_DENIED", 403)
        grant = RunGrant(
            run_id=run_id,
            branch_id=branch_id,
            generation=generation,
            token=token,
            attachments={a.attachment_id: a for a in authorized},
        )
        self._grants_by_token[token] = grant
        self._tokens_by_run[run_id] = token
        return token

    def delivered(self, token: str | None) -> bool:
        grant = self._grants_by_token.get(token or "")
        return bool(grant and grant.active and grant.delivered)

    @contextmanager
    def subset(self, token: str, ids: list[str]):
        """A child can refer only to the requested part of this exact live grant."""
        grant = self._grants_by_token.get(token)
        if not grant or not grant.active or not set(ids) <= grant.attachments.keys():
            raise Fault("PERMISSION_DENIED", 403)
        child = self.register_run(
            secrets.token_hex(24),
            grant.branch_id,
            grant.generation,
            [grant.attachments[aid] for aid in ids],
        )
        grant.children.add(child)
        try:
            yield child
        finally:
            grant.children.discard(child)
            self.revoke_session_token(child)

    def allocate_session_token(self) -> str:
        return secrets.token_urlsafe(32)

    def revoke_session_token(self, token: str | None) -> None:
        if not token:
            return
        grant = self._grants_by_token.pop(token, None)
        if grant:
            grant.active = False
            for child in tuple(grant.children):
                self.revoke_session_token(child)
            if self._tokens_by_run.get(grant.run_id) == token:
                self._tokens_by_run.pop(grant.run_id, None)
            self._kill_procs(grant.run_id)

    def _kill_procs(self, run_id: str) -> None:
        procs = self._active_procs.pop(run_id, set())
        for proc in procs:
            if proc.returncode is None:
                with suppress(ProcessLookupError, OSError):
                    if os.name == "posix":
                        os.killpg(proc.pid, signal.SIGKILL)
                    else:
                        proc.kill()

    def revoke_run(self, run_id: str) -> None:
        token = self._tokens_by_run.get(run_id)
        if token:
            self.revoke_session_token(token)
        else:
            self._kill_procs(run_id)

    def revoke_branch(self, branch_id: str) -> None:
        for run_id, token in list(self._tokens_by_run.items()):
            grant = self._grants_by_token.get(token)
            if grant and grant.branch_id == branch_id:
                self.revoke_run(run_id)

    def revoke_all(self) -> None:
        self._native_sessions.clear()
        for run_id in list(self._tokens_by_run):
            self.revoke_run(run_id)

    def mcp_server_config(self, token: str) -> dict[str, Any] | None:
        if not self.ready or not self._sock_path:
            return None
        return {
            "name": "curio-attachments",
            "command": sys.executable,
            "args": [str(MCP_PATH)],
            "env": [
                {"name": "CURIO_READER_SOCK", "value": str(self._sock_path)},
                {"name": "CURIO_READER_TOKEN", "value": token},
            ],
        }

    def verified_token(self, servers: list[dict]) -> str:
        """Accept exactly our own descriptor. Never execute an incoming MCP command."""
        try:
            token = servers[0]["env"][1]["value"]
        except (KeyError, IndexError, TypeError):
            token = None
        if (
            not isinstance(token, str)
            or not token
            or not self.ready
            or servers != [self.mcp_server_config(token)]
        ):
            raise Fault("FILE_READER_UNAVAILABLE", 422)
        return token

    @contextmanager
    def native_session(self, channel: str, sid: str, token: str):
        """Temporarily route a trusted MCP transport's session to its live grant."""
        key = f"{channel}:{sid}"
        require(
            channel
            and sid
            and key not in self._native_sessions
            and token in self._grants_by_token,
            "PERMISSION_DENIED",
            403,
        )
        self._native_sessions[key] = token
        try:
            yield
        finally:
            self._native_sessions.pop(key, None)

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=5)
            if not raw:
                return
            req = json.loads(raw.decode("utf-8"))
            key = req.get("token") if isinstance(req, dict) else None
            if not isinstance(key, str):
                raise TypeError("invalid token")
            token = self._native_sessions.get(key, "") if ":" in key else key
            resp = await self.invoke(token, req.get("arguments"))
            writer.write((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            await writer.drain()
            grant = self._grants_by_token.get(token)
            if grant and grant.active and resp.get("ok") is True:
                grant.delivered = True
        except (OSError, TimeoutError, TypeError, ValueError):
            with suppress(Exception):
                writer.write(
                    (
                        json.dumps(
                            {"ok": False, "message": "读取请求无效"}, ensure_ascii=False
                        )
                        + "\n"
                    ).encode("utf-8")
                )
                await writer.drain()
        finally:
            writer.close()
            with suppress(Exception):
                await writer.wait_closed()

    def _build_worker_command(
        self, blob_path: Path, ext: str
    ) -> tuple[list[str], str] | None:
        if self.ready and self.tool_env.bwrap:
            safe_ext = "".join(ch for ch in ext.lower() if ch.isalnum()) or "bin"
            sandbox_input = f"/tmp/input_blob.{safe_ext}"
            cmd = [
                self.tool_env.bwrap,
                "--unshare-all",
                "--die-with-parent",
                "--new-session",
                "--proc",
                "/proc",
                "--dev",
                "/dev",
                "--tmpfs",
                "/tmp",
            ]
            # Expose only read-only system dirs, python venv, worker script, tools, tessdata, and single blob
            for sys_dir in (
                "/usr",
                "/etc/fonts",
                "/etc/alternatives",
                "/etc/ld.so.cache",
            ):
                if Path(sys_dir).exists():
                    cmd.extend(["--ro-bind", sys_dir, sys_dir])
            for sys_link in ("/lib", "/lib64", "/bin"):
                p = Path(sys_link)
                if p.is_symlink():
                    cmd.extend(["--symlink", os.readlink(p), sys_link])
                elif p.exists():
                    cmd.extend(["--ro-bind", sys_link, sys_link])

            py_roots: list[str] = [str(Path(sys.executable).parent.parent)]
            exe_path = Path(sys.executable)
            if exe_path.is_symlink():
                raw_target = Path(os.readlink(exe_path))
                if not raw_target.is_absolute():
                    raw_target = exe_path.parent / raw_target
                # uv venvs often symlink to a minor-version symlink dir (e.g. cpython-3.12 -> cpython-3.12.16)
                target_root = raw_target.parent.parent
                if target_root.is_symlink():
                    py_roots.append(str(target_root.parent))
                else:
                    py_roots.append(str(target_root))
            py_roots.append(str(exe_path.resolve().parent.parent))
            for py_root in dict.fromkeys(py_roots):
                if Path(py_root).exists():
                    cmd.extend(["--ro-bind", py_root, py_root])
            cmd.extend(["--ro-bind", str(WORKER_PATH), str(WORKER_PATH)])
            if self.tool_env.tools_dir and self.tool_env.tools_dir.is_dir():
                cmd.extend(["--ro-bind", str(self.tool_env.tools_dir), str(self.tool_env.tools_dir)])
            if self.tool_env.tessdata_dir and self.tool_env.tessdata_dir.is_dir():
                cmd.extend(
                    ["--ro-bind", str(self.tool_env.tessdata_dir), str(self.tool_env.tessdata_dir)]
                )
            # Also bind local office library root if tools reference it
            office_dir = (
                self.tool_env.tools_dir.parent / "office"
                if self.tool_env.tools_dir
                else None
            )
            if office_dir and office_dir.is_dir():
                cmd.extend(["--ro-bind", str(office_dir), str(office_dir)])
            cmd.extend(["--ro-bind", str(blob_path), sandbox_input])
            cmd.extend(["--chdir", "/tmp", "--", sys.executable, "-I", str(WORKER_PATH)])
            return cmd, sandbox_input

        return None

    async def invoke(self, token: str, raw_args: Any) -> dict[str, Any]:
        grant = self._grants_by_token.get(token)
        if not grant or not grant.active:
            return {"ok": False, "error_code": "PERMISSION_DENIED", "message": "当前任务无权读取附件"}

        clean = _validate_tool_args(raw_args)
        if not clean:
            return {
                "ok": False,
                "error_code": "INVALID_ATTACHMENT_INPUT",
                "message": "读取参数不合法或包含不允许的字段",
            }

        item = grant.attachments.get(clean["attachment_id"])
        if not item:
            return {
                "ok": False,
                "error_code": "PERMISSION_DENIED",
                "message": "目标附件不在本轮授权范围内",
            }
        if item.state != "available":
            return {
                "ok": False,
                "error_code": "ATTACHMENT_MISSING",
                "message": "该资料原件已缺失，无法读取",
            }

        # All parsers can spawn subprocesses, including image/PDF readers.
        # Charge the same pool before hashing the file or starting any worker.
        slot = (self.capacity.slot(self.owner_id, "ocr")
                if self.capacity and self.owner_id else nullcontext())
        try:
            with slot:
                return await self._read(grant, item, clean)
        except RateLimit:
            return {
                "ok": False, "error_code": "RATE_LIMITED",
                "message": "文档读取任务已满，请稍后重试",
            }

    async def _read(
        self, grant: RunGrant, item: AuthorizedBlob, clean: dict[str, Any],
    ) -> dict[str, Any]:
        async with self.store.leases.lease(item.blob_id):
            verified_path = await asyncio.to_thread(
                self.store.verify_or_quarantine, item.blob_id, item.sha256
            )
            if verified_path is None:
                return {
                    "ok": False,
                    "error_code": "ATTACHMENT_MISSING",
                    "message": "该资料原件已缺失或校验失败",
                }
            if not grant.active:
                return {"ok": False, "error_code": "PERMISSION_DENIED", "message": "授权已撤销"}

            command = self._build_worker_command(verified_path, item.extension)
            if not command:
                return {
                    "ok": False,
                    "error_code": "FILE_READER_UNAVAILABLE",
                    "message": "附件隔离环境不可用",
                }
            cmd, target_path = command
            payload = {
                "path": target_path,
                "extension": item.extension,
                "page": clean.get("page"),
                "sheet": clean.get("sheet"),
                "line_start": clean.get("line_start"),
                "line_end": clean.get("line_end"),
                "ocr": clean.get("ocr", False),
                "tools": {
                    "pdftotext": self.tool_env.pdftotext,
                    "pdftoppm": self.tool_env.pdftoppm,
                    "pdfinfo": self.tool_env.pdfinfo,
                    "tesseract": self.tool_env.tesseract,
                    "catdoc": self.tool_env.catdoc,
                    "xls2csv": self.tool_env.xls2csv,
                    "catppt": self.tool_env.catppt,
                },
                "tessdata_dir": str(self.tool_env.tessdata_dir)
                if self.tool_env.tessdata_dir
                else None,
            }
            safe_env = {
                "PATH": "/usr/bin:/bin",
                "LANG": os.environ.get("LANG", "C.UTF-8"),
                "PYTHONIOENCODING": "utf-8",
            }
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=safe_env,
                    start_new_session=True,
                )
            except OSError:
                return {
                    "ok": False,
                    "error_code": "FILE_READER_UNAVAILABLE",
                    "message": "无法启动隔离读取器",
                }
            bucket = self._active_procs.setdefault(grant.run_id, set())
            bucket.add(proc)
            try:
                if not grant.active:
                    self._kill_procs(grant.run_id)
                stdout, _ = await asyncio.wait_for(
                    proc.communicate(json.dumps(payload).encode("utf-8")),
                    timeout=self.timeout,
                )
            except (TimeoutError, asyncio.CancelledError) as exc:
                with suppress(ProcessLookupError, OSError):
                    if os.name == "posix":
                        os.killpg(proc.pid, signal.SIGKILL)
                    else:
                        proc.kill()
                with suppress(Exception):
                    await proc.wait()
                if isinstance(exc, asyncio.CancelledError):
                    raise
                return {
                    "ok": False,
                    "error_code": "FILE_READER_UNAVAILABLE",
                    "message": "文档解析超时，已终止子进程",
                }
            finally:
                bucket.discard(proc)
                if not bucket:
                    self._active_procs.pop(grant.run_id, None)

            # Re-verify grant still active before returning content
            if not grant.active:
                return {"ok": False, "error_code": "PERMISSION_DENIED", "message": "任务已结束，结果已丢弃"}
            if proc.returncode:
                return {
                    "ok": False,
                    "error_code": "FILE_READER_UNAVAILABLE",
                    "message": "隔离读取器异常退出",
                }

            try:
                return json.loads(stdout.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return {
                    "ok": False,
                    "error_code": "INVALID_FILE",
                    "message": "文档读取进程返回异常",
                }
