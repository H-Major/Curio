"""Keep the native project's tools, instructions and approval policy."""

import json
import shutil
from pathlib import Path

from codex_programs.paths import host_codex_home
from db import ROOT, Fault, require
from development.trace import relativize_title, strip_shell_wrapper
from harness_plugins.delivery import Delivery
from personal_credentials.models import NativeConnection
from personal_credentials.safe import VaultError


def check_subscription(home, identity):
    """The CLI can rotate its own tokens during initialization, or change accounts."""
    from personal_connections.local_sources import codex

    try:
        matched = home == host_codex_home() and any(
            source.profile.purpose == "oauth" and source.profile.identity == identity
            for source in codex(native=True)
        )
    except (Fault, OSError, VaultError, ValueError, AttributeError, RecursionError):
        matched = False
    require(matched, "LOCAL_CONNECTION_CHANGED")


def prepare(plan):
    plan.delivery = Terminals()
    plan.trace_adapter = CodexTraceAdapter()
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
    item = plan.binding.item
    # Pin the selected provider even when the host has another default. ACP
    # applies the model and reasoning effort to the new session in select().
    for name in (
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "CODEX_API_KEY",
        "DEFAULT_AUTH_REQUEST",
        "MODEL_PROVIDER",
    ):
        plan.env.pop(name, None)
    cfg: dict[str, object] = {
        "cli_auth_credentials_store": "file",
        "model_provider": "openai",
    }
    if getattr(plan, "chat", None):
        cfg["web_search"] = "live" if plan.chat.search else "disabled"
        cfg["approval_policy"] = "on-request"
    base_url = item.base_url
    if getattr(plan, "chat", None):
        # Ordinary chat borrows personal settings, never the live credential store.
        # A native API key remains distinct from any subscription in that store.
        temporary_profile(plan)
        cfg["model"] = plan.model
        if item.purpose == "api_key":
            from isolation.codex.authorization import API

            base_url = base_url or API + "/v1"
    elif isinstance(item, NativeConnection) and not plan.delegated:
        home = host_codex_home()
        # Leave an absent default home implicit for first-time API key users.
        if plan.env.get("CODEX_HOME") or home.is_dir():
            plan.env["CODEX_HOME"] = str(home)
        if item.purpose == "oauth":
            plan.check_connection = lambda: check_subscription(home, item.identity)
        else:
            # A selected environment key must not fall back to a ChatGPT
            # subscription or a different key in the shared auth.json.
            from isolation.codex.authorization import API

            base_url = base_url or API + "/v1"
    else:
        temporary_profile(plan)
        cfg["model"] = plan.model
    if base_url:
        cfg.update(
            model_provider="curio",
            model_providers={
                "curio": {
                    "name": item.alias,
                    "base_url": base_url,
                    "env_key": "CURIO_SELECTED_KEY",
                    "wire_api": "responses",
                }
            },
        )
        plan.env["CURIO_SELECTED_KEY"] = plan.secret["OPENAI_API_KEY"]
    plan.env["CODEX_CONFIG"] = json.dumps(cfg)


def temporary_profile(plan):
    """Personal connections and delegated accounts cannot share the host login."""
    prior = (
        None
        if plan.delegated
        else Path(plan.env.get("CODEX_HOME", str(Path.home() / ".codex")))
    )
    home = plan.root / "codex"
    home.mkdir()
    if prior:
        plan.inherit(
            prior,
            "codex",
            (
                "skills",
                "rules",
                "AGENTS.md",
                "AGENTS.override.md",
                "plugins",
                "agents",
                "hooks",
                "hooks.json",
                "models_cache.json",
                "config.toml",
            ),
        )
    plan.env["CODEX_HOME"] = str(home)
    plan.write("codex/auth.json", plan.secret)


class Terminals(Delivery):
    def observe(self, update):
        key = update.get("toolCallId")
        if not key:
            return
        meta = update.get("_meta") or {}
        if update.get("status") == "in_progress" and (
            "terminal_info" in meta or update.get("name") == "exec_command"
        ):
            self.start(key)
        result = meta.get("terminal_exit")
        status = update.get("status")
        if result is not None or status in ("completed", "failed", "cancelled"):
            # A failure observed before the reply can still be handled by the agent.
            failed = status in ("failed", "cancelled") or (
                result is not None and result.get("exit_code") != 0
            )
            self.finish(key, failed=self.after_prompt and failed)


class CodexTraceAdapter:
    """Normalize codex-acp _meta terminal streams, exit codes, and MCP classifications."""

    def normalize_tool(self, update, existing, cwd):
        patch = {}
        raw_input = update.get("rawInput")
        meta = update.get("_meta") or {}
        if isinstance(raw_input, dict) and (
            "server" in raw_input or "tool" in raw_input
        ):
            server = str(raw_input.get("server") or "").strip()
            tool = str(raw_input.get("tool") or "").strip()
            if tool:
                patch["tool"] = f"{server}:{tool}" if server else tool
                patch["kind"] = (
                    "read"
                    if server == "curio-attachments" and tool == "read_attachment"
                    else "other"
                )
                if not update.get("title"):
                    patch["title"] = patch["tool"]
        elif isinstance(update.get("title"), str) and update["title"].startswith(
            "curio-attachments: "
        ):
            patch["kind"] = "read"
            patch["tool"] = update["title"]

        if isinstance(meta.get("terminal_output_delta"), dict):
            chunk = meta["terminal_output_delta"].get("data")
            if isinstance(chunk, str) and chunk:
                patch["output_delta"] = chunk

        if isinstance(meta.get("terminal_exit"), dict):
            code = meta["terminal_exit"].get("exit_code")
            if isinstance(code, int):
                patch["exit_code"] = code
                if code != 0 and update.get("status") in (None, "completed"):
                    patch["status"] = "failed"

        if isinstance(raw_input, dict) and isinstance(raw_input.get("command"), str):
            patch["command"] = strip_shell_wrapper(raw_input["command"])

        title = update.get("title")
        if isinstance(title, str) and title:
            patch["title"] = relativize_title(title, cwd)

        return patch or None
