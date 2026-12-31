"""Select the ACP profile without applying the ordinary chat tool restrictions."""

import json
from pathlib import Path

from harness_plugins.delivery import Delivery
from private_files import write_private


def prepare(plan):
    if plan.program and plan.program.electron:
        from account_programs import dsh_electron

        plan.command.extend(dsh_electron.launch(plan.program.executable.parent))
        plan.env["ELECTRON_RUN_AS_NODE"] = "1"
    elif plan.program and plan.program.script:
        plan.command.append(str(plan.program.script))
    plan.command += ["--profile", "acp"]
    plan.delivery = Jobs()
    plan.trace_adapter = DshTraceAdapter()
    module = Path(__file__).with_name("delivery.mjs")
    hook = Path(plan.write(module.name, module.read_bytes())).as_uri()
    patch: list[dict] = [{"insert": [{"id": "curio-delivery", "name": hook}]}]
    plugin = module.with_name("steering.mjs")
    path = Path(plan.write(plugin.name, plugin.read_bytes())).as_uri()
    patch[0]["insert"].append({"id": "curio-steering", "name": path})
    plan.inbox_steering = True
    from dsh_cli.client import Stream

    plan.stream_factory = Stream
    if getattr(plan, "chat", None):
        home = Path(plan.env.get("DSH_HOME") or Path.home() / ".dsh")
        plan.inherit(
            home,
            "dsh",
            (
                "AGENTS.md",
                "cordis.patch.yml",
                "profiles/acp/cordis.patch.yml",
                "skills",
                "plugins",
            ),
        )
        patch.append(
            {
                "id": "tool-web",
                "config": {"search": bool(plan.chat.search), "fetch": False},
                "disabled": not plan.chat.search,
            }
        )
    if not plan.binding:
        home = Path(plan.env.get("DSH_HOME") or Path.home() / ".dsh")
        plan.identity_files = [home / ".credentials.yaml"]
        plan.command += ["--patch", plan.write("patch.yml", patch)]
        return
    from dsh_cli.profiles import OFFICIAL, Route

    item = plan.binding.item
    provider = "curio" if item.kind == "custom" else Route(kind=item.kind).provider
    credentials: dict = {"version": 1}
    if item.kind == "account":
        credentials["records"] = {OFFICIAL: plan.secret}
    else:
        key = "CURIO_KEY" if item.kind == "custom" else "DEEPSEEK_API_KEY"
        plan.env[key] = plan.secret or "curio-no-auth"
        credentials["refs"] = {key: plan.env[key]}
    plan.env["DSH_HOME"] = str(plan.root / "dsh")
    # dsh checks the file mode itself, even inside a private temporary directory.
    write_private(plan.root / "dsh/.credentials.yaml", credentials)
    choice = {"provider": provider, "model": plan.model}
    patch += [
        {"id": "acp", "config": choice},
        {"id": "agent-default-model", "config": choice},
    ]
    if item.base_url:
        profile = {
            "baseURL": item.base_url,
            "apiKeyEnv": "CURIO_KEY",
            "api": "anthropic-messages"
            if item.protocol == "anthropic_messages"
            else "openai-completions",
            "models": [{"id": plan.model, "name": plan.model}],
        }
        patch.append({"id": "llm-pi-ai", "config": {"providers": {provider: profile}}})
    plan.command += ["--patch", plan.write("patch.yml", patch)]
    plan.model = json.dumps([provider, plan.model], separators=(",", ":"))


class Jobs(Delivery):
    def __init__(self):
        super().__init__()
        self.results = {}

    def observe(self, update):
        if update.get("sessionUpdate") != "cn.curio/delivery":
            return
        if key := update.get("started"):
            self.start(key)
            if key in self.results:
                self.finish(key, failed=self.results[key])
        for result in update.get("results", ()):
            key = result["id"]
            self.results.setdefault(key, result["failed"])
            self.finish(key, failed=self.results[key])


_DSH_KINDS = {
    "read": "read",
    "read_image": "read",
    "glob": "search",
    "grep": "search",
    "web_search": "search",
    "web_fetch": "fetch",
    "edit": "edit",
    "write": "edit",
    "apply_patch": "edit",
    "bash": "execute",
    "pwsh": "execute",
    "job_list": "background",
    "job_output": "background",
    "job_kill": "background",
}


class DshTraceAdapter:
    """Project DSH tool kinds, locations, diffs, todo plans, and exit codes when ACP omits them."""

    def __init__(self):
        self._resolved = set()
        self._inputs: dict[str, dict] = {}
        self._tools: dict[str, str] = {}

    def observe_custom(self, update, cwd):
        if update.get("sessionUpdate") != "cn.curio/delivery":
            return None
        if (job := update.get("started")) and job not in self._resolved:
            return {
                "notice": {
                    "key": f"dsh-job-{job}",
                    "level": "info",
                    "code": "DELIVERY_WAIT",
                    "text": f"后台作业已启动（{job}）",
                }
            }
        results = update.get("results") or ()
        self._resolved.update(r["id"] for r in results)
        resolved = [f"dsh-job-{r['id']}" for r in results if not r.get("failed")]
        failed = [r["id"] for r in results if r.get("failed")]
        if failed:
            return {
                "notice": {
                    "key": f"dsh-job-{failed[0]}",
                    "level": "error",
                    "code": "DELIVERY_FAILED",
                    "text": f"后台作业执行失败（{', '.join(failed)}）",
                },
                "resolved": resolved + [f"dsh-job-{k}" for k in failed[1:]],
            }
        return {"resolved": resolved}

    def normalize_tool(self, update, existing, cwd):
        import re

        from development.trace import (
            make_diff_entry,
            normalize_newlines,
            parse_apply_patch,
            relative_path,
        )

        cid = update.get("toolCallId") or ""
        patch = {}
        raw_input = update.get("rawInput")
        if isinstance(raw_input, dict) and cid:
            self._inputs[cid] = raw_input
        elif cid in self._inputs:
            raw_input = self._inputs[cid]
        else:
            raw_input = {}

        # Trust native name/kind if a newer DSH version starts providing them.
        tool = (
            update.get("name")
            or self._tools.get(cid)
            or (update.get("title") if isinstance(update.get("title"), str) else "")
            or (existing.get("tool") if existing else "")
        )
        if tool and cid:
            self._tools[cid] = tool
            patch["tool"] = tool

        if tool == "todo_write":
            todos = raw_input.get("todos")
            if isinstance(todos, list):
                patch["plan"] = todos
            patch["hide_tool"] = True
            return patch

        native_kind = update.get("kind")
        if (not native_kind or native_kind == "other") and tool in _DSH_KINDS:
            patch["kind"] = _DSH_KINDS[tool]
        elif (not native_kind or native_kind == "other") and tool.startswith("mcp__"):
            patch["kind"] = "read" if "read_attachment" in tool else "other"

        has_std_diff = any(
            isinstance(b, dict) and b.get("type") == "diff" for b in (update.get("content") or ())
        )
        if tool in ("read", "read_image", "edit", "write"):
            fp = raw_input.get("file_path")
            if isinstance(fp, str) and fp.strip():
                patch["locations"] = [{"path": fp}]
                patch["title"] = relative_path(fp, cwd)
            if not has_std_diff and tool == "edit" and isinstance(fp, str) and fp:
                old_s = raw_input.get("old_string")
                new_s = raw_input.get("new_string")
                if isinstance(old_s, str) and isinstance(new_s, str):
                    patch["diffs"] = [make_diff_entry(fp, old_s, new_s, cwd)]
            elif not has_std_diff and tool == "write" and isinstance(fp, str) and fp:
                content = raw_input.get("content")
                if isinstance(content, str):
                    patch["diffs"] = [make_diff_entry(fp, None, content, cwd, created=True)]
        elif tool == "apply_patch":
            patch_input = raw_input.get("input")
            if not has_std_diff and isinstance(patch_input, str) and patch_input.strip():
                diffs = parse_apply_patch(patch_input, cwd)
                if diffs:
                    patch["diffs"] = diffs
                    patch["locations"] = [{"path": d["path"]} for d in diffs]
                    patch["title"] = (
                        diffs[0]["path"]
                        if len(diffs) == 1
                        else f"补丁更新 {len(diffs)} 个文件"
                    )
        elif tool in ("glob", "grep"):
            pattern = raw_input.get("pattern")
            if isinstance(pattern, str) and pattern.strip():
                patch["title"] = pattern.strip()
        elif tool in ("bash", "pwsh"):
            cmd = raw_input.get("command")
            desc = raw_input.get("description")
            if isinstance(cmd, str) and cmd.strip():
                patch["command"] = cmd.strip()
            if isinstance(desc, str) and desc.strip():
                patch["title"] = desc.strip()
                if isinstance(cmd, str) and cmd.strip():
                    patch["subtitle"] = cmd.strip()
            elif isinstance(cmd, str) and cmd.strip():
                patch["title"] = cmd.strip()

            # Parse trailing "[exit code: N]" emitted by dsh bash output.
            texts = [
                normalize_newlines(b["content"]["text"])
                for b in (update.get("content") or ())
                if isinstance(b, dict)
                and b.get("type") == "content"
                and isinstance(b.get("content"), dict)
                and isinstance(b["content"].get("text"), str)
            ]
            if texts:
                joined = "\n".join(texts)
                m = re.search(r"\n?\[exit code:\s*(-?\d+)\]\s*$", joined)
                if m:
                    code = int(m.group(1))
                    patch["exit_code"] = code
                    if code != 0 and update.get("status") in (None, "completed"):
                        patch["status"] = "failed"
                    cleaned = joined[: m.start()].rstrip("\n")
                    patch["output_replace"] = cleaned
                    patch["suppress_content_output"] = True

        return patch or None
