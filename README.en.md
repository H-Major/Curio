<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="96" height="96" />
  <h1>Curio</h1>
  <p><strong>A non-linear AI workspace: branch out anytime, connect multiple Harnesses, deploy on any platform, and access it from any device.</strong></p>
  <p>
    <a href="LICENSE.txt"><img alt="License AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <img alt="Version" src="https://img.shields.io/badge/version-0.3.10-green.svg" />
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

When you research a topic, plan a design, debug code or polish a long document, one question quickly leads to several more. Thinking naturally **branches like a tree**, but a regular chat window forces everything into one ever-growing thread. Side topics bury the main line, and the model's context gets messy.

**Curio** lets conversations grow as a tree. Start a branch from any passage or an entire reply. Each branch carries only the context it needs, so threads never interfere with each other. Side-by-side views and a full-tree overview always show where you are.

Curio runs on one computer (the "service computer"). Use it on your own, or invite family and colleagues. Everyone gets a private account and workspace, and connects AI services such as Codex, OpenCode, Antigravity and DeepSeek Harness with their own accounts or keys.

> [!NOTE]
> Conversations, drafts and attachments are stored on the service computer. When you ask a question, your prompt, the relevant context and any attachment content you allow are sent to the selected AI service. With web search on, search queries go to the search provider.

## Features

- **Chats and projects** — Start a chat without choosing a project. Return to your draft with New chat. A conversation appears under Chats once your first question is accepted. Use its menu to rename it, archive it or move the whole conversation into a project. Restore archived chats in Settings.
- **Tree conversations**: Select any passage in a reply (text, code, math or Mermaid diagrams) or a whole reply to start a branch. The source is highlighted, and one click jumps back and forth. Each branch inherits only its own path and is compressed automatically when it grows too long. Ask in several branches at once, with stop, resend and regenerate.
- **Side-by-side view and tree overview**: On desktop, view the parent conversation and the current branch side by side, and keep asking in the parent without losing your place. The overview shows the whole tree at a glance; click to jump anywhere.
- **Multi-user system**: For personal use, just create one administrator account. To share, the administrator sends an invitation code. Each person's projects, conversations, drafts, files, backups and AI connections are fully separate. Administrators manage users and global settings but cannot see anyone else's workspace.
- **Works on every device**: Sign in to the same account on a phone or another computer and everything is there: conversations, connections and preferences. No setup needed.
- **Multiple AI services**: Codex, OpenCode, Antigravity and DeepSeek Harness. The administrator installs the programs; everyone connects their own account or key. An offline mock mode lets you try the interface without any service.
- **Per-branch model choice**: Pick the service, model, reasoning effort and answer length for each branch. Use a cheaper model for auto-titles and long-conversation summaries. Account quota and remaining context are shown live.
- **Voice input** — An admin downloads the model once (about 242 MB) in Settings → Input. Once installed, the microphone button appears by default. Its visibility follows your account across browsers. Live transcription previews are automatic. Tap twice or hold to dictate, then edit before sending. Audio goes to the computer running Curio for CPU transcription. No dedicated GPU is required.
- **Attachments and web search**: Drag in, multi-select or paste screenshots to upload documents and images. Attachments carry into later branches automatically, and you can mark key files for a turn. Files are parsed read-only in an isolated environment, and one answer can use attachments and web search together.
- **Secure remote access**: Pages and APIs are served over HTTPS. The local entrance on the service computer and the public entrance are kept separate, and direct LAN IP access is disabled.
- **Comfortable reading**: Native Markdown, code highlighting, math and Mermaid diagrams. Several soft, paper-like themes, with adjustable accent color, font size and reading width. Start writing your next question while an answer is still streaming.

## Quick Start

### Prerequisites

- **Systems that can send real requests**: Currently only x86_64 Linux and WSL2 pass the [runtime checks](app/backend/src/isolation/README.md#运行条件), and the service must not run as root. On other systems, try the interface in mock mode.
- **Internet access** to download dependencies. The setup script prepares `uv`, Node.js, `pnpm` and Python 3.12 without `sudo`.
- **Linux / WSL2 tools**: Bash 4.3+, `curl`, `tar`, `gzip`, `sha256sum` and `setsid`.

### 1. Clone and set up

```bash
git clone https://github.com/H-Major/Curio.git
cd Curio
```

Run the setup script for your OS (safe to re-run). In mainland China, use the `-cn` variant for faster downloads:

| Platform             | Default                         | Mainland China mirror              |
| -------------------- | ------------------------------- | ---------------------------------- |
| Linux / WSL2         | `./scripts/linux/setup.sh`    | `./scripts/linux/setup-cn.sh`    |
| macOS                | `./scripts/macos/setup.sh`    | `./scripts/macos/setup-cn.sh`    |
| Windows (PowerShell) | `.\scripts\windows\setup.ps1` | `.\scripts\windows\setup-cn.ps1` |

### 2. Start Curio

**For your first run, use the foreground command below.** Your browser opens `https://localhost:8000/` (if the port is busy, use the address printed in the terminal). Press Ctrl+C to stop.

| Platform     | Foreground                    | Background                            | Stop background service        |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

- The root URL opens the product overview. Bookmark `/app` on the same site to open the workspace directly. You’ll be asked to sign in if your session has expired.
- Data is stored in `~/.curio-local/instance` by default.
- The launcher sets up and renews a local HTTPS certificate automatically. Your OS may show a one-time security prompt. Manually configured certificates take precedence. See the [backend guide](app/backend/README.md).
- This version is still being verified. Do not point it at data you rely on, and keep any external authentication in place.

#### Development mode

The commands above run production mode. While editing code, use development mode instead: Vue and style changes appear instantly, and the Python backend restarts automatically when the current task finishes.

| Platform | Start | Stop |
| --- | --- | --- |
| Linux / WSL2 | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

- Both modes **share the same data**, so saving, deleting and model calls in development mode are real. Stop the current mode before switching and keep `CURIO_DATA` unchanged.
- The local development address is `https://curio-dev.localhost:8100/`; sign in with your existing account.
- To preview only the interface, run `pnpm dev` in `app/frontend` with [mock data](app/frontend/README.md). No need to stop the service.

### 3. Create the administrator and invite others

**Create the administrator**: On first start, the terminal shows an initialization code valid for 10 minutes. Open the local address on the service computer, click “登录 / 注册” (Sign in / Register) in the upper right, enter the code and create the single administrator account. See [account setup](app/backend/README.md#认领与会话) if the code expires or is lost.

**Sign in**: Use your email and password. Select "保持登录" (stay signed in) to renew automatically on that device, and manage your devices under "我的账号" (my account).

**Invite others** (skip this for personal use):

1. The administrator turns on the automatic sandbox under Settings → Security.
2. Under User management, enable regular user registration and sign-in.
3. Generate a single-use invitation code and share it privately.

Turning regular access off signs out all regular users and cancels unused invitation and password-reset codes. Their data stays in place.

### 4. Connect an AI service

In Settings → Harness settings, choose a service. Setup has two steps:

1. **The administrator installs the program** under "程序管理" (program management). Curio checks compatibility in an isolated environment. When ready, enable the program for everyone. Everyday use requires no separate testing service.
   - **一键安装 (one-click install, recommended)**: Curio installs an approved version, labeled "由 Curio 管理" (managed by Curio). You can do this from a phone or another computer.
   - **使用已有程序 (use an existing program)**: Select "检测服务电脑程序" or enter the path on the service computer. Confirm that you trust the source. To recover an older selection, choose "重新检测并使用" (check and use again). Where available, "换用推荐版" switches to a compatible managed release while keeping the original program.
2. **Everyone connects their own account**: Enable the program for yourself, add your account or key under "我的连接" (my connections), and choose a default model. Curio never uses accounts already signed in on the service computer or anyone else's credentials.

**Everyday use**:

- New conversations reuse your last service, model and reasoning effort, so you can just send. To switch, click the service name next to the input box.
- Tool approvals start in automatic mode without a first-use prompt. In Settings → Models and search → Tool permissions, select manual approval to review each permission request from the Harness. Changes apply to new tasks. If the only grant would be permanent, Curio asks you first. Automatic approval can let a project modify real files and run commands.
- Being listed does not guarantee a model has quota. Testing a connection and asking questions may incur charges, even for requests already sent before you disconnect.
- Without a service, you can still read history and edit drafts.

**Need a proxy?** Set `HTTPS_PROXY` or `HTTP_PROXY` in a terminal and start Curio from it. All accounts' AI requests then [use the proxy](app/backend/src/isolation/README.md#继承主机代理). Restart after changing it. On WSL, make sure the proxy is reachable from that distribution.

#### Using Codex

The administrator prepares the Codex program (with its adapter and Node). Each person signs in with their own ChatGPT subscription or uses their own OpenAI API key.

- **On the service computer**: Open the local address, go to "设置 → Codex → 我的连接", choose "登录 Codex", then continue and confirm "开始授权". The official sign-in page opens; if the popup is blocked, use "手动打开登录页".
- **On a public domain** (or if local port 1455 is busy): Use [device code login](https://developers.openai.com/codex/auth/). Enable it under Settings → Security in your ChatGPT account first. Only enter the code on the official page, and never share it.
- **If the browser cannot reach the callback** (for example, WSL port forwarding is unavailable): Cancel, add the connection again and choose "改用设备码登录" (use device code instead). There is no need to open port 1455 to the internet.

#### Using OpenCode

Choose free models, OpenCode account sign-in, a Console key, a supported provider key, or an OpenAI-compatible service approved by the administrator. Custom services must be approved by the administrator on the service computer first.

#### Using Antigravity

If Antigravity is already signed in to Google on the server, the administrator can enable native reuse under Settings → Harness settings → Antigravity. Once the Google subscription shows a model count, choose a model in chat. Only that administrator can use this sign-in.

For a separate login, add a connection under Settings → Harness settings → Antigravity → Connections and choose Google sign-in. Authorize on Google's page, then paste the full address of the resulting page back into the original Curio tab. Keep that one-time link private.

For separate sign-in, use a personal account with exactly one active plan. You can add a Gemini API key separately. Curio never switches to it automatically. The multi-user integration passed chat and search tests with the real CLI and simulated services. [Live subscription and combined attachment and search checks](docs/技术验证/Antigravity接入验证.md#账号版-google-订阅) are pending.

#### Using DeepSeek Harness

On **native Linux or WSL2 x86_64** with glibc 2.28 or later and a supported signed release, administrators can choose one-click installation. The official package includes its own runtime. Elsewhere, choose an existing npm installation and Node on the service computer. Each person adds their own connection: an official subscription (authorized once on the service computer, then usable on all devices), an official API key, or an approved custom OpenAI Chat or Anthropic Messages service.

#### Updating programs

Curio reads the [compatible version ranges and verified combinations](app/backend/src/harness_versions/accepted.json) from the checkout at startup. Native Linux and WSL2 share these ranges on x86_64. A fresh clone needs no private acceptance reports. Select or install the program and connect your own account as usual.

When no questions or sign-ins are in progress, administrators can choose "更新版本" (update), "回退版本" (roll back) or "卸载程序" (uninstall) for programs managed by Curio. For an existing program, "解除关联" (unlink) disconnects it and keeps the original files. Disabling a service globally stops everyone's running tasks for it, but keeps personal settings, connections and history.

## FAQ

<details>
<summary><b>How do I use it from a phone or another computer?</b></summary>

Set up a public HTTPS domain through the dedicated tunnel. Direct LAN IP access is not supported, and never share the local entrance's port. Keep external authentication enabled until [release verification](docs/技术验证/多用户管理与身份认证系统验证方案.md) is complete.

</details>

<details>
<summary><b>Do I need to restart after editing code?</b></summary>

In production mode, stop and run the launcher again. In development mode, the frontend updates instantly and the backend restarts when idle. Restart fully after changing dependencies, environment variables or launcher settings.

</details>

<details>
<summary><b>Why can't I sign in to Codex on Windows?</b></summary>

Native Windows has not passed the account isolation checks yet. Use WSL2 instead: prepare the program and sandbox in the same distribution and sign in within Curio. Do not mount Windows login folders into the program environment.

</details>

<details>
<summary><b>Where is my data stored? Can I back it up?</b></summary>

By default in `~/.curio-local/instance`. Set `CURIO_DATA` to use another directory or before enabling public access. Keep protected offline backups and test upgrades on a separate copy.

</details>

> [!NOTE]
> The macOS scripts have not been fully verified on real hardware. If you use both Windows and WSL2, keep a separate copy of the code for each.

## Documentation

Most project documents are written in Chinese.

| To learn about                              | Read                                                 |
| ------------------------------------------- | ---------------------------------------------------- |
| Product positioning and scope               | [Product requirements](docs/产品设计/产品需求文档.md) |
| Overall architecture                        | [System design](docs/系统设计/系统总体设计.md)        |
| Backend: startup, Harness integration, checks | [app/backend/README.md](app/backend/README.md)      |
| Frontend: mock mode, layout, commands       | [app/frontend/README.md](app/frontend/README.md)      |
| Multi-user and account design               | [Multi-user PRD](docs/产品设计/多用户管理与身份认证系统PRD.md) |
| Full documentation index                    | [docs/AGENTS.md](docs/AGENTS.md)                      |
| Current progress and known issues           | [Project status](docs/docs-for-agents/项目状态.md)    |

## Tech Stack

- **Frontend**: Vue 3, TypeScript, Pinia, Vue Router, Tailwind CSS v4, shadcn-vue, Vite
- **Backend**: Python 3.12, FastAPI, SQLAlchemy, Alembic, SQLite
- **AI services**: Codex, OpenCode, Antigravity, DeepSeek Harness and an offline mock (Fake) Harness

## Contributing

Issues and pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow, commit conventions and verification commands.

## License

Curio is open source under the [GNU Affero General Public License, version 3 only](LICENSE.txt) (`AGPL-3.0-only`). You may use it commercially, modify it and redistribute it under the license terms. See [NOTICE](NOTICE) for copyright and licensing information.

If you modify Curio and run it as a network service, section 13 requires you to prominently offer all remote users free access to the complete source code of the running version, for example through a download link in the interface that includes your changes and the necessary build and installation scripts.

Earlier releases keep the licenses they shipped with. Third-party dependencies and assets keep their own licenses. See [third-party notices and license texts](THIRD_PARTY_NOTICES.md).

Copyright 2026 H-Major
