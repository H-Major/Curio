"""Keep the native project's tools, instructions and approval policy."""

import json
import shutil
from pathlib import Path

from db import ROOT, require


def prepare(plan):
    binary = plan.command[0]
    program = plan.program
    adapter = (
        program.acp
        if program
        else ("codex-acp" if plan.delegated else shutil.which("codex-acp"))
    )
    if not adapter:
        adapter = ROOT / "node_modules/.bin/codex-acp"
    require(plan.delegated or Path(adapter).is_file(), "DEVELOPMENT_ADAPTER", 503)
    plan.env["CODEX_PATH"] = binary
    plan.command = [str(adapter)]
    if program and program.node and Path(adapter).suffix in (".js", ".mjs", ".cjs"):
        plan.command.insert(0, str(program.node))
    if not plan.binding:
        native = Path(plan.env.get("CODEX_HOME", str(Path.home() / ".codex")))
        plan.identity_files = [native / "auth.json", native / "config.toml", binary]
        return
    # A temporary profile keeps a manual Curio selection out of the user's login.
    prior = (
        None
        if plan.delegated
        else Path(plan.env.get("CODEX_HOME", str(Path.home() / ".codex")))
    )
    home = plan.root / "codex"
    home.mkdir()
    for name in (
        "skills",
        "rules",
        "AGENTS.md",
        "plugins",
        "hooks.json",
        "models_cache.json",
    ):
        if prior and (prior / name).exists():
            (home / name).symlink_to(prior / name)
    if prior and (prior / "config.toml").is_file():
        shutil.copyfile(prior / "config.toml", home / "config.toml")
    plan.env["CODEX_HOME"] = str(home)
    plan.env.pop("OPENAI_API_KEY", None)
    plan.env.pop("OPENAI_BASE_URL", None)
    item = plan.binding.item
    plan.write("codex/auth.json", plan.secret)
    cfg = {
        "model": plan.model,
        "cli_auth_credentials_store": "file",
        "model_provider": "openai",
    }
    if item.base_url:
        cfg.update(
            model_provider="curio",
            model_providers={
                "curio": {
                    "name": item.alias,
                    "base_url": item.base_url,
                    "env_key": "CURIO_SELECTED_KEY",
                    "wire_api": "responses",
                }
            },
        )
        plan.env["CURIO_SELECTED_KEY"] = plan.secret["OPENAI_API_KEY"]
    plan.env["CODEX_CONFIG"] = json.dumps(cfg)
