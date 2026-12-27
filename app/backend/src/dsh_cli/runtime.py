"""Launch the approved runtime with a private ACP profile and no host plugins."""

import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

from db import require
from local_programs import launch, stop
from private_files import write_private
from reader_broker import MCP_PATH

from .profiles import OFFICIAL, POLICY, Route

BRIDGE = Path(__file__).with_name("bridge.mjs")
SEARCH = "web_search"
CHECKLIST = "todo_write"
READ = "mcp__curio-attachments__read_attachment"
DISABLED = [
    "llm-retry",
    "tool-plugin-manager",
    "tool-bash",
    "tool-pwsh",
    "tool-jobs",
    "tool-fs",
    "tool-fs-search",
    "tool-skill",
    "tool-agent-team",
    "tool-subagent-control",
    "tool-subagent",
    "tool-subagent-fork",
    "tool-workflow",
    "tool-todo",
    "tool-goal",
    "mcp-resources",
    "web-fetch-http",
]


def patch(
    route: Route,
    has_key,
    bridge,
    nonce,
    read,
    search,
    login,
    *,
    model=None,
    operations=(),
    checklist=False,
):
    provider = route.provider
    # Bind turns to the selected model. Discovery can use its own directory
    # or leave the choice to the CLI when no directory is available.
    selection = {"provider": provider}
    if model or route.models:
        selection["model"] = model or route.models[0].id
    rows = [
        {"id": i, "disabled": True}
        for i in DISABLED
        if not (checklist and i == "tool-todo")
    ]
    rows.extend(
        [
            {"id": "sandbox-policy", "config": {"mode": "read-only"}},
            {
                "id": "tool-web",
                "disabled": not search,
                "config": {"search": search, "fetch": False},
            },
            {"id": "web", "config": {"searchProvider": "deepseek-search-api"}},
            {"id": "web-deepseek-api", "config": {"sendOriginalQuestion": False}},
            {"id": "acp", "config": selection},
            {
                "id": "agent-default-model",
                "config": selection,
            },
        ]
    )
    endpoint = None
    if route.kind == "custom":
        messages = route.protocol == "anthropic_messages"
        assert route.base_url
        endpoint = route.base_url + (
            "/v1/messages" if messages else "/chat/completions"
        )
        profile = {
            "baseURL": route.base_url,
            "api": "anthropic-messages" if messages else "openai-completions",
            "models": [
                {
                    "id": m.id,
                    "name": m.label or m.id,
                    **({"contextWindow": m.context_window} if m.context_window else {}),
                    **(
                        {
                            "reasoningEfforts": {
                                v: v if v != "off" else None for v in m.efforts
                            }
                        }
                        if m.efforts
                        else {}
                    ),
                }
                for m in route.models
            ],
        }
        profile["apiKeyEnv"] = "CURIO_KEY"
        rows.append({"id": "llm-pi-ai", "config": {"providers": {provider: profile}}})
    if route.kind != "account":
        rows.append({"id": "llm-deepseek-account", "disabled": True})
    if route.kind != "api_key":
        rows.append({"id": "llm-deepseek", "disabled": True})
    allowed = (
        ([READ] if read else []) + ([SEARCH] if search else []) + sorted(operations)
    )
    if checklist:
        allowed.append(CHECKLIST)
    plugins = []
    if login == "start":
        plugins.append(
            {
                "id": "ct-callback",
                "name": "@deepseek-ai/dsh-host-webserver",
                "config": {"host": "127.0.0.1", "port": 0},
            }
        )
    plugins.append(
        {
            "name": bridge,
            "id": "curio",
            "inject": ["tools"]
            + (["appReady", "deepseekAccount"] if login else [])
            + (["webServer"] if login == "start" else []),
            "config": {
                "nonce": nonce,
                "allowed": allowed,
                "endpoint": endpoint,
                "keyless": bool(endpoint and not has_key),
                "login": login,
            },
        }
    )
    return [*rows, {"insert": plugins}]


class Runtime:
    def __init__(
        self,
        target,
        program,
        route,
        credential=None,
        *,
        reader=None,
        search=False,
        login=None,
    ):
        self.target = target
        self.program = program
        self.route = route
        self.credential = credential
        self.search = search
        self.reader = reader
        self.login = login
        self.nonce = secrets.token_hex(24)
        self.proc = None
        self.plan = None
        self.temp = None
        self.cwd = ""
        self.mcp = []

    def valid(self):
        return (
            self.proc is not None
            and self.proc.returncode is None
            and self.plan == self.target.plan
            and self.program.current
            and not self.target.changed
        )

    async def start(self, version=False):
        self.plan = self.target.authorize()
        require(self.program.current, "PROGRAM_CHANGED", 409)
        try:
            self.proc = await self._launch(version)
            self.target.processes[id(self)] = (self.plan, self.proc)
            require(
                self.program.current and self.target.authorize() == self.plan,
                POLICY,
                503,
            )
            return self.proc
        except BaseException:
            await self.close()
            raise

    async def _launch(self, version):
        self.temp = tempfile.TemporaryDirectory(prefix="ct-dsh-")
        host = Path(self.temp.name).resolve()
        assert self.plan
        self.home = host
        self.home.mkdir(mode=0o700, exist_ok=True)
        work = host / "work"
        work.mkdir()
        home = self.home
        self.cwd = str(work)
        env = {
            "HOME": str(home),
            "DSH_HOME": str(home / "dsh"),
            "USERPROFILE": str(home),
            "TMPDIR": str(home),
            "TEMP": str(home),
            "TMP": str(home),
            "PATH": str(home / "bin"),
            "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "XDG_DATA_HOME": str(home / "share"),
            "APPDATA": str(home / "app"),
            "LOCALAPPDATA": str(home / "local"),
            "NO_PROXY": "localhost,127.0.0.1,::1",
        }
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
        if self.program.electron:
            env["ELECTRON_RUN_AS_NODE"] = "1"
        argv = []
        script = self.program.script
        if script:
            if self.program.electron:
                argv.append("--expose-internals")
            argv.append(str(script))
        if version:
            argv += ["--version"]
        else:
            if self.credential or self.route.kind == "custom":
                payload: dict = {"version": 1}
                if isinstance(self.credential, dict):
                    payload["records"] = {OFFICIAL: self.credential}
                else:
                    payload["refs"] = {
                        "CURIO_KEY"
                        if self.route.kind == "custom"
                        else "DEEPSEEK_API_KEY": self.credential or "curio-no-auth"
                    }
                write_private(self.home / "dsh/.credentials.yaml", payload)
            if self.reader:
                sock, token = self.reader
                py, reader, socket = sys.executable, str(MCP_PATH), str(sock)
                self.mcp = [
                    {
                        "name": "curio-attachments",
                        "command": py,
                        "args": [reader],
                        "env": [
                            {"name": "CURIO_READER_SOCK", "value": socket},
                            {"name": "CURIO_READER_TOKEN", "value": token},
                        ],
                    }
                ]
            shutil.copyfile(BRIDGE, self.home / "bridge.mjs")
            write_private(
                self.home / "patch.yml",
                patch(
                    self.route,
                    bool(self.credential),
                    str(home / "bridge.mjs"),
                    self.nonce,
                    bool(self.reader),
                    self.search,
                    self.login,
                ),
            )
            argv += ["--profile", "acp", "--patch", str(home / "patch.yml")]
        binary = self.program.binary
        return await launch([str(binary), *argv], env, work)

    async def close(self):
        await stop(self.proc)
        self.target.processes.pop(id(self), None)
        self.proc = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None
