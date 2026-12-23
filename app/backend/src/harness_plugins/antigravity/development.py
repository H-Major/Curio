"""Use agy's normal ACP agent, including customizations."""

import base64


def prepare(plan):
    plan.command += ["acp"]
    if not plan.binding:
        return
    from antigravity_cli.runtime import CLI_DIR, GOOGLE_FILES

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
