"""Codex indexes the original .jsonl path even after compressing a rollout."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from codex_programs.paths import host_codex_home, local_path

from ..local_sessions import Session, Turn, json_lines, local_file, matches, timestamp
from ..project_files import rows


def _text(value) -> str:
    return value if isinstance(value, str) and value.strip() else ""


def _content(item) -> str:
    parts = item.get("content")
    if not isinstance(parts, list):
        return _text(parts)
    return "\n".join(
        text
        for part in parts
        if isinstance(part, dict)
        and part.get("type") in ("text", "Text", "output_text", "input_text")
        and (text := _text(part.get("text")))
    )


@dataclass
class _Pending:
    questions: list[str] = field(default_factory=list)
    created: float = 0
    answer: str = ""
    completed: float = 0
    model: str | None = None

    def finish(self, turns: list[Turn]):
        if self.questions and self.answer:
            turns.append(
                Turn(
                    "\n\n".join(self.questions),
                    self.answer,
                    self.created,
                    self.completed,
                    self.model,
                )
            )


def _read(root: Path, path: Path, native_id: str, directory: Path):
    # Rollbacks can remove previously completed turns. Resolve them before publishing.
    turns: list[Turn] = []
    pending = _Pending()
    for row in json_lines(local_file(root, path)):
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        kind = row.get("type")
        if kind == "session_meta":
            if payload.get("id", native_id) != native_id or not matches(
                payload.get("cwd", str(directory)), directory
            ):
                raise ValueError("Codex rollout changed")
            continue
        if kind == "turn_context":
            pending.model = _text(payload.get("model")) or pending.model
            continue
        event = payload.get("type")
        when = timestamp(row.get("timestamp"))
        if kind == "response_item":
            # The user role here also includes instructions and environment context.
            # Only explicit UI events below can establish a user question.
            if (
                event == "message"
                and payload.get("role") == "assistant"
                and payload.get("phase") == "final_answer"
            ):
                pending.answer = _content(payload) or pending.answer
                pending.completed = when
            continue
        if kind != "event_msg":
            continue
        if event in (
            "task_started",
            "turn_started",
            "turn_aborted",
            "thread_rolled_back",
        ):
            if event == "thread_rolled_back":
                removed = payload.get("num_turns")
                if isinstance(removed, int) and removed > 0:
                    del turns[-removed:]
            pending = _Pending()
        elif event in ("task_complete", "turn_complete"):
            pending.answer = _text(payload.get("last_agent_message")) or pending.answer
            pending.completed = (
                timestamp(payload.get("completed_at")) or when or pending.completed
            )
            pending.finish(turns)
            pending = _Pending()
        else:
            item = payload.get("item") if event == "item_completed" else payload
            if not isinstance(item, dict):
                continue
            typ = item.get("type")
            if typ in ("UserMessage", "user_message"):
                question = _text(item.get("message")) or _content(item)
                if question:
                    if not pending.questions:
                        pending.created = when
                    if not pending.questions or pending.questions[-1] != question:
                        pending.questions.append(question)
            elif typ in ("AgentMessage", "agent_message") and item.get("phase") in (
                None,
                "final_answer",
            ):
                pending.answer = (
                    _text(item.get("message")) or _content(item) or pending.answer
                )
                pending.completed = when
    return turns


def _rollout(root: Path, raw: str):
    path = Path(raw)
    if not path.is_absolute():
        path = root.parent / path
    if path.suffix not in (".jsonl", ".zst", ".zstd"):
        return None
    for candidate in (path, Path(str(path) + ".zst")):
        try:
            return local_file(root, candidate)
        except (ValueError, OSError, RuntimeError):
            pass
    return None


def sessions(directory: Path) -> Iterable[Session]:
    home = local_path(host_codex_home())
    db = home / "state_5.sqlite"
    cols = {row[1] for row in rows(db, "pragma table_info(threads)")}
    if not {"id", "cwd", "rollout_path"} <= cols:
        return
    optional = ("name", "title", "updated_at_ms", "updated_at", "model")
    fields = ",".join(col if col in cols else "NULL" for col in optional)
    filters = ["1"]
    if "archived" in cols:
        filters.append("archived=0")
    if "source" in cols:
        filters.append("source in ('cli','vscode','appServer','app_server','desktop')")
    if "thread_source" in cols:
        filters.append("coalesce(thread_source,'user') in ('user','tui_side_chat')")
    if "agent_role" in cols:
        filters.append("agent_role IS NULL")
    query = f"select id,cwd,rollout_path,{fields} from threads where " + " and ".join(
        filters
    )
    counts = dict(
        rows(
            home / "thread_history_1.sqlite",
            """select thread_id, count(*) from thread_turns
           where status='completed' and first_user_item_id is not null
             and final_agent_item_id is not null group by thread_id""",
        )
    )
    root = home / "sessions"
    for native_id, cwd, raw, name, title, updated_ms, updated, model in rows(db, query):
        if not _text(native_id) or not _text(raw) or not matches(cwd, directory):
            continue
        path = _rollout(root, raw)
        if path:
            yield Session(
                native_id,
                _text(name) or _text(title),
                timestamp(updated_ms) or timestamp(updated),
                _text(model) or None,
                counts.get(native_id),
                partial(_read, root, path, native_id, directory),
            )
