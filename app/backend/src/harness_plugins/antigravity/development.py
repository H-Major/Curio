"""Use agy's normal ACP agent, including customizations."""

import base64
from pathlib import Path


def prepare(plan):
    from antigravity_cli.runtime import CLI_DIR, GOOGLE_FILES

    plan.command += ["acp"]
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
