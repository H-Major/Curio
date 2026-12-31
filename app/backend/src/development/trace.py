"""Structured ACP trace normalization, per-step diff/output bounding, and compact summaries."""

from __future__ import annotations

import difflib
import os
import re
import time
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

MAX_STEPS = 200
MAX_READ_OUTPUT = 6 * 1024
MAX_EXEC_OUTPUT = 24 * 1024
MAX_DIFF_TEXT = 24 * 1024
MAX_THOUGHT = 48 * 1024
MAX_SUMMARY_FILES = 30
MAX_NOTICES = 32

KNOWN_KINDS = {
    "read",
    "edit",
    "delete",
    "move",
    "search",
    "execute",
    "fetch",
    "think",
    "background",
    "other",
}
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
VALID_STATUSES = {"pending", "in_progress", *TERMINAL_STATUSES}
VALID_PLAN_STATUSES = {"pending", "in_progress", "completed", "skipped", "failed"}


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def directory_name(cwd: str) -> str:
    return (PureWindowsPath(cwd) if re.match(r"^[a-zA-Z]:[\\/]", cwd) else PurePosixPath(cwd)).name


def relative_path(raw: str | None, cwd: str) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    value = raw.strip()
    if not value:
        return ""
    if not cwd:
        return value
    if re.match(r"^[a-zA-Z]:[\\/]", cwd):
        path = PureWindowsPath(value)
        return path.relative_to(cwd).as_posix() if path.is_relative_to(cwd) else value
    norm_cwd = cwd.rstrip("/") or "/"
    if value == norm_cwd:
        return "."
    prefix = "/" if norm_cwd == "/" else norm_cwd + "/"
    if value.startswith(prefix):
        return value[len(prefix) :] or "."
    return value


def is_cwd_path(raw: str | None, cwd: str) -> bool:
    if not raw or not cwd:
        return False
    if re.match(r"^[a-zA-Z]:[\\/]", cwd):
        return PureWindowsPath(raw) == PureWindowsPath(cwd)
    return raw.rstrip("/") == cwd.rstrip("/")


def normalize_locations(raw_locations: Any, cwd: str, *, drop_cwd: bool = False) -> list[dict[str, Any]]:
    if not isinstance(raw_locations, list):
        return []
    seen: set[tuple[str, int | None]] = set()
    result: list[dict[str, Any]] = []
    for entry in raw_locations:
        if isinstance(entry, str):
            raw_path, line = entry, None
        elif isinstance(entry, dict):
            raw_path = entry.get("path")
            line = entry.get("line") if isinstance(entry.get("line"), int) else None
        else:
            continue
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        if drop_cwd and is_cwd_path(raw_path, cwd):
            continue
        rel = relative_path(raw_path, cwd)
        if not rel or (drop_cwd and rel == "."):
            continue
        key = (rel, line)
        if key in seen:
            continue
        seen.add(key)
        item: dict[str, Any] = {"path": rel}
        if line is not None and line > 0:
            item["line"] = line
        result.append(item)
    return result


def diff_stats(old_text: str | None, new_text: str) -> tuple[int, int]:
    new_norm = normalize_newlines(new_text)
    if old_text is None:
        return len(new_norm.splitlines()), 0
    old_norm = normalize_newlines(old_text)
    if old_norm == new_norm:
        return 0, 0
    old_lines = old_norm.splitlines()
    new_lines = new_norm.splitlines()
    # Avoid expensive sequence matching on giant blobs while still reporting reasonable counts.
    if len(old_lines) + len(new_lines) > 4000:
        delta = len(new_lines) - len(old_lines)
        return (max(delta, 0), max(-delta, 0))
    added = 0
    removed = 0
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            removed += i2 - i1
            added += j2 - j1
    return added, removed


def make_diff_entry(
    path: str,
    old_text: str | None,
    new_text: str,
    cwd: str,
    *,
    additions: int | None = None,
    deletions: int | None = None,
    created: bool | None = None,
    patch: str | None = None,
) -> dict[str, Any]:
    rel = relative_path(path, cwd) or path
    is_created = (old_text is None) if created is None else created
    norm_new = normalize_newlines(new_text)
    norm_old = None if old_text is None else normalize_newlines(old_text)
    if additions is None or deletions is None:
        calc_add, calc_del = diff_stats(norm_old, norm_new)
        additions = calc_add if additions is None else additions
        deletions = calc_del if deletions is None else deletions
    truncated = False
    stored_old = norm_old
    stored_new = norm_new
    stored_patch = normalize_newlines(patch) if patch else None
    if stored_patch and len(stored_patch) > MAX_DIFF_TEXT:
        stored_patch = stored_patch[:MAX_DIFF_TEXT]
        truncated = True
    if not stored_patch:
        if stored_old is not None and len(stored_old) > MAX_DIFF_TEXT:
            stored_old = stored_old[:MAX_DIFF_TEXT]
            truncated = True
        if len(stored_new) > MAX_DIFF_TEXT:
            stored_new = stored_new[:MAX_DIFF_TEXT]
            truncated = True
    entry: dict[str, Any] = {
        "path": rel,
        "additions": max(0, int(additions)),
        "deletions": max(0, int(deletions)),
        "created": is_created,
        "truncated": truncated,
    }
    if stored_patch is not None:
        entry["patch"] = stored_patch
    else:
        entry["old_text"] = stored_old
        entry["new_text"] = stored_new
    return entry


def parse_apply_patch(patch_text: str, cwd: str) -> list[dict[str, Any]]:
    """Parse *** Begin Patch ... *** End Patch blocks into structured diff entries."""
    if not patch_text:
        return []
    lines = normalize_newlines(patch_text).splitlines()
    entries: list[dict[str, Any]] = []
    current_path: str | None = None
    current_mode: str | None = None
    body: list[str] = []

    def flush():
        nonlocal current_path, current_mode, body
        if not current_path or not current_mode:
            body = []
            return
        added = 0
        removed = 0
        rendered: list[str] = []
        for ln in body:
            if ln.startswith("@@"):
                rendered.append(ln)
            elif ln.startswith("+"):
                added += 1
                rendered.append(ln)
            elif ln.startswith("-"):
                removed += 1
                rendered.append(ln)
            elif ln.startswith(" "):
                rendered.append(ln)
            elif current_mode == "add":
                added += 1
                rendered.append("+" + ln)
        entries.append(
            make_diff_entry(
                current_path,
                None if current_mode == "add" else "",
                "",
                cwd,
                additions=added,
                deletions=removed,
                created=(current_mode == "add"),
                patch="\n".join(rendered) if rendered else None,
            )
        )
        current_path = None
        current_mode = None
        body = []

    for line in lines:
        if line.startswith(("*** Begin Patch", "*** End of File")):
            continue
        if line.startswith("*** End Patch"):
            flush()
            break
        if line.startswith("*** Update File: "):
            flush()
            current_path = line[len("*** Update File: ") :].strip()
            current_mode = "update"
        elif line.startswith("*** Add File: "):
            flush()
            current_path = line[len("*** Add File: ") :].strip()
            current_mode = "add"
        elif line.startswith("*** Delete File: "):
            flush()
            current_path = line[len("*** Delete File: ") :].strip()
            current_mode = "delete"
        elif line.startswith("*** Move to: "):
            target = line[len("*** Move to: ") :].strip()
            if target:
                current_path = target
        elif current_path:
            body.append(line)
    flush()
    return entries


def relativize_title(title: str, cwd: str) -> str:
    if not title or not cwd:
        return title
    if re.match(r"^[a-zA-Z]:[\\/]", cwd):
        path = PureWindowsPath(cwd)
        return title.replace(str(path).rstrip("\\") + "\\", "").replace(path.as_posix().rstrip("/") + "/", "")
    norm_cwd = cwd.rstrip("/")
    if not norm_cwd or norm_cwd == "/":
        return title
    return title.replace(norm_cwd + "/", "")


def extract_command(raw_input: Any) -> str | None:
    if not isinstance(raw_input, dict):
        return None
    for key in ("command", "CommandLine", "cmd"):
        value = raw_input.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def strip_shell_wrapper(command: str) -> str:
    """Clean '/bin/bash -lc ...' wrapper for readable display while preserving inner command."""
    m = re.match(
        r"^/(?:usr/)?bin/(?:ba|z|da)?sh\s+-[a-z]*c\s+(['\"])(.*)\1$", command, re.DOTALL
    )
    if m:
        return m.group(2)
    return command


def _content_blocks(blocks: Any, cwd: str) -> tuple[list[str], list[dict[str, Any]]]:
    texts: list[str] = []
    diffs: list[dict[str, Any]] = []
    if not isinstance(blocks, list):
        return texts, diffs
    for block in blocks:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "diff":
            path = str(block.get("path") or "")
            new_text = block.get("newText")
            old_text = block.get("oldText")
            if path and isinstance(new_text, str):
                diffs.append(
                    make_diff_entry(
                        path,
                        old_text if isinstance(old_text, str) else None,
                        new_text,
                        cwd,
                    )
                )
        elif btype == "content":
            inner = block.get("content")
            if isinstance(inner, dict) and isinstance(inner.get("text"), str) and inner["text"]:
                texts.append(normalize_newlines(inner["text"]))
        elif isinstance(block.get("text"), str) and block["text"]:
            texts.append(normalize_newlines(block["text"]))
    return texts, diffs


def _bound_output(existing: str, chunk: str, *, limit: int, append: bool) -> tuple[str, bool]:
    norm = normalize_newlines(chunk)
    combined = (existing + norm) if append else norm
    if len(combined) <= limit:
        return combined, False
    # For executions keep the tail (most recent errors/lines); for reads keep head.
    if limit == MAX_EXEC_OUTPUT:
        return combined[-limit:], True
    return combined[:limit], True


def normalize_plan_entries(entries: Any) -> list[dict[str, Any]]:
    if not isinstance(entries, list):
        return []
    result: list[dict[str, Any]] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        text = item.get("content") or item.get("title")
        if not isinstance(text, str) or not text.strip():
            continue
        raw_status = str(item.get("status") or "pending").lower()
        status = "completed" if raw_status == "done" else raw_status
        if status not in VALID_PLAN_STATUSES:
            status = "pending"
        priority = item.get("priority")
        row: dict[str, Any] = {"content": text.strip(), "status": status}
        if priority in ("high", "medium", "low"):
            row["priority"] = priority
        result.append(row)
    return result


class TraceCollector:
    """In-memory structured trace state for one development run."""

    def __init__(self, *, cwd: str = "", harness: str = "", adapter: Any = None):
        self.cwd = cwd
        self.adapter = adapter
        self.started = time.monotonic()
        self.duration_ms: int | None = None
        self.meta: dict[str, Any] = {
            "harness": harness or "",
            "path": cwd or "",
            "directory": directory_name(cwd) if cwd else "",
            "model": None,
            "duration_ms": None,
        }
        self.steps: list[dict[str, Any]] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        self._hidden: set[str] = set()
        self.plan: list[dict[str, Any]] = []
        self.thought: str = ""
        self.thought_truncated: bool = False
        self.notices: list[dict[str, Any]] = []
        self.version: int = 0

    def _bump(self) -> None:
        self.version += 1

    def configure(self, *, harness: str | None = None, cwd: str | None = None, adapter: Any = None) -> None:
        changed = False
        if harness and self.meta["harness"] != harness:
            self.meta["harness"] = harness
            changed = True
        if cwd and self.cwd != cwd:
            self.cwd = cwd
            self.meta["path"] = cwd
            self.meta["directory"] = directory_name(cwd) or os.path.basename(cwd.rstrip("/")) or cwd
            changed = True
        if adapter is not None:
            self.adapter = adapter
        if changed:
            self._bump()

    def set_model(self, model: str | None) -> bool:
        if not model or self.meta.get("model") == model:
            return False
        self.meta["model"] = str(model)
        self._bump()
        return True

    def add_notice(self, text: str, *, level: str = "info", code: str | None = None, key: str | None = None) -> None:
        clean = normalize_newlines(text).strip()
        if not clean:
            return
        if key:
            for existing in self.notices:
                if existing["id"] == key:
                    if existing["text"] == clean and existing["level"] == level and existing.get("code") == code:
                        return
                    existing.update(text=clean, level=level, code=code)
                    self._bump()
                    return
        entry = {
            "id": key or f"n{len(self.notices) + 1}",
            "level": level if level in ("info", "warning", "error") else "info",
            "code": code,
            "text": clean,
        }
        self.notices.append(entry)
        if len(self.notices) > MAX_NOTICES:
            self.notices = self.notices[-MAX_NOTICES:]
        self._bump()

    def add_background(self, command: str) -> None:
        clean = command.strip()
        if not clean:
            return
        step_id = f"bg-{len(self.steps) + 1}"
        step = {
            "id": step_id,
            "kind": "background",
            "tool": "start_background",
            "title": clean,
            "subtitle": "已转交 Curio 后台终端",
            "status": "completed",
            "locations": [],
            "exit_code": None,
            "is_daemon": True,
            "diffs": [],
            "additions": 0,
            "deletions": 0,
            "output": "",
            "output_truncated": False,
            "command": clean,
            "started_at_ms": self._elapsed_ms(),
            "duration_ms": 0,
            "seq": self.version + 1,
        }
        self._store_step(step)
        self._bump()

    def observe_thought(self, text: str) -> None:
        if not text:
            return
        norm = normalize_newlines(text)
        if not self.thought and not norm.strip():
            return
        if len(self.thought) >= MAX_THOUGHT:
            if not self.thought_truncated:
                self.thought_truncated = True
                self._bump()
            return
        remaining = MAX_THOUGHT - len(self.thought)
        if len(norm) > remaining:
            self.thought += norm[:remaining]
            self.thought_truncated = True
        else:
            self.thought += norm
        self._bump()

    def set_plan(self, entries: Any) -> None:
        normalized = normalize_plan_entries(entries)
        if normalized == self.plan:
            return
        self.plan = normalized
        self._bump()

    def observe_update(self, update: dict[str, Any]) -> None:
        kind = update.get("sessionUpdate")
        if kind == "agent_thought_chunk":
            content = update.get("content")
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                self.observe_thought(content["text"])
            return
        if kind in ("plan", "plan_update"):
            if isinstance(update.get("entries"), list):
                self.set_plan(update["entries"])
            return
        if kind in ("tool_call", "tool_call_update"):
            self._observe_tool(update)
            return
        if self.adapter and hasattr(self.adapter, "observe_custom"):
            patch = self.adapter.observe_custom(update, self.cwd)
            if isinstance(patch, dict):
                self._apply_custom_patch(patch)

    def _apply_custom_patch(self, patch: dict[str, Any]) -> None:
        if "plan" in patch:
            self.set_plan(patch["plan"])
        for key in patch.get("resolved", ()):
            self.clear_notice(key)
        if notice := patch.get("notice"):
            self.add_notice(
                notice["text"],
                level=notice.get("level", "info"),
                code=notice.get("code"),
                key=notice.get("key"),
            )

    def clear_notice(self, key):
        for notice in list(self.notices):
            if notice["id"] == key:
                self.notices.remove(notice)
                self._bump()

    def _elapsed_ms(self) -> int:
        return max(0, int((time.monotonic() - self.started) * 1000))

    def _store_step(self, step: dict[str, Any]) -> None:
        self._by_id[step["id"]] = step
        self.steps.append(step)
        if len(self.steps) > MAX_STEPS:
            # An early command can remain active while many short reads finish.
            # Keep its state and metadata until its exit update can merge.
            for index, prior in enumerate(self.steps[:-1]):
                if prior["status"] in TERMINAL_STATUSES:
                    del self.steps[index]
                    self._by_id.pop(prior["id"], None)
                    break

    def _observe_tool(self, update: dict[str, Any]) -> None:
        cid = update.get("toolCallId")
        if not isinstance(cid, str) or not cid:
            return
        existing = self._by_id.get(cid)
        previous = existing.copy() if existing else None
        patch: dict[str, Any] = {}
        if self.adapter and hasattr(self.adapter, "normalize_tool"):
            custom = self.adapter.normalize_tool(update, existing, self.cwd)
            if isinstance(custom, dict):
                patch = custom
        if "plan" in patch:
            self.set_plan(patch["plan"])
        if patch.get("hide_tool"):
            self._hidden.add(cid)
            if existing is not None:
                self.steps = [s for s in self.steps if s["id"] != cid]
                self._by_id.pop(cid, None)
                self._bump()
            return
        if cid in self._hidden:
            return

        if existing is None:
            raw_kind = patch.get("kind") or update.get("kind") or "other"
            step_kind = raw_kind if raw_kind in KNOWN_KINDS else "other"
            tool_name = str(patch.get("tool") or update.get("name") or update.get("title") or "")
            raw_title = patch.get("title") or update.get("title") or tool_name or "工具调用"
            title = relativize_title(str(raw_title), self.cwd)
            raw_status = patch.get("status") or update.get("status") or "in_progress"
            status = raw_status if raw_status in VALID_STATUSES else "in_progress"
            step: dict[str, Any] = {
                "id": cid,
                "kind": step_kind,
                "tool": tool_name,
                "title": title,
                "subtitle": patch.get("subtitle"),
                "status": status,
                "locations": [],
                "exit_code": None,
                "is_daemon": bool(patch.get("is_daemon", False)),
                "diffs": [],
                "additions": 0,
                "deletions": 0,
                "output": "",
                "output_truncated": False,
                "command": None,
                "started_at_ms": self._elapsed_ms(),
                "duration_ms": None,
                "seq": self.version + 1,
            }
            self._store_step(step)
        else:
            step = existing
            if patch.get("kind") in KNOWN_KINDS:
                step["kind"] = patch["kind"]
            elif update.get("kind") in KNOWN_KINDS and step["kind"] == "other":
                step["kind"] = update["kind"]
            if patch.get("tool"):
                step["tool"] = str(patch["tool"])
            elif update.get("name") and not step["tool"]:
                step["tool"] = str(update["name"])
            if patch.get("title"):
                step["title"] = relativize_title(str(patch["title"]), self.cwd)
            elif update.get("title"):
                cand = relativize_title(str(update["title"]), self.cwd)
                if cand and (not step["title"] or step["title"] == step["tool"]):
                    step["title"] = cand
            if patch.get("subtitle") is not None:
                step["subtitle"] = patch["subtitle"]
            if patch.get("is_daemon"):
                step["is_daemon"] = True

        # Command extraction (prefer adapter override, else rawInput).
        cmd = patch.get("command") or extract_command(update.get("rawInput"))
        if isinstance(cmd, str) and cmd.strip():
            step["command"] = strip_shell_wrapper(cmd.strip())

        # Locations: preserve prior locations if update omits them.
        if "locations" in patch:
            locs = normalize_locations(
                patch["locations"], self.cwd, drop_cwd=(step["kind"] == "execute")
            )
            if locs:
                step["locations"] = locs
        elif update.get("locations"):
            locs = normalize_locations(
                update["locations"], self.cwd, drop_cwd=(step["kind"] == "execute")
            )
            if locs:
                step["locations"] = locs

        # Standard content extraction.
        texts, std_diffs = _content_blocks(update.get("content"), self.cwd)

        # Diffs: prefer standard ACP diffs unless adapter supplies richer/fallback diffs.
        new_diffs = patch.get("diffs") if "diffs" in patch else std_diffs
        if new_diffs:
            step["diffs"] = new_diffs
            step["additions"] = sum(d.get("additions", 0) for d in new_diffs)
            step["deletions"] = sum(d.get("deletions", 0) for d in new_diffs)
            if not step["locations"]:
                step["locations"] = [{"path": d["path"]} for d in new_diffs if d.get("path")]

        # Output handling: adapter delta/replace takes precedence; fallback to standard content texts.
        limit = MAX_EXEC_OUTPUT if step["kind"] in ("execute", "background") else MAX_READ_OUTPUT
        if isinstance(patch.get("output_delta"), str) and patch["output_delta"]:
            step["output"], trunc = _bound_output(
                step["output"], patch["output_delta"], limit=limit, append=True
            )
            step["output_truncated"] = step["output_truncated"] or trunc
        elif isinstance(patch.get("output_replace"), str):
            step["output"], trunc = _bound_output(
                "", patch["output_replace"], limit=limit, append=False
            )
            step["output_truncated"] = trunc
        elif texts and not patch.get("suppress_content_output"):
            joined = "\n".join(texts)
            step["output"], trunc = _bound_output("", joined, limit=limit, append=False)
            step["output_truncated"] = trunc

        # Exit code and status (non-zero exit forces failed status!).
        if "exit_code" in patch and patch["exit_code"] is not None:
            step["exit_code"] = int(patch["exit_code"])
        else:
            raw_out = update.get("rawOutput")
            if isinstance(raw_out, dict) and isinstance(raw_out.get("exit_code"), int):
                step["exit_code"] = raw_out["exit_code"]

        next_status = patch.get("status") or update.get("status")
        if next_status in VALID_STATUSES and (
            step["status"] not in TERMINAL_STATUSES or next_status == "failed"
        ):
            step["status"] = next_status
        if step["exit_code"] is not None and step["exit_code"] != 0 and step["status"] == "completed":
            step["status"] = "failed"
        if step["status"] in TERMINAL_STATUSES and step["duration_ms"] is None:
            step["duration_ms"] = max(0, self._elapsed_ms() - step["started_at_ms"])

        # Improve generic titles like "read" / "edit" when a location is known.
        if step["locations"] and step["title"] in (step["tool"], "read", "edit", "write", "read_file", "edit_file", "write_file"):
            step["title"] = step["locations"][0]["path"]

        if previous == step:
            return
        step["seq"] = self.version + 1
        self._bump()

    def finish(self) -> None:
        if self.duration_ms is None:
            self.duration_ms = self._elapsed_ms()
            for step in self.steps:
                if step["status"] not in TERMINAL_STATUSES:
                    step["status"] = "unconfirmed"
                    step["duration_ms"] = max(
                        0, self.duration_ms - step["started_at_ms"]
                    )
            self.notices = [n for n in self.notices if n.get("code") != "DELIVERY_WAIT"]
            self.meta["duration_ms"] = self.duration_ms
            self._bump()

    def summary(self, *, active: bool = False) -> dict[str, Any]:
        counts = {"read": 0, "edit": 0, "execute": 0, "other": 0}
        completed = failed = running = 0
        files_map: dict[str, dict[str, Any]] = {}
        active_label: str | None = None

        for step in self.steps:
            k = step["kind"]
            if k in ("read", "search", "fetch"):
                counts["read"] += 1
            elif k in ("edit", "delete", "move"):
                counts["edit"] += 1
            elif k in ("execute", "background"):
                counts["execute"] += 1
            else:
                counts["other"] += 1

            st = step["status"]
            if st == "completed":
                completed += 1
            elif st == "failed":
                failed += 1
            elif st in ("pending", "in_progress"):
                running += 1
                active_label = _step_live_label(step)

            # ACP can send a proposed diff before asking permission. A rejected
            # or cancelled operation must not appear among applied edits.
            if st != "completed":
                continue
            if step["diffs"]:
                for d in step["diffs"]:
                    p = d.get("path")
                    if not p:
                        continue
                    slot = files_map.setdefault(
                        p, {"path": p, "additions": 0, "deletions": 0, "created": bool(d.get("created"))}
                    )
                    slot["additions"] += int(d.get("additions", 0))
                    slot["deletions"] += int(d.get("deletions", 0))
            elif k in ("edit", "delete", "move") and step["locations"]:
                for loc in step["locations"]:
                    p = loc.get("path")
                    if p and p not in files_map:
                        files_map[p] = {"path": p, "additions": 0, "deletions": 0, "created": False}

        files = list(files_map.values())[:MAX_SUMMARY_FILES]
        additions = sum(f["additions"] for f in files)
        deletions = sum(f["deletions"] for f in files)
        if active and not active_label:
            if self.plan:
                current = next((p for p in self.plan if p["status"] == "in_progress"), None)
                if current:
                    active_label = current["content"]
            if not active_label and self.thought:
                active_label = "正在思考…"

        return {
            "harness": self.meta["harness"] or None,
            "directory": self.meta["directory"] or None,
            "model": self.meta["model"],
            "duration_ms": self.duration_ms if self.duration_ms is not None else (self._elapsed_ms() if active else None),
            "total_steps": len(self.steps),
            "completed_steps": completed,
            "failed_steps": failed,
            "running_steps": running,
            "read_count": counts["read"],
            "edit_count": counts["edit"],
            "execute_count": counts["execute"],
            "other_count": counts["other"],
            "additions": additions,
            "deletions": deletions,
            "files": files,
            "has_thought": bool(self.thought),
            "plan_total": len(self.plan),
            "plan_completed": sum(1 for p in self.plan if p["status"] == "completed"),
            "active_label": active_label if active else None,
        }

    def persistent_summary(self) -> dict[str, Any]:
        """Compact summary persisted in requests.execution_json (no raw stdout/file contents)."""
        data = self.summary(active=False)
        data.pop("active_label", None)
        return data

    def snapshot(self, *, active: bool = False) -> dict[str, Any]:
        return {
            "meta": dict(self.meta),
            "summary": self.summary(active=active),
            "steps": [dict(step) for step in self.steps],
            "plan": list(self.plan),
            "thought": self.thought,
            "thought_truncated": self.thought_truncated,
            "notices": list(self.notices),
            "expired": False,
        }


def _step_live_label(step: dict[str, Any]) -> str:
    title = step.get("title") or ""
    verb = {
        "read": "正在读取",
        "search": "正在搜索",
        "fetch": "正在获取",
        "edit": "正在修改",
        "delete": "正在删除",
        "move": "正在移动",
        "execute": "正在运行",
        "background": "后台运行",
        "think": "正在思考",
    }.get(step.get("kind", "other"), "正在执行")
    if step.get("status") == "pending":
        return f"等待确认 · {title}" if title else "等待确认"
    return f"{verb} {title}" if title else verb


def expired_snapshot(saved_dev: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct a structured read-only snapshot after runtime restart or ring eviction."""
    path = saved_dev.get("path") or ""
    persisted_raw = saved_dev.get("summary")
    persisted: dict[str, Any] = persisted_raw if isinstance(persisted_raw, dict) else {}
    directory = directory_name(path) if path else str(persisted.get("directory") or "")
    model = persisted.get("model") or saved_dev.get("native_model")
    harness = str(persisted.get("harness") or "")
    duration_ms = persisted.get("duration_ms")
    meta = {
        "harness": harness,
        "path": path,
        "directory": directory,
        "model": model,
        "duration_ms": duration_ms,
    }
    files_raw = persisted.get("files")
    files: list[Any] = files_raw if isinstance(files_raw, list) else []
    summary = {
        "harness": harness or None,
        "directory": directory or None,
        "model": model,
        "duration_ms": duration_ms,
        "total_steps": int(persisted.get("total_steps", 0)),
        "completed_steps": int(persisted.get("completed_steps", 0)),
        "failed_steps": int(persisted.get("failed_steps", 0)),
        "running_steps": 0,
        "read_count": int(persisted.get("read_count", 0)),
        "edit_count": int(persisted.get("edit_count", 0)),
        "execute_count": int(persisted.get("execute_count", 0)),
        "other_count": int(persisted.get("other_count", 0)),
        "additions": int(persisted.get("additions", 0)),
        "deletions": int(persisted.get("deletions", 0)),
        "files": files[:MAX_SUMMARY_FILES],
        "has_thought": bool(persisted.get("has_thought", False)),
        "plan_total": int(persisted.get("plan_total", 0)),
        "plan_completed": int(persisted.get("plan_completed", 0)),
        "active_label": None,
    }
    return {
        "meta": meta,
        "summary": summary,
        "steps": [],
        "plan": [],
        "thought": "",
        "thought_truncated": False,
        "notices": [],
        "expired": True,
    }
