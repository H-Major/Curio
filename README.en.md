<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree</h1>
  <p><strong>A local-first, non-linear AI workspace: branch out anytime, explore threads in parallel, and never lose the big picture.</strong></p>
  <p>
    <a href="LICENSE.txt"><img alt="License AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <img alt="Version" src="https://img.shields.io/badge/version-0.3.1-green.svg" />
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

Researching an unfamiliar field, breaking down a technical design, debugging complex code, or refining a long piece of writing—every deep question spawns new sub-questions and side threads. Real thinking naturally **branches like a tree**, whereas ordinary linear chat UIs pile everything into one endless thread where detours bury the main line and bloat the context.

**CurioTree** is a **local-first AI workspace** built for deep knowledge work. Branch out anytime from a specific passage or an entire reply to explore multiple threads in parallel with isolated contexts, while staying oriented through dual-pane views and a full-tree panorama. Administrators choose approved programs. Everyone connects their own accounts. Conversations, drafts and attachments are stored on the service computer. The selected model receives your prompt, relevant context and authorized excerpts from attachments. If you enable search, the search provider also receives the query.

## Features

- **Non-linear tree conversations & context isolation**: Branch directly from any selected passage (including prose, code blocks, math formulas, and Mermaid diagrams) or from an entire answer, with source highlighting and two-way navigation. Each branch inherits only its parent path without sibling interference, keeps original history first with on-demand context compression when over budget, and supports concurrent streaming across branches (with cancellation, resend after interruption, and multi-version regeneration).
- **Single / dual-pane view & tree panorama**: View parent and child branches side by side on desktop and continue asking or branching from the parent pane without losing your place; open the full-tree panorama anytime to inspect the entire structure and jump across threads.
- **Private accounts** let you use a single administrator account or invite others. Each person has a separate workspace, history, files, preferences, backups and credentials. User administration grants no direct access to other workspaces.
- **Shared programs** can run Codex, OpenCode, Antigravity or DeepSeek Harness with separate credentials and sandboxed processes. Fake mode is available for offline tests.
- **Per-branch model control & live quota tracking**: Bind a Harness, model, reasoning effort, and response verbosity per branch, configure lightweight auxiliary models separately for auto-titling and branch summaries, and monitor account quotas alongside branch context remaining in real time.
- **File uploads, path inheritance & combined tool use**: Upload documents and images via drag-and-drop, file picker, or pasted screenshots; attachments inherit down descendant branches and can be focused per turn. Isolated read-only file readers and local OCR keep parsing safe while allowing authorized attachment reading and on-demand web search in the same turn.
- **Same-origin HTTPS**. Production pages, APIs and WebSockets share a site. The local and tunnel listeners are separate. LAN IP access is disabled.
- **Local-first storage**. The server stores conversations, drafts and attachments. The [account design](docs/产品设计/多用户管理与身份认证系统PRD.md) specifies the scope of backups and tool access.
- **Paper-inspired rich text & reading experience**: Native rendering for Markdown, syntax-highlighted code, KaTeX math, and Mermaid diagrams, paired with low-saturation reading themes, customizable accent colors, adjustable font size/reading width, and drafting your next question while an answer is still streaming.

## Quick Start

### Prerequisites

- Live requests currently require an [approved program combination](app/backend/src/isolation/README.md#运行条件) on x86_64 Linux or WSL2 and an unprivileged service account. You can explore the workspace without a CLI.
- Internet access to download dependencies. Both setup variants prepare the runtime tools and check the bundled Codex and ACP catalog offline. After signing in, the administrator can choose “一键安装” (one-click install) or “使用已有程序” (use an existing program). Setup requires no `sudo`.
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

**Start with the foreground command below.** The launcher uses a separate `~/.curiotree-local/instance` by default and automatically configures and renews localhost HTTPS for the current user. Manual TLS settings take precedence. The OS may display a security prompt. See the [backend guide](app/backend/README.md). Keep this development branch isolated from production data and retain external authentication.

| Platform     | Foreground                    | Silent background                     | Stop background services       |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

Open the printed HTTPS URL, normally `https://localhost:8000/`. Use Ctrl+C to stop a foreground instance. Production serves a verified build and never exposes Vite.

### 3. Sign in and invite people

Start in the foreground on the service computer. Use the ten-minute initialization code from the private terminal to claim the single administrator account at the local address. For later visits, sign in with your email and password. Select “保持登录” for persistent sign-in and review devices in “我的账号”. See [account setup](app/backend/README.md#认领与会话) for lost or expired codes.

For personal use, leave regular user access disabled. To invite others, first enable the automatic sandbox in Security, then enable regular user access under User management and issue a single-use invitation. Share it privately. Turning access off revokes regular users’ sessions, unused invitations and recovery codes immediately. Their private data stays in place.

### 4. Connect a service

Without a service you can still read history and work on a draft. In Settings → Harness settings, choose a service.

1. In “全局管理”, the administrator chooses how to set up the program. [Program qualification and sandbox requirements](app/backend/src/account_programs/README.md) govern global activation. Turning the sandbox off suspends live requests.
   - **一键安装 (one-click install, recommended)** installs an approved package on the service computer. Administrators can start the installation remotely. The program is labeled “由 CurioTree 管理” (managed by CurioTree).
   - **使用已有程序 (use an existing program)** is available only on the service computer. Select “检测本机程序” to find a program or enter its absolute path. The program is labeled “由用户自行管理” (managed by the user). Update it through its original source and confirm it again.
2. Each person, including the administrator, enables the program for their own account and adds a connection in “我的连接”. Choose a default model, then check your selection in the composer. CurioTree does not inherit host logins or other users’ credentials. Signing out of CurioTree leaves your personal provider connections intact.
3. Check the tool permissions for each turn. Model listings do not guarantee access or credit. Tool verification and requests already sent may incur charges.

If the server requires a proxy, start CurioTree from a shell with `HTTPS_PROXY` or `HTTP_PROXY` set. The backend applies the [outbound proxy](app/backend/src/isolation/README.md#继承主机代理) to Harness requests for all accounts. Restart the service after changing these variables. On WSL, the proxy must be reachable from the distribution running CurioTree.

#### Using Codex

The administrator prepares a compatible CLI, ACP adapter and Node runtime. Sign in with your ChatGPT subscription or use your own OpenAI API key. Legacy host login references require a new personal authorization.

- **On the server computer**, open the launcher's `https://localhost:…` address. Under “设置 → Codex → 我的连接”, choose “登录 Codex”, continue and confirm “开始授权”. The official sign-in page opens automatically. If your browser blocks the popup, use “手动打开登录页”. Return to CurioTree to check the result.
- **On the public domain**, or if local port 1455 is busy, CurioTree uses [device code login](https://developers.openai.com/codex/auth/). Enable it under Settings → Security in your own ChatGPT account. Only enter a code on the official page for a sign-in you initiated. Never share it.
- If the browser cannot reach the local callback, for example when WSL loopback forwarding is unavailable, cancel and choose “改用设备代码登录” when adding or replacing the connection. Keep port 1455 private.

#### Using OpenCode

Choose Free, device sign-in, a Console key, a supported provider key or an approved custom service. A connection works only for its owner. New connections work across that person’s signed-in devices. Older local-only connections require individual confirmation through “允许本人远程使用”. An administrator must approve custom destinations locally before use.

#### Using Antigravity

Use your own Gemini API key. Google subscription sign-in stays disabled pending confirmation of restricted tools. Verify the attachment and web search combination together before using both in one turn.

#### Using DeepSeek Harness

An administrator must select the approved local program and Node runtime. Complete subscription authorization on the service computer. Official API keys and approved custom OpenAI Chat or Anthropic Messages services are also supported.

#### Updating your CLI

When the program is idle, administrators can select “更新版本” to install the recommended version, “回退版本” to restore an eligible previous version, or “卸载程序” to remove files installed by CurioTree. For an existing program, “解除关联” disconnects it and leaves the original files in place. Global deactivation stops related tasks for all users while keeping personal connections and history.

## FAQ

<details>
<summary><b>How do I use it from a phone or another computer on the same LAN?</b></summary>

Use only a registered public HTTPS site through the dedicated tunnel listener. Keep external authentication enabled until [release verification](docs/技术验证/多用户管理与身份认证系统验证方案.md). Never forward the local administration or Vite ports.

</details>

<details>
<summary><b>Do I need to restart after editing code?</b></summary>

Restart after production code or configuration changes. For local development, `pnpm dev` runs the frontend against isolated mock data.

</details>

<details>
<summary><b>Why is live Codex sign-in unavailable on native Windows?</b></summary>

Native Windows has not passed the account isolation checks. On WSL2 use approved Linux programs and the sandbox within the same distribution. Sign in separately in CurioTree and keep Windows login directories outside the sandbox.

</details>

<details>
<summary><b>Where is my data stored? Can I back it up?</b></summary>

The launcher requires an explicit, dedicated `CURIOTREE_DATA` directory. Keep protected offline backups and test upgrades on independent copies.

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
- **AI integration** includes Codex, OpenCode, Antigravity, DeepSeek Harness and the offline Fake provider.

## Contributing

Issues and pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow, commit conventions and verification commands.

## License

CurioTree is open source under the [GNU Affero General Public License, version 3 only](LICENSE.txt) (`AGPL-3.0-only`). You may use it commercially, modify it and redistribute it under the license terms. See [NOTICE](NOTICE) for copyright and licensing information.

If you modify CurioTree and run it as a network service, section 13 requires you to prominently offer all users who interact with it remotely free access to the complete Corresponding Source of the running version. For example, add a download link in the interface to an archive that includes your changes and the necessary build and installation scripts.

Earlier releases retain the licenses they shipped with. Third-party dependencies and assets retain their respective licenses. See [third-party notices and license texts](THIRD_PARTY_NOTICES.md).

Copyright 2026 H-Major
