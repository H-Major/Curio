"""Select the ACP profile without applying the ordinary chat tool restrictions."""

import json
from pathlib import Path


def prepare(plan):
    if plan.program and plan.program.script:
        plan.command.append(str(plan.program.script))
    plan.command += ["--profile", "acp"]
    if not plan.binding:
        home = Path(plan.env.get("DSH_HOME") or Path.home() / ".dsh")
        plan.identity_files = [home / ".credentials.yaml"]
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
    plan.write("dsh/.credentials.yaml", credentials)
    choice = {"provider": provider, "model": plan.model}
    patch = [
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
