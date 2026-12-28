"""Use agy's normal ACP agent, including customizations."""

import base64
import json
from pathlib import Path
from urllib.parse import urlsplit

from harness_plugins.delivery import Delivery

from . import permission_flags


def prepare(plan):
    from antigravity_cli.runtime import (
        CLI_DIR,
        GOOGLE_FILES,
        UNIFIED_SESSION,
        host_login_env,
        host_login_home,
    )
    from db import require

    plan.steer_with_prompt = True
    plan.delivery = Commands()
    plan.trace_adapter = AntigravityTraceAdapter()
    plan.command += ["acp", *permission_flags(plan.program, plan.approval_mode)]
    if not plan.binding:
        plan.identity_files = [Path.home() / CLI_DIR / name for name in GOOGLE_FILES]
        return
    if home := host_login_home(plan.binding.item, plan.secret):
        require(
            not plan.delegated and plan.binding.item.identity, "PERMISSION_DENIED", 403
        )
        plan.env.pop("GEMINI_API_KEY", None)
        plan.env.pop("GOOGLE_GEMINI_BASE_URL", None)
        plan.env.update(host_login_env(home))
        plan.auth = "oauth-personal"
        if getattr(plan, "chat", None):
            from isolation.antigravity.google import CATALOG, INFO, TOKEN
            from isolation.proxy import inherit_system_https_proxy

            hosts = tuple(urlsplit(origin).netloc for origin in (TOKEN, INFO, CATALOG))
            inherit_system_https_proxy(plan.env, hosts)
        return
    personal = getattr(plan, "chat", None)
    if personal:
        from contextlib import suppress

        from isolation.antigravity import gemini

        source = Path(
            plan.env.get("HOME") or plan.env.get("USERPROFILE") or Path.home()
        )
        plan.inherit(
            source / ".gemini",
            ".gemini",
            (
                "GEMINI.md",
                "AGENTS.md",
                "config",
                "skills",
                "extensions",
                "antigravity-cli/skills",
                "antigravity-cli/mcp_config.json",
            ),
        )
        settings = {}
        with suppress(OSError, ValueError):
            current = json.loads((source / CLI_DIR / "settings.json").read_bytes())
            if isinstance(current, dict):
                settings = current
        settings["modelProvider"] = (
            "gemini" if plan.binding.item.purpose == "api_key" else ""
        )
        if not personal.search:
            permissions = settings.setdefault("permissions", {})
            if isinstance(permissions, dict):
                deny = permissions.setdefault("deny", [])
                if isinstance(deny, list) and "search_web(*)" not in deny:
                    deny.append("search_web(*)")
        plan.env["HOME"] = plan.env["USERPROFILE"] = str(plan.root)
        plan.write(CLI_DIR / "settings.json", settings)
        plan.env["GOOGLE_GEMINI_BASE_URL"] = gemini.ORIGIN
    if plan.binding.item.purpose == "api_key":
        plan.env["GEMINI_API_KEY"] = plan.secret
        plan.auth = "gemini-api-key"
    else:
        plan.env.pop("GEMINI_API_KEY", None)
        plan.env["HOME"] = str(plan.root)
        for name in GOOGLE_FILES:
            plan.write(
                CLI_DIR / name, base64.b64decode(plan.secret[name], validate=True)
            )
        if not plan.secret[GOOGLE_FILES[1]]:
            plan.write(UNIFIED_SESSION, b"")
        plan.auth = "oauth-personal"


class Commands(Delivery):
    def observe(self, update):
        key = update.get("toolCallId")
        if not key:
            return
        args = update.get("rawInput") or update.get("args") or {}
        if update.get("name") == "run_command" and isinstance(args, dict):
            if args.get("IsDaemon") is True:
                self.finish(key)
                return
            if update.get("status") in ("pending", "in_progress"):
                self.start(key)
        status = update.get("status")
        if key in self.pending and status in ("completed", "failed", "cancelled"):
            output = update.get("rawOutput") or {}
            failed = status != "completed" or (
                isinstance(output, dict) and output.get("exit_code", 0) != 0
            )
            self.finish(key, failed=self.after_prompt and failed)


class AntigravityTraceAdapter:
    """Normalize Antigravity exit_code, update_steps checklist, daemon flag, and MCP calls."""

    def normalize_tool(self, update, existing, cwd):
        import re

        from development.trace import normalize_newlines

        patch = {}
        name = update.get("name") or (existing.get("tool") if existing else "") or ""
        raw_input = update.get("rawInput") or update.get("args") or {}
        raw_input = raw_input if isinstance(raw_input, dict) else {}
        raw_output = update.get("rawOutput")

        if name == "update_steps":
            steps = raw_input.get("steps")
            if isinstance(steps, list):
                patch["plan"] = steps
            patch["hide_tool"] = True
            return patch

        if name == "call_mcp_tool":
            server = str(raw_input.get("ServerName") or "").strip()
            tool = str(raw_input.get("ToolName") or "").strip()
            if tool:
                patch["tool"] = f"{server}:{tool}" if server else tool
                patch["title"] = patch["tool"]
                patch["kind"] = (
                    "read" if server == "curio" and tool == "read_attachment" else "other"
                )

        if name == "run_command":
            cmd = raw_input.get("CommandLine")
            summary = raw_input.get("toolSummary")
            if isinstance(cmd, str) and cmd.strip():
                patch["command"] = cmd.strip()
            if isinstance(summary, str) and summary.strip():
                patch["title"] = summary.strip()
                if isinstance(cmd, str) and cmd.strip():
                    patch["subtitle"] = cmd.strip()
            if raw_input.get("IsDaemon") is True:
                patch["is_daemon"] = True
                patch["kind"] = "background"
            if isinstance(raw_output, dict):
                code = raw_output.get("exit_code")
                if isinstance(code, int):
                    patch["exit_code"] = code
                    if code != 0 and update.get("status") in (None, "completed"):
                        patch["status"] = "failed"
                out_text = raw_output.get("output")
                if isinstance(out_text, str):
                    cleaned = re.sub(
                        r"^Command exited with code -?\d+\.\n\nCommand output:\n",
                        "",
                        normalize_newlines(out_text),
                    )
                    patch["output_replace"] = cleaned
                    patch["suppress_content_output"] = True

        elif name in ("read_file", "edit_file", "write_file"):
            title = update.get("title")
            if isinstance(title, str) and title.startswith("File "):
                patch["title"] = title[len("File ") :]

        return patch or None
