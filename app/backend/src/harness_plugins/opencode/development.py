"""OpenCode loads its normal configuration and project customizations."""

import json
from pathlib import Path


def prepare(plan):
    from .delivery import Jobs
    from .fork import before

    plan.delivery = Jobs(plan)
    plan.fork_before = before
    plan.command += ["acp"]
    if not plan.binding:
        data = Path(plan.env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        config = Path(plan.env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        plan.identity_files = [
            data / "opencode/auth.json",
            config / "opencode/opencode.json",
        ]
        return
    from isolation.opencode.runtime import native_id

    item = plan.binding.item
    plan.model = native_id(item, plan.binding.native)
    provider, _, name = plan.model.partition("/")
    cfg = {"model": plan.model}
    settings = {}
    if item.purpose == "api_key":
        settings["apiKey"] = plan.secret["key"]
    record: dict = {"settings": settings}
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
    if settings:
        cfg["providers"] = {provider: record}
    if item.purpose != "anonymous":
        plan.env["XDG_DATA_HOME"] = str(plan.root)
        plan.write("opencode/auth.json", {provider: plan.secret})
    plan.env["OPENCODE_CONFIG_CONTENT"] = json.dumps(cfg)
