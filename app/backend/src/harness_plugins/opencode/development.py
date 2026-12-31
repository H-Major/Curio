"""OpenCode loads its normal configuration and project customizations."""

import json
from pathlib import Path


def manual_permissions(plan):
    from opencode.local_providers import has_permission_overrides

    if (
        plan.approval_mode != "manual"
        or plan.delegated
        or has_permission_overrides(plan.env)
    ):
        return
    # OpenCode's build agent normally writes without asking. OPENCODE_CONFIG
    # loads before the project's own rules. Inline rules would override its denies.
    rules = [
        {"action": tool, "resource": "*", "effect": "ask"}
        for tool in ("write", "edit", "apply_patch", "shell")
    ]
    plan.env["OPENCODE_CONFIG"] = plan.write("approval.json", {"permissions": rules})


def prepare(plan):
    from opencode.client import prompt_error

    from .delivery import Jobs
    from .fork import before

    plan.prompt_error = prompt_error
    plan.delivery = Jobs(plan)
    plan.trace_adapter = OpenCodeTraceAdapter()
    plan.fork_before = before
    plan.command += ["acp"]
    if not plan.binding:
        manual_permissions(plan)
        data = Path(plan.env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        config = Path(plan.env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        plan.identity_files = [
            data / "opencode/auth.json",
            config / "opencode/opencode.json",
        ]
        return
    from isolation.opencode.runtime import effort_entry
    from opencode.efforts import model_overlay

    item, model = plan.binding.item, plan.binding.native
    entry = effort_entry(item, model)
    plan.model = entry["native_id"]
    provider, _, name = plan.model.partition("/")
    cfg: dict = {"model": plan.model}
    chat = getattr(plan, "chat", None)
    personal = {}
    if inline := plan.env.get("OPENCODE_CONFIG_CONTENT"):
        try:
            parsed = json.loads(inline)
            if isinstance(parsed, dict):
                personal = parsed
        except (ValueError, RecursionError):
            pass
    for field in ("permission", "permissions", "policies"):
        if field in personal:
            cfg[field] = personal[field]
    if chat:
        from harness_plugins.agent import ChatMode
        from opencode.local_providers import default_agent

        selected = default_agent(plan.env)
        # The normal file-based profile remains in place. Preserve explicitly
        # configured extensions as well, without inheriting provider credentials.
        if isinstance(personal.get("default_agent"), str):
            selected = personal["default_agent"]
        for field in ("plugin", "plugins", "mcp", "skills", "instructions"):
            if field in personal:
                cfg[field] = personal[field]
        if selected:
            cfg["default_agent"] = selected
            plan.chat_mode = ChatMode(catalog="build", expected=selected)
        cfg.update(
            websearch={"provider": "exa"} if plan.chat.search else False,
            agents={"title": {"disabled": True}},
            share="disabled",
            update="disable",
            warming=False,
        )
    settings = {}
    if item.purpose == "api_key" and not chat:
        settings["apiKey"] = plan.secret["key"]
    record: dict = {}
    if item.base_url:
        settings["baseURL"] = item.base_url
        record.update(
            name=item.alias,
            package="@opencode/ai/providers/openai-compatible",
            models={
                name: {
                    "name": name,
                    "type": "chat",
                    "capabilities": {
                        "input": ["text"],
                        "output": ["text"],
                        "tools": True,
                    },
                }
            },
        )
    override = item.effort_overrides.get(model.id, item.effort_overrides.get(plan.model))
    profile = {
        "base_url": item.base_url,
        "imported_efforts": item.imported_efforts,
        "effort_overrides": {plan.model: override},
    }
    if not item.base_url and not override and entry["effort_source"] == "fallback":
        # Keep the running provider's native options for a provisional directory.
        entry = None
    if overlay := model_overlay(profile, plan.model, entry):
        record.setdefault("models", {}).setdefault(name, {}).update(overlay)
    if settings:
        record["settings"] = settings
    if record:
        cfg["providers"] = {provider: record}
    if chat:
        from .checkpoint import Checkpoint

        plan.checkpoint = Checkpoint(plan)
        plan.env.pop("OPENCODE_AUTH_CONTENT", None)
        plan.env["OPENCODE_DISABLE_AUTOUPDATE"] = "1"
        if not getattr(chat, "owner_native", False):
            plan.env["OPENCODE_DISABLE_PROJECT_CONFIG"] = "1"
            plan.env["OPENCODE_CONFIG_PROJECT_DISABLE"] = "1"
        plan.env["XDG_DATA_HOME"] = str(plan.root)
    if chat and item.base_url:
        from .personal_endpoint import connect

        plan.endpoint = connect
    elif item.purpose != "anonymous":
        plan.env["XDG_DATA_HOME"] = str(plan.root)
        plan.write("opencode/auth.json", {provider: plan.secret})
    plan.env["OPENCODE_CONFIG_CONTENT"] = json.dumps(cfg)
    manual_permissions(plan)


class OpenCodeTraceAdapter:
    """Normalize OpenCode metadata exit codes, edit stats, write previews, and search counts."""

    def __init__(self):
        self._inputs: dict[str, dict] = {}
        self._tools: dict[str, str] = {}

    def normalize_tool(self, update, existing, cwd):
        from development.trace import make_diff_entry, normalize_newlines, relative_path

        cid = update.get("toolCallId") or ""
        patch = {}
        raw_input = update.get("rawInput")
        if isinstance(raw_input, dict) and raw_input and cid:
            self._inputs[cid] = {**self._inputs.get(cid, {}), **raw_input}
        raw_input = self._inputs.get(cid, raw_input if isinstance(raw_input, dict) else {})

        name = update.get("name") or self._tools.get(cid) or (existing.get("tool") if existing else "") or ""
        if name and cid:
            self._tools[cid] = name
        raw_output = update.get("rawOutput")
        output_dict: dict = raw_output if isinstance(raw_output, dict) else {}
        raw_meta = output_dict.get("metadata")
        meta: dict = raw_meta if isinstance(raw_meta, dict) else {}

        if isinstance(meta.get("exit"), int):
            patch["exit_code"] = meta["exit"]
            if meta["exit"] != 0 and update.get("status") in (None, "completed"):
                patch["status"] = "failed"

        if name in ("glob", "grep"):
            pattern = raw_input.get("pattern")
            if isinstance(pattern, str) and pattern.strip():
                patch["title"] = pattern.strip()
            if isinstance(meta.get("count"), int):
                patch["subtitle"] = f"{meta['count']} 个文件"
            elif isinstance(meta.get("matches"), int):
                patch["subtitle"] = f"{meta['matches']} 处匹配"
        elif name in ("read", "edit", "write"):
            path = raw_input.get("path")
            if isinstance(path, str) and path.strip():
                rel = relative_path(path, cwd)
                patch["title"] = rel
                patch["locations"] = [{"path": path}]
        elif name == "shell":
            cmd = raw_input.get("command")
            if isinstance(cmd, str) and cmd.strip():
                patch["command"] = cmd.strip()
                patch["title"] = cmd.strip()
            if meta.get("status") == "running" and (meta.get("shellID") or meta.get("jobID")):
                patch["subtitle"] = "后台任务已提交"
            if isinstance(meta.get("exit"), int) and isinstance(update.get("content"), list):
                cleaned_blocks = [
                    normalize_newlines(b["content"]["text"])
                    for b in update["content"]
                    if isinstance(b, dict)
                    and b.get("type") == "content"
                    and isinstance(b.get("content"), dict)
                    and isinstance(b["content"].get("text"), str)
                    and b["content"]["text"].strip() != f"Exit code: {meta['exit']}"
                ]
                if cleaned_blocks:
                    patch["output_replace"] = "\n".join(cleaned_blocks)
                    patch["suppress_content_output"] = True

        # Prefer precomputed OpenCode diff stats when files metadata is supplied.
        files = meta.get("files")
        if isinstance(files, list) and files:
            content_diffs = {
                relative_path(b.get("path"), cwd): b
                for b in (update.get("content") or ())
                if isinstance(b, dict) and b.get("type") == "diff" and b.get("path")
            }
            diffs = []
            for item in files:
                if not isinstance(item, dict) or not item.get("file"):
                    continue
                rel = relative_path(str(item["file"]), cwd)
                block = content_diffs.get(rel)
                new_text = block.get("newText") if block else ""
                old_text = block.get("oldText") if block else None
                diffs.append(
                    make_diff_entry(
                        rel,
                        old_text if isinstance(old_text, str) else None,
                        new_text if isinstance(new_text, str) else "",
                        cwd,
                        additions=item.get("additions") if isinstance(item.get("additions"), int) else None,
                        deletions=item.get("deletions") if isinstance(item.get("deletions"), int) else None,
                        created=(item.get("status") == "added"),
                        patch=item.get("patch") if not block and isinstance(item.get("patch"), str) else None,
                    )
                )
            if diffs:
                patch["diffs"] = diffs
        elif (
            name == "write"
            and update.get("status") == "completed"
            and not any(isinstance(b, dict) and b.get("type") == "diff" for b in (update.get("content") or ()))
        ):
            prior_locs = existing.get("locations") if existing else []
            path = raw_input.get("path") or (prior_locs[0]["path"] if prior_locs else "")
            content = raw_input.get("content")
            if isinstance(path, str) and path and isinstance(content, str):
                patch["diffs"] = [make_diff_entry(path, None, content, cwd, created=True)]

        return patch or None
