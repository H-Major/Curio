"""Question defaults in the owning library, independent of account defaults."""

import json

from chat_groups import GROUPS

PREFIX = "question_choices:"


def read(d, pid):
    raw = d.value("SELECT value_json FROM settings WHERE key=?", PREFIX + pid)
    return json.loads(raw) if raw else {}


def attach(d, projects):
    if not projects:
        return
    rows = d.execute(
        """SELECT key,value_json FROM settings
        WHERE key IN (SELECT ? || value FROM json_each(?))""",
        PREFIX,
        json.dumps([project["id"] for project in projects]),
    )
    by_key = dict(rows.all())
    for project in projects:
        if raw := by_key.get(PREFIX + project["id"]):
            saved = json.loads(raw)
            project["question_choices"] = {
                "last_harness_id": saved["last_harness_id"],
                "by_harness": saved["by_harness"],
            }


def remember(d, tree, harness, choice, admitted):
    pid = d.value("SELECT project_id FROM trees WHERE id=?", tree)
    remember_project(d, pid, harness, choice, admitted)


def remember_project(d, pid, harness, choice, admitted):
    if pid in GROUPS:
        return
    saved = read(d, pid)
    # Child preparation can finish out of order, even for the same Harness.
    times = saved.setdefault("admitted_at", {})
    if times.get(harness, "") >= admitted:
        return
    times[harness] = admitted
    last = max(times, key=times.get)
    choices = saved.setdefault("by_harness", {})
    changed = saved.get("last_harness_id") != last or choices.get(harness) != choice
    saved["last_harness_id"] = last
    if choice:
        choices[harness] = choice
    d.execute(
        """INSERT INTO settings(key,value_json) VALUES (?,?)
        ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json""",
        PREFIX + pid,
        json.dumps(saved),
    )
    if changed:
        d.catalog_changed([pid])
