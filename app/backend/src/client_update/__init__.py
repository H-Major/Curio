"""Curio release updates. One scheduler per installed copy, never per window."""

import asyncio
import logging
import os
import re
import shutil
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import httpx

import app_paths
from db import Fault, require

from .handoff import Handoff
from .network import ProxyInterrupted
from .releases import PACKAGES, GitHub, Limited, version_tuple
from .state import ACTIVE, lock, operation_view, problem, read, write

RETRY_ERRORS = (httpx.HTTPError, OSError, KeyError, ValueError, TypeError, Limited)
PERIOD = 6 * 3600
REUSE_WINDOW = 10 * 60
log = logging.getLogger(__name__)


def stamp(when):
    return datetime.fromtimestamp(when, UTC).isoformat() if when else None


def eligible(session):
    if session is None or os.getenv("CURIO_RELEASE_GENERATION") != session.id:
        return None
    meta = app_paths.package_meta()
    if (
        not meta
        or meta.get("distribution") != "github-release"
        or session.mode != "production"
    ):
        return None
    if (meta["target"], meta["format"]) not in PACKAGES:
        return None
    root = app_paths.app_root()
    if root != Path(__file__).resolve().parents[4]:
        return None
    if meta["format"] == "appimage":
        entry = Path(os.environ.get("APPIMAGE", ""))
        if not entry.is_absolute() or not entry.is_file():
            return None
        entry = entry.resolve()
    elif meta["format"] == "dmg":
        entry = root.parent.parent
    else:
        entry = root
    return meta, entry


def create(session, auth, gateway, workspaces):
    try:
        if config := eligible(session):
            return Updates(session, auth, gateway, workspaces, *config)
    except (OSError, ValueError, app_paths.LaunchError):
        log.warning("客户端更新存储暂不可用。")
    return None


class Updates(Handoff):
    def __init__(self, session, auth, gateway, workspaces, meta, entry):
        self.session = session
        self.auth = auth
        self.workspaces = workspaces
        self.realtime = gateway.realtime
        self.meta, self.entry = meta, entry
        self.data = auth.cfg.data
        self.key = str(
            uuid5(NAMESPACE_URL, f"{meta['format']}/{os.path.normcase(entry)}")
        )
        self.folder = app_paths.default_data_root() / "updates" / self.key
        app_paths.check_writable_path(self.folder)
        if self.folder.is_relative_to(self.data) or self.data.is_relative_to(
            self.folder
        ):
            raise ValueError("data")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_path = self.folder / "state.json"
        self.presence = self.folder / f"running-{session.id}.lock"
        self.enabled = self.guard = False
        self.checker = self.transfer = self.timer = self.install_task = None
        self.confirmations = {}
        self.lease = self.op = self.acknowledgements = None
        self.source = GitHub(meta)
        self.running = lock(self.presence)
        self.leader = lock(self.folder / "scheduler.lock")
        self.shared = None
        if sys.platform != "win32":
            self.shared = lock(
                entry
                if entry.is_file()
                else app_paths.app_root() / "curio-package.json",
                shared=True,
                create=False,
            )
        self.pending_release = None
        self.last_hint = None
        self.hint_after = 0
        self.restarting = False

    async def preflight(self):
        if os.name != "nt" and not self.shared:
            raise app_paths.LaunchError("本安装正在更新，请稍后打开。")
        try:
            key = read(self.state_path, {}).get("last_operation")
        except (ValueError, AttributeError):
            key = None
        token = os.environ.pop("CURIO_UPDATE_RESUME", None)
        op = read(self.operation_path(key)) if key else None
        if not op or op["status"] not in (
            "starting",
            "installing",
            "rolling_back",
            "awaiting_reboot",
            "repair_required",
        ):
            if token:
                raise app_paths.LaunchError("更新记录已变化。")
            return
        if (
            op["status"] == "awaiting_reboot"
            and time.time() - time.monotonic() > op["boot"] + 30
        ):
            op.update(expected=op["to_version"], outcome="succeeded", status="starting")
            token = key
        if (
            not self.leader
            or token != key
            or op["status"] != "starting"
            or op["instance"] != str(self.data)
            or op["expected"] != self.meta["version"]
            or self.session.port != op["port"]
            or self.session.https != op["https"]
            or op["generation"] == self.session.id
        ):
            raise app_paths.LaunchError(
                "上次更新未完成，请先检查客户端更新记录并修复安装。"
            )
        self.op = op
        self.guard = self.restarting = True
        await asyncio.to_thread(self.inspect_data)
        op.update(stage="writing", new_generation=self.session.id)
        write(self.operation_path(key), op)

    def inspect_data(self):
        from identity.storage import SOURCE_HOLD, SystemStore

        from .handoff import libraries

        if (self.data / SOURCE_HOLD).exists():
            raise app_paths.LaunchError("实例已登记停服。")
        with SystemStore(self.data).snapshot() as store:
            owners = [row[0] for row in store.db.execute("SELECT id FROM users")]
            libraries(self.data, owners, preflight=True)

    def started(self, registered):
        if self.restarting:
            admins = [
                row[0]
                for row in self.auth.db.execute(
                    "SELECT id FROM users WHERE role='admin' AND state='active'"
                )
            ]
            if (
                not admins
                or not set(admins).issubset(registered)
                or self.workspaces.registry.blocked
            ):
                raise app_paths.LaunchError("无法验证更新后的工作区。")
            self.op.update(stage="committed")
            write(self.operation_path(self.op["operation_id"]), self.op)
        else:
            self.timer = asyncio.create_task(self.run())

    def verified(self) -> bool:
        # listeners.serve has already probed the exact loopback site and received 204.
        if not self.restarting:
            return False
        reopen = (
            self.op["outcome"] == "succeeded"
            and sys.platform in ("darwin", "win32")
            and self.session.opening == "none"
            and self.op.get("open_desktop", self.op["opening"] != "browser")
        )
        self.op.update(stage="serving", status=self.op["outcome"])
        if reopen:
            # A worker copied from an earlier release also reads this field.
            # Hand the window to the verified service without a second launch.
            self.op["opening"] = "none"
        write(self.operation_path(self.op["operation_id"]), self.op)
        self.guard = self.restarting = False
        self.timer = asyncio.create_task(self.run())
        return reopen

    def released(self):
        if (
            self.op
            and self.op["status"] == "installing"
            and self.op["generation"] == self.session.id
        ):
            write(self.folder / self.op["operation_id"] / "released", self.session.id)

    async def run(self):
        while not self.leader:
            await asyncio.sleep(3)
            self.leader = lock(self.folder / "scheduler.lock")
        try:
            self.restore()
            self.check_automatically(startup=True)
            if self.op and self.op["status"] in {
                "succeeded",
                "cancelled",
                "rolled_back",
                "failed",
            }:
                await asyncio.sleep(5)
                try:
                    await asyncio.to_thread(self.cleanup)
                except (OSError, ValueError, KeyError, TypeError):
                    log.warning("未清理过期更新缓存。")
            while True:
                self.check_hint()
                if not self.active_operation and self.s["next"] <= time.time():
                    self.trigger()
                await asyncio.sleep(10)
        except (OSError, TypeError, ValueError, KeyError):
            log.warning("无法读取客户端更新记录，已保留原文件。")

    def cleanup(self):
        from .state import available

        if not available(self.folder / "install.lock"):
            return
        # Retain the last native installer and rollback copy. Never remove
        # additional files that a user may have stored alongside a portable build.
        for path in self.folder.glob("operation-*.json"):
            item = read(path)
            if item["status"] not in {
                "succeeded",
                "cancelled",
                "rolled_back",
                "failed",
            }:
                continue
            key = str(UUID(item["operation_id"]))
            if path != self.operation_path(key):
                continue
            work = self.folder / key
            if work.parent == self.folder and work.is_dir() and not work.is_symlink():
                shutil.rmtree(work, ignore_errors=True)
            asset = Path(item["asset"])
            if (
                item["status"] == "succeeded"
                and asset.parent == self.folder
                and asset.stem == str(UUID(item["candidate_id"]))
                and asset.suffix in {".pkg", ".deb", ".exe", ".dmg"}
                and (
                    item["format"] not in ("inno", "deb")
                    or item["to_version"] != self.meta["version"]
                )
            ):
                asset.unlink(missing_ok=True)

    def restore(self):
        try:
            self.s = read(self.state_path, {})
            if (
                not isinstance(self.s, dict)
                or type(self.s.get("auto", True)) is not bool
                or type(self.s.get("auto_install", True)) is not bool
            ):
                raise ValueError("preferences")
        except (ValueError, TypeError):
            self.state_path.replace(self.state_path.with_suffix(f".{uuid4()}.bad"))
            self.s = {"auto": False, "auto_install": False}
        for name, value in {
            "revision": 0,
            "settings": 0,
            "auto": True,
            "auto_install": True,
            "next": 0,
            "checked": None,
            "result": "unknown",
            "candidate": None,
            "download": None,
            "etag": None,
            "check_error": None,
            "error": None,
            "shown": None,
        }.items():
            self.s.setdefault(name, value)
        self.source.retry_api = self.s.get("retry_api", 0)
        if self.s.get("installed") != self.meta["version"]:
            self.s.update(
                installed=self.meta["version"],
                published=False,
                next=0,
                etag=None,
                candidate=None,
                download=None,
                result="unknown",
                checked=None,
                error=None,
                check_error=None,
            )
        if op_id := self.s.get("last_operation"):
            self.op = read(self.operation_path(op_id))
            if (
                self.op
                and self.op["status"] == "succeeded"
                and self.op["to_version"] == self.meta["version"]
            ):
                self.s["published"] = True
            if (
                self.op
                and self.op["status"] in ("rolled_back", "failed")
                and self.op["to_version"] != self.meta["version"]
            ):
                self.s["error"] = self.op["error"]
            if self.op and self.op["status"] == "preparing":
                self.fail("UPDATE_UNAVAILABLE", "上次安装准备已中断，请重新确认。")
        if self.s.get("published"):
            self.enable()

    def enable(self):
        self.enabled = True
        self.s["published"] = True
        self.broadcast({"type": "client_update.capability_changed"})
        self.resume()
        self.changed()

    def peers(self):
        return {p for group in self.realtime.devices.values() for p in group if p.ready}

    def broadcast(self, event, *, everyone=False):
        for peer in self.peers():
            if everyone or peer.who.role == "admin" and peer.who.site.entry == "local":
                peer.enqueue(event)

    async def close(self):
        tasks = [
            t for t in (self.timer, self.checker, self.transfer, self.install_task) if t
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.source.client.aclose()
        for handle in (self.running, self.shared, self.leader):
            if handle:
                handle.close()
        self.presence.unlink(missing_ok=True)

    def changed(self):
        self.s["revision"] += 1
        self.s["retry_api"] = self.source.retry_api
        write(self.state_path, self.s)
        if self.enabled:
            self.broadcast(
                {"type": "client_update.changed", "revision": self.s["revision"]}
            )

    @property
    def active_operation(self):
        return self.op and self.op["status"] in ACTIVE | {"repair_required"}

    @property
    def candidate(self):
        return self.s["candidate"]

    @property
    def asset_path(self):
        suffix = {"inno": ".exe", "deb": ".deb", "dmg": ".dmg"}.get(
            self.meta["format"], ".pkg"
        )
        return self.folder / (self.candidate["candidate_id"] + suffix)

    def ready(self):
        return (
            self.candidate is not None
            and self.asset_path.is_file()
            and self.asset_path.stat().st_size == self.candidate["size_bytes"]
        )

    def snapshot(self):
        s = self.s
        phase, actions = "idle", ["check", "set_auto_download", "set_auto_install"]
        if self.active_operation:
            phase, actions = self.op["status"], []
        elif self.ready():
            phase = "ready"
            actions.append("prepare")
            if s["shown"] != self.candidate["version"]:
                actions.append("claim_notice")
        elif self.transfer:
            phase = "downloading"
        elif self.candidate:
            phase = "paused" if s["download"] else "available"
            actions.append("download")
        return {
            "phase": phase,
            "actions": actions,
            "revision": s["revision"],
            "settings_revision": s["settings"],
            "current_version": self.meta["version"],
            "auto_download": s["auto"],
            "auto_install": s["auto_install"],
            "checking": bool(self.checker),
            "last_checked_at": stamp(s["checked"]),
            "next_check_at": stamp(s["next"]),
            "check_result": s["result"],
            "candidate": {k: v for k, v in self.candidate.items() if k != "api_id"}
            if self.candidate
            else None,
            "download": s["download"],
            "check_error": s["check_error"],
            "error": s["error"],
            "operation": operation_view(self.op)
            if self.op and self.op["instance"] == str(self.data)
            else None,
        }

    def match(self, key):
        require(
            self.candidate and key == self.candidate["candidate_id"], "UPDATE_CHANGED"
        )
        require(not self.active_operation, "STATE_CONFLICT")

    def preference(self, revision, name, on):
        require(
            not self.active_operation and revision == self.s["settings"],
            "STATE_CONFLICT",
        )
        if on != self.s[name]:
            previous = self.s.copy()
            self.s[name] = on
            self.s["settings"] += 1
            try:
                self.changed()
            except OSError:
                self.s = previous
                raise Fault("UPDATE_UNAVAILABLE", 503) from None
            if name == "auto_install":
                # Revocation also invalidates countdowns in disconnected windows.
                self.confirmations = {
                    k: v for k, v in self.confirmations.items() if not v.automatic
                }
            elif on:
                self.resume()
            elif self.transfer and self.s["download"]["source"] == "auto":
                self.transfer.cancel()
                self.transfer = None
                self.s["download"]["wait_reason"] = "disabled"
                self.changed()
        return self.snapshot()

    def release_hint(self, version):
        # Relay data may only wake the scheduler. GitHub selects all assets.
        if not self.leader or not isinstance(version, str) or len(version) > 64:
            return
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            return
        hint = version_tuple(version)
        if hint <= version_tuple(self.meta["version"]) or hint == self.last_hint:
            return
        self.pending_release = hint
        self.check_hint()

    def check_hint(self):
        hint = self.pending_release
        if not hint or not self.enabled or self.checker or self.active_operation:
            return
        if self.candidate and version_tuple(self.candidate["version"]) >= hint:
            self.pending_release = None
            return
        if time.monotonic() < self.hint_after:
            return
        self.check_automatically(release=True)
        if self.checker:
            self.pending_release = None
            self.last_hint = hint
            self.hint_after = time.monotonic() + 60

    def check_automatically(self, *, startup=False, release=False):
        if self.active_operation or self.checker:
            return
        now = time.time()
        error = self.s["check_error"]
        if error and self.s["next"] > now:
            if error["code"] == "UPDATE_RATE_LIMITED":
                return
            if not startup and error["code"] == "UPDATE_NETWORK":
                return
        checked = self.s["checked"]
        if not (startup or release) and checked is not None and 0 <= now - checked < REUSE_WINDOW:
            return
        self.trigger()

    def trigger(self):
        require(not self.active_operation, "STATE_CONFLICT")
        if not self.checker:
            self.checker = asyncio.create_task(self.check())
            self.changed()

    async def check(self):
        try:
            if not self.enabled:
                if not await self.source.published():
                    raise ValueError("unpublished")
                self.enable()
            cached = self.s.get("etag") if self.s["result"] != "unknown" else None
            result = await self.source.latest(cached)
            if result and result[0] == "unknown":
                self.s.update(next=time.time() + PERIOD, failures=0, check_error=None)
                return
            if result:
                self.select(*result)
            self.s.update(
                checked=time.time(),
                next=time.time() + PERIOD,
                failures=0,
                check_error=None,
            )
            if self.s["result"] == "missing_asset":
                self.s["check_error"] = problem(
                    "UPDATE_ASSET_MISSING", "该版本尚无匹配的安装包。"
                )
            self.resume()
        except RETRY_ERRORS as exc:
            limited = isinstance(exc, Limited)
            count = min(self.s.get("failures", 0) + 1, 10)
            delay = exc.wait if limited else min(3600, 30 * 2**count)
            self.s.update(
                failures=count,
                next=time.time() + delay,
                check_error=(
                    problem("UPDATE_RATE_LIMITED", "GitHub 请求受限，稍后会自动再试。")
                    if limited
                    else problem(
                        "UPDATE_NETWORK", "暂时无法确认 GitHub 正式版，稍后会自动再试。"
                    )
                ),
            )
        finally:
            if self.checker is asyncio.current_task():
                self.checker = None
                self.changed()

    def select(self, result, target, etag):
        old = self.candidate
        same = old and target and target["candidate_id"] == old["candidate_id"]
        if (
            same
            and old.get("api_id")
            and target.get("api_id") not in (None, old["api_id"])
        ):
            same = False
        if not same:
            if self.transfer:
                self.transfer.cancel()
                self.transfer = None
            if old:
                self.asset_path.unlink(missing_ok=True)
                self.asset_path.with_suffix(".part").unlink(missing_ok=True)
            self.lease = None
            self.confirmations.clear()
            self.s.update(download=None, error=None)
        elif not target.get("api_id"):
            target = old
        self.s.update(candidate=target, result=result, etag=etag)

    def resume(self):
        if self.active_operation or not self.candidate or self.ready() or self.transfer:
            return
        progress = self.s["download"]
        if progress and progress["source"] == "manual" and not self.s["error"]:
            self.download("manual")
        elif self.s["auto"]:
            self.download("auto")

    def download(self, source):
        if self.transfer or self.ready():
            return
        part = self.asset_path.with_suffix(".part")
        size = self.candidate["size_bytes"]
        offset = part.stat().st_size if part.exists() else 0
        if offset >= size:
            part.unlink()
            offset = 0
        progress = {"source": source, "received_bytes": offset, "wait_reason": None}
        self.s.update(download=progress, error=None)
        self.transfer = asyncio.create_task(self.fetch(self.candidate, part, progress))
        self.changed()

    async def fetch(self, target, part, progress):
        size = target["size_bytes"]
        destination = self.asset_path
        retries = 0
        direct = False
        try:
            while True:
                start = part.stat().st_size if part.exists() else 0
                missing = size - start - shutil.disk_usage(self.folder).free
                if missing > 0:
                    self.s["error"] = problem(
                        "STORAGE_LIMIT",
                        "磁盘空间不足，释放空间后可继续。",
                        required_bytes=missing,
                    )
                    break
                try:
                    stream = self.source.chunks(target, start, direct=direct)
                    offset = await anext(stream)
                    progress.update(received_bytes=offset, wait_reason=None)
                    last = 0
                    with part.open("ab" if offset else "wb") as output:
                        async for chunk in stream:
                            if asyncio.current_task() is not self.transfer:
                                return
                            offset += len(chunk)
                            if offset > size:
                                raise ValueError("length")
                            output.write(chunk)
                            progress["received_bytes"] = offset
                            if time.monotonic() - last > 0.6:
                                self.changed()
                                last = time.monotonic()
                        output.flush()
                        os.fsync(output.fileno())
                    if offset != size or part.stat().st_size != size:
                        raise ValueError("length")
                    part.replace(destination)
                    return
                except ProxyInterrupted:
                    # The next attempt uses the prefix already flushed to disk.
                    direct = True
                except (httpx.HTTPError, Limited) as exc:
                    if retries == 4:
                        raise
                    limited = isinstance(exc, Limited)
                    progress["wait_reason"] = "rate_limit" if limited else "network"
                    self.changed()
                    await asyncio.sleep(exc.wait if limited else 3 * 2**retries)
                    retries += 1
                    direct = False
                finally:
                    await stream.aclose()
        except RETRY_ERRORS:
            if self.transfer is asyncio.current_task():
                self.s["error"] = problem(
                    "UPDATE_DOWNLOAD_FAILED", "下载中断，可继续下载。"
                )
        finally:
            if self.transfer is asyncio.current_task():
                self.transfer = None
                if self.s["error"]:
                    progress["wait_reason"] = "retry_required"
                self.changed()

    def notice(self, body, who):
        self.match(body.candidate_id)
        require(self.ready(), "STATE_CONFLICT")
        empty = {"lease_id": None, "expires_at": None}
        if self.s["shown"] == self.candidate["version"]:
            return empty
        if body.action == "claim":
            if self.lease and self.lease[2] > time.time():
                return empty
            key, until = str(uuid4()), time.time() + 15
            self.lease = (key, who.session_id, until)
            return {"lease_id": key, "expires_at": stamp(until)}
        require(
            self.lease
            and self.lease[:2] == (body.lease_id, who.session_id)
            and self.lease[2] > time.time(),
            "STATE_CONFLICT",
        )
        if body.action == "shown":
            self.s["shown"] = self.candidate["version"]
            self.changed()
        self.lease = None
        return empty
