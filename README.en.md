<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree</h1>
  <p><strong>A local-first, non-linear AI workspace: highlight to branch out, explore threads in parallel, and never lose the big picture.</strong></p>
  <p>
    <img alt="License" src="https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg" />
    <img alt="Version" src="https://img.shields.io/badge/version-0.2.10-green.svg" />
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

- A Codex, OpenCode or Antigravity connection for live requests. You can explore the workspace without a CLI.
- Internet access to download dependencies. Both setup variants prepare the runtime tools and a standalone Codex ACP adapter. Both leave installation of the Codex, OpenCode and Antigravity CLIs to you. No `sudo` is required.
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

### 3. Connect a service

Open the Local address on the computer running CurioTree. With no service connected, a blank conversation offers "配置 Codex", "配置 OpenCode" and "配置 Antigravity" next to the composer. You can still read history and edit a draft. Return to the draft and send it when ready.

1. Open Settings → Harness settings → Codex and find the Connection section. CurioTree looks for a local CLI, its own private installation, the desktop app's embedded Codex, then a copy left by an older setup. WSL uses only Linux programs and credentials in the current distribution.
2. If discovery fails, enter a trusted absolute path and select "检测并使用", or choose "下载安装 Codex CLI". The download is resumable and leaves your global PATH intact. Automatic mode starts with the official registry and compares a domestic mirror on slow or interrupted transfers. You can also prioritize the mirror or use the official registry exclusively.
3. If only the adapter is missing, select "准备连接组件". If a manually selected program changes, confirm the replacement or return to automatic detection.
4. Click "登录" to sign in. You can reuse a valid local login or create separate credentials in `codex-login/`. Signing out only affects CurioTree. Choose the model and reasoning effort in the Models section.
5. OpenCode checks for an existing CLI first. If you only have OpenCode Desktop, select "使用桌面端" in its Connection section to use the bundled CLI. You can also enter the absolute path to a trusted OpenCode 2.x executable or desktop installation folder, or install the CLI on demand. WSL uses only Linux programs in the current distribution. Add or import a provider separately, then select a default model.

### Using Antigravity

1. On the computer running CurioTree, open Settings → Harness settings → Antigravity and find the Connection section. Select an existing `agy` or enter its absolute path. The desktop app alone is insufficient. Linux x64 with glibc, including compatible WSL2 distributions, supports a resumable one-click install. On other platforms, follow the [official CLI instructions](https://antigravity.google/docs/install/?tab=cli) and scan again.
2. Add a named connection and confirm the personal Google account shown, or enter a separately billed Gemini API key. Linux and WSL2 also support independent sign-in. With LAN access and an active system sandbox, other devices can use all enabled connections.
3. Select Antigravity and a model in the composer. To read attachments and search the web together, scroll to Models, select "验证工具" and confirm both options. This sends a single public test question and may use quota. See [verification coverage](docs/技术验证/Antigravity接入验证.md).

### Updating your CLI

Open the Connection section of the corresponding Harness settings page on the host computer. Codex and OpenCode share a catalog. Antigravity uses a separate one. Each catalog is checked automatically at most once per 24 hours. Select "检查更新" to check again. A check only fetches the signed version list. If a first install finds that a package is gone or incompatible, CurioTree can try up to two approved alternatives.

Select "更新到推荐版" to update a program installed by CurioTree. If the program is busy, you can cancel while waiting for the switch. Select "换回上一个版本" to restore the previous local combination when available. Update programs you installed yourself through their original channels.

## FAQ

<details>
<summary><b>How do I use it from a phone or another computer on the same LAN?</b></summary>

In foreground mode the terminal lists LAN addresses on the `Network:` line below `Local:`. Open one on another device. Every device with workspace access can manage Antigravity and DeepSeek Harness programs, accounts, keys and models on the host computer. Remote use of either service requires an active system sandbox. Codex sign-in and OpenCode connection management still require the host computer. LAN access keeps the single-user model: every device that can reach the port shares the same conversation history and settings, so use it only on trusted networks; you can turn "LAN access" off any time in Settings. On Windows, allow Node.js through the firewall on private networks if blocked. Under WSL2's default NAT the printed address is the VM's, so use the native Windows launcher for LAN access.

</details>

<details>
<summary><b>Do I need to restart after editing code?</b></summary>

The launcher rebuilds the frontend in the background when you edit `src/`, `public/` or `index.html` under `app/frontend/`. Local and remote tabs refresh automatically once the new build is ready. Refresh waits for edits, uploads and answers to finish and for Settings to close. If a build fails, the previous version stays available. Save a fix to retry.

Saving Python files in `app/backend/src/` restarts the backend and may interrupt a connection or an answer. Restart the scripts after changing the launcher, configuration, environment or dependencies. For Vite hot updates, run `pnpm dev` in `app/frontend/`.

</details>

<details>
<summary><b>Sign-in fails on Windows / port 1455 is occupied?</b></summary>

Setup and startup leave Windows network settings intact. The callback is needed only during interactive sign-in. If the browser stays closed, select "手动打开登录页". If the callback port is busy, CurioTree switches to device authorization. Click "复制授权码并打开登录页" and enter the one-time code.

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
- **AI integration**: Codex, OpenCode, Antigravity and the offline Fake provider

## Contributing

Issues and pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow, commit conventions and verification commands.

## License

This project is **source-available** under the [PolyForm Noncommercial License 1.0.0](LICENSE). Commercial use is prohibited without separate authorization. See [LICENSE](LICENSE) and [NOTICE](NOTICE) for details.

Copyright 2026 H-Major
