"""Project-directory references live in the same transaction as the project."""

import json
from pathlib import Path

from pydantic import Field

from contracts import Contract
from db import current_principal, require, uid

from . import host

PREFIX = "development:"
DEFAULT = "@native"


def is_native(model):
    return model == DEFAULT or (
        isinstance(model, str) and model.startswith(DEFAULT + "/")
    )


class Binding(Contract):
    id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    identity: str = Field(min_length=1)
    environment: str

    def public(self):
        return self.model_dump(exclude={"identity"})


def admin():
    who = current_principal.get()
    require(who and who.role == "admin", "PERMISSION_DENIED", 403)
    return who


async def resolve(path):
    admin()
    require(path and Path(path).is_absolute(), "INVALID_PATH", 422)
    info = await host.call("resolve", path=path)
    return Binding(id=uid(), **info)


def read(d, project_id) -> Binding | None:
    raw = d.value("SELECT value_json FROM settings WHERE key=?", PREFIX + project_id)
    return Binding.model_validate_json(raw) if raw else None


def save(d, project_id, binding):
    admin()
    d.execute("DELETE FROM settings WHERE key=?", PREFIX + project_id)
    if binding:
        d.insert(
            "settings", key=PREFIX + project_id, value_json=binding.model_dump_json()
        )
    d.catalog_changed([project_id])


def entries(d):
    for key, raw in d.execute(
        "SELECT key,value_json FROM settings JOIN projects ON key=? || projects.id",
        PREFIX,
    ):
        yield key, Binding.model_validate_json(raw)


def restore_entries(d):
    """Preserve declarative metadata only. Never start programs on restore."""
    return {key: binding.model_dump_json() for key, binding in entries(d)}


def check(d, project_id, expected):
    binding = read(d, project_id)
    if binding or expected is not None:
        admin()
        require(binding and expected == binding.id, "DIRECTORY_CHANGED")
    return binding


def snapshot(d, node, data, operation, item):
    """Pin work to the admitted target. Moving a tree never retargets an old command."""
    pid = d.value("SELECT project_id FROM trees WHERE id=?", node["tree_id"])
    if data.get("_mail") or data.get("_queue"):
        from workspaces.tasks import current_ticket

        ticket = current_ticket.get()
        require(ticket and ticket.grant.user_id == d.owner_id, "PERMISSION_DENIED", 403)
        assert ticket is not None
        binding = read(d, pid)
        require(
            (binding.id if binding else None) == data.get("development_id")
            and (not binding or ticket.grant.role == "admin"),
            "DIRECTORY_CHANGED",
        )
    else:
        binding = check(d, pid, data.get("development_id"))
    replay = operation in {"retry", "regenerate"}
    old = None
    if replay or (binding and operation == "questions" and node["active_tip_id"]):
        run = operation == "retry"
        version = data.get("answer_version_id") if replay else node["active_tip_id"]
        record = d.value(
            """SELECT q.execution_json FROM requests q JOIN runs r ON r.id=q.result_id
            WHERE r.id=?"""
            if run
            else """SELECT q.execution_json FROM requests q JOIN runs r ON r.id=q.result_id
            WHERE r.planned_id=?""",
            item if run else version,
        )
        old = json.loads(record or "{}").get("development")
    if replay:
        require((old and old["id"]) == (binding and binding.id), "DIRECTORY_CHANGED")
    if not binding:
        return None
    target = dict(binding.model_dump(), project_id=pid)
    if old and old["id"] == binding.id and old.get("native_model"):
        target["native_model"] = old["native_model"]
    return target


def remember_model(d, run):
    """Persist ACP-acknowledged model and lightweight run summary for history/retries."""
    name = run.get("development_model")
    summary = run.get("development_summary")
    if not name and not summary:
        return
    row = d.one("SELECT id,execution_json FROM requests WHERE result_id=?", run["id"])
    if not row:
        return
    snapshot = json.loads(row["execution_json"])
    if not isinstance(snapshot.get("development"), dict):
        if summary:
            snapshot["timeline_summary"] = summary
            d.update(
                "requests",
                row["id"],
                execution_json=json.dumps(snapshot, ensure_ascii=False),
            )
        return
    if name:
        snapshot["development"]["native_model"] = name
    if summary:
        snapshot["development"]["summary"] = summary
    d.update(
        "requests",
        row["id"],
        execution_json=json.dumps(snapshot, ensure_ascii=False),
    )
