"""Use agy's normal ACP agent, including customizations."""

import base64
from pathlib import Path

from harness_plugins.delivery import Delivery

from . import permission_flags


def prepare(plan):
    from antigravity_cli.runtime import CLI_DIR, GOOGLE_FILES

    plan.delivery = Commands()
    plan.command += ["acp", *permission_flags(plan.program, plan.approval_mode)]
    if not plan.binding:
        plan.identity_files = [Path.home() / CLI_DIR / name for name in GOOGLE_FILES]
        return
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
