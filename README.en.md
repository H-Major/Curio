<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree</h1>
  <p><strong>A local-first, non-linear AI workspace: highlight to branch out, explore threads in parallel, and never lose the big picture.</strong></p>
  <p>
    <img alt="License" src="https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg" />
    <img alt="Version" src="https://img.shields.io/badge/version-0.2.4-green.svg" />
    <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg" />
    <img alt="Python" src="https://img.shields.io/badge/python-3.12-3776AB.svg" />
    <img alt="Vue" src="https://img.shields.io/badge/vue-3-42b883.svg" />
  </p>
  <p>
    <b>English</b> | <a href="README.md">简体中文</a>
  </p>
  <p>
    <a href="#quick-start">Quick Start</a> ·
    <a href="#features">Features</a> ·
    <a href="CHANGELOG.md">Changelog (Chinese)</a> ·
    <a href="#faq">FAQ</a> ·
    <a href="#documentation">Documentation</a> ·
    <a href="#contributing">Contributing</a>
  </p>
</div>

---

## Introduction

Researching an unfamiliar field, breaking down a technical design, debugging code, refining a long piece of writing: every complex question you ask an AI spawns new sub-questions and leads. Real thinking naturally **branches like a tree**, yet ordinary chat UIs only give you one ever-growing line, where side threads bury the main one.

CurioTree organizes conversations as a tree. **Select any passage** in an answer and open a dedicated branch to dig into it. Branches keep their contexts isolated, so several lines of thought can move forward in parallel, and you can jump back to the original passage in one click. With projects, file attachments and per-branch model settings, it serves as an everyday AI workspace for research, learning, development, writing and other knowledge work. All data stays on your machine; it is a single-user app and needs no account.

## Features

- **Branch from selection**: select any text in an answer to open a new thread in place. The source is highlighted with two-way navigation.
- **Precise context isolation**: each branch inherits only the context it was derived from, unaffected by sibling branches.
- **Rich rendering**: Markdown, syntax-highlighted code, math formulas and Mermaid diagrams, all supporting in-block selection.
- **Single / dual-pane view**: view the parent conversation side by side, keep asking there, or open further branches.
- **Panorama**: preview the whole tree at a glance and jump to any branch.
- **File handling**: drag files into the input box. They are visible only to the questions asked after the upload and their descendant branches.
- **Streaming output**: cancel, regenerate (history versions are kept), concurrent questions across branches, and automatic reconnection.
- **Projects and conversation trees**. Group work by topic into projects. Choose or add a project in the top left. Use **+** below it to create a conversation tree. Expand several trees together and drag the handles to reorder projects or roots.
- **Node actions**. Right-click, long-press, or use Shift+F10 to rename or delete a node. A root shares its tree’s name and can move the whole tree to another project. An auxiliary model can name child branches.
- **Archiving**. Use the project’s **…** menu to archive it. Restore or delete it from Settings under archived content. You have five seconds to undo an archive, a project deletion, or a whole-tree deletion.
- **Local data**. Export all visible trees in a project as one JSON file, including version history and attachment names. Use the full backup in Settings to preserve drafts and original files.

**Upgrading from an earlier version**. Back up first, restart the updated service and refresh open tabs. Existing trees move into “默认项目” (Default Project) with their links intact. Use each root’s menu to regroup them. Keep older application versions away from the upgraded database.

## Quick Start

### Prerequisites

- A **Codex** account (or use the offline simulation mode to try the UI without one).
- Internet access to download dependencies. The setup scripts install everything else (`uv`, Node.js, `pnpm`, Python 3.12, the Codex ACP adapter) into the repository's `.local/` directory. No `sudo` is needed and global environments are left untouched.
- Linux / WSL2 requires Bash 4.3+, `curl`, `tar`, `gzip`, `sha256sum` and `setsid`.

### 1. Clone and set up the environment

```bash
git clone https://github.com/H-Major/CurioTree.git
cd CurioTree
```

Run the script for your OS (safe to re-run). Users in mainland China can use the `-cn` mirror variants for faster downloads:

| Platform             | Default                         | Mainland China mirror              |
| -------------------- | ------------------------------- | ---------------------------------- |
| Linux / WSL2         | `./scripts/linux/setup.sh`    | `./scripts/linux/setup-cn.sh`    |
| macOS                | `./scripts/macos/setup.sh`    | `./scripts/macos/setup-cn.sh`    |
| Windows (PowerShell) | `.\scripts\windows\setup.ps1` | `.\scripts\windows\setup-cn.ps1` |

### 2. Start and open the app

**Recommended: one-click launcher.** If the services are not running, they are started silently in the background and your browser opens automatically:

- **Windows**: double-click `scripts\windows\open-curiotree.vbs`
- **macOS**: double-click `scripts/macos/open-curiotree.command`
- **Linux / WSL2**: run `./scripts/linux/open-curiotree.sh`

**Or use the command line** (default ports `8000` / `5173`; the next free ports are picked automatically if occupied):

| Platform     | Foreground                    | Silent background                     | Stop background services       |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

The terminal prints `Local:   http://127.0.0.1:5173/`; open it in your browser. In foreground mode, press `Ctrl+C` to stop.

> [!TIP]
> Just want to look around? Append `--provider fake` (`-Provider fake` on Windows) to use the offline simulated provider, which sends no remote requests.

### 3. Sign in to Codex

On first use, open the Local address **on the computer running the services**, click "登录 Codex" (Sign in to Codex) and follow the browser prompts. The page detects the connection automatically. Then confirm the model and reasoning effort in the sidebar and ask your first question.

If a valid `~/.codex/auth.json` exists on the machine, the app asks you to choose:

- **Reuse it**: read the local credentials directly (no copy is made). If the local CLI credentials become invalid, CurioTree is affected too.
- **Create separate credentials**: stored under `codex-login/` in the data directory, independent of the local CLI.

If the browser does not open automatically, click "手动打开登录页" (Open login page manually). If the callback port is unavailable, the app falls back to device authorization and shows a one-time code with a "copy code and open login page" button. To sign out, use Settings → Harness settings → Codex → Sign out. This only affects CurioTree and persists across restarts.

> [!NOTE]
> The UI is currently in Chinese; the quoted labels above are shown in their original form.

## FAQ

<details>
<summary><b>How do I use it from a phone or another computer on the same LAN?</b></summary>

In foreground mode the terminal lists LAN addresses on the `Network:` line below `Local:`. Open one on another device. Codex sign-in must still be completed on the host computer. LAN access keeps the single-user model: every device that can reach the port shares the same conversation history and settings, so use it only on trusted networks; you can turn "LAN access" off any time in Settings. On Windows, allow Node.js through the firewall on private networks if blocked. Under WSL2's default NAT the printed address is the VM's, so use the native Windows launcher for LAN access.

</details>

<details>
<summary><b>Do I need to restart after editing code?</b></summary>

The dev scripts watch Python files under `app/backend/src/`; the backend restarts on save while Vite keeps running. A reload briefly drops connections and may interrupt an answer being generated. After changing startup arguments, environment variables or dependencies, restart the script manually.

</details>

<details>
<summary><b>Sign-in fails on Windows / port 1455 is occupied?</b></summary>

When the setup and launch scripts on Windows (including WSL2) detect that the OAuth callback port `1455` falls in the system's dynamic port exclusion range, they show a UAC prompt to adjust the range and restart WinNAT (set `CURIOTREE_NO_PORT_FIX=1` to skip). If the callback still fails, the page falls back to device authorization. To sign in manually before the first launch:

```powershell
.\.local\windows\node\node.exe .\app\backend\node_modules\@openai\codex\bin\codex.js login
```

</details>

<details>
<summary><b>Where is my data stored? Can I back it up?</b></summary>

Data lives in the CurioTree user data directory resolved by `platformdirs`; set the `CURIOTREE_DATA` environment variable to use another local directory (never share one directory between multiple processes). Manual backup and restore are available in the app. Backups contain your private conversation history, so keep them safe.

</details>

> [!NOTE]
> The macOS scripts have not been fully verified on real hardware. If you use both Windows and WSL2, keep a separate working copy for each.

## Documentation

Most project documents are written in Chinese.

| To learn about                              | Read                                                 |
| ------------------------------------------- | ---------------------------------------------------- |
| Product positioning and scope               | [Product requirements](docs/产品设计/产品需求文档.md) |
| Overall architecture                        | [System design](docs/系统设计/系统总体设计.md)        |
| Backend: startup, Codex integration, checks | [app/backend/README.md](app/backend/README.md)        |
| Frontend: mock mode, layout, commands       | [app/frontend/README.md](app/frontend/README.md)      |
| Full documentation index                    | [docs/AGENTS.md](docs/AGENTS.md)                      |
| Current progress and known issues           | [Project status](docs/docs-for-agents/项目状态.md)    |

## Tech Stack

- **Frontend**: Vue 3, TypeScript, Pinia, Vue Router, Tailwind CSS v4, shadcn-vue, Vite
- **Backend**: Python 3.12, FastAPI, SQLAlchemy, Alembic, SQLite
- **AI integration**: Codex via the ACP adapter, plus an offline Fake provider

## Contributing

Issues and pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow, commit conventions and verification commands.

## License

This project is **source-available** under the [PolyForm Noncommercial License 1.0.0](LICENSE). Commercial use is prohibited without separate authorization. See [LICENSE](LICENSE) and [NOTICE](NOTICE) for details.

Copyright 2026 H-Major
