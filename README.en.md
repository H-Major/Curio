<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="88" height="88" />
  <h1>Curio</h1>
  <p><strong>Use Codex, OpenCode, Antigravity and DeepSeek Harness from your browser</strong></p>
  <p>Branch from a sentence, switch tools mid-conversation and run tests. Check the results and dictate a follow-up from your phone.</p>
  <p>
    <a href="CHANGELOG.md"><img alt="Version 0.3.11" src="https://img.shields.io/badge/version-0.3.11-green.svg" /></a>
    <a href="LICENSE.txt"><img alt="License AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <a href="#quick-start"><img alt="Host Linux and WSL2" src="https://img.shields.io/badge/Host-Linux%20%7C%20WSL2-5365B9.svg" /></a>
    <a href="#access-from-other-devices"><img alt="Web access on Windows, macOS, Linux and mobile" src="https://img.shields.io/badge/Web-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Mobile-167D83.svg" /></a>
    <br />
    <a href="#3-choose-a-harness"><img alt="Codex" src="https://img.shields.io/badge/Codex-20262E.svg" /></a>
    <a href="#3-choose-a-harness"><img alt="OpenCode" src="https://img.shields.io/badge/OpenCode-544F68.svg" /></a>
    <a href="#3-choose-a-harness"><img alt="Antigravity" src="https://img.shields.io/badge/Antigravity-7249C5.svg" /></a>
    <a href="#3-choose-a-harness"><img alt="DeepSeek Harness" src="https://img.shields.io/badge/DeepSeek%20Harness-3169DD.svg" /></a>
    <a href="docs/系统设计/专题设计/ACP协议代理.md#统一入口"><img alt="Agent Client Protocol" src="https://img.shields.io/badge/Protocol-ACP-5865C0.svg" /></a>
    <br />
    <a href="app/backend/README.md"><img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB.svg?logo=python&amp;logoColor=white" /></a>
    <a href="app/backend/README.md"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-00877D.svg?logo=fastapi&amp;logoColor=white" /></a>
    <a href="app/backend/README.md"><img alt="SQLite" src="https://img.shields.io/badge/SQLite-155A82.svg?logo=sqlite&amp;logoColor=white" /></a>
    <a href="app/frontend/README.md"><img alt="Vue 3" src="https://img.shields.io/badge/Vue-3-29865F.svg?logo=vuedotjs&amp;logoColor=white" /></a>
    <a href="app/frontend/README.md"><img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6.svg?logo=typescript&amp;logoColor=white" /></a>
    <a href="app/frontend/README.md"><img alt="Vite 6" src="https://img.shields.io/badge/Vite-6-7053BE.svg?logo=vite&amp;logoColor=white" /></a>
    <a href="app/frontend/README.md"><img alt="Tailwind CSS 4" src="https://img.shields.io/badge/Tailwind%20CSS-4-087C9A.svg?logo=tailwindcss&amp;logoColor=white" /></a>
  </p>
  <p>
    <a href="README.md">简体中文</a> · <b>English</b>
  </p>
  <p>
    <a href="#quick-start">Quick start</a> ·
    <a href="#features">Features</a> ·
    <a href="#access-from-other-devices">Other devices</a> ·
    <a href="#faq">FAQ</a> ·
    <a href="CHANGELOG.md">Changelog</a> ·
    <a href="#documentation">Documentation</a>
  </p>
</div>

**Curio is an open-source AI workspace you can host yourself.** It runs the AI tools on your computer and puts a file editor, terminals and Git alongside your conversations. You can also drop in a document and ask the agent to combine it with web research in a downloadable report.

## Features

### One question, several lines of inquiry

> My search box sends a request on every keystroke. How can I cut down on requests?

Suppose Codex suggests “**Debounce** the input and search **300 ms** after the last keystroke.” Highlight either phrase and choose **New branch** (新建分支) to explore it.

```text
Search box requests
├── Debounce → When would throttling work better?
│   └── Text composition → How do I wait for someone to finish typing in Chinese?
└── 300 ms → How many more requests would we send at 200 ms?
```

Want a second opinion? Go back to the original conversation, pick OpenCode in the message box and ask “What if an older request finishes last?” When you send, Curio starts a branch from the last completed reply. Each branch inherits the conversation up to that point. You can return to the original thread and keep working with Codex.

On a desktop, read the source and the follow-up side by side. Preview the whole tree in the overview and double-click a branch to open it. The sidebar can show the tree or a flat list sorted by recent activity.

### Work directly in your repository

As the administrator, choose a project directory so the agent can use the tools already installed on the host. Try asking “Debounce the search box, handle text composition and add a test for responses arriving out of order.”

| Task | How to do it |
| --- | --- |
| Follow the agent’s work | Expand the execution details below a reply to see the plan, commands and diffs. Click a filename to open it. Respond to approval requests right in the conversation. |
| Make an edit | Find changed files by their Git colors, edit source code or check tasks in Markdown preview. Press Ctrl+S or ⌘+S to save. |
| Run a server and tests | Open multiple terminals. Start a long command in the background, close the tab and check its output from another device. |
| Try two implementations | Review diffs and commit history in the Git panel. Conversation branches share the project directory. To try another approach in parallel, create a Git worktree and open it as a separate project. |

### Dictate questions and download results

- **Voice input.** The administrator downloads the speech model once under Settings → Input (设置 → 输入). Hold to dictate for up to two minutes on a phone or computer. The host CPU transcribes as you speak. Release to insert the text at the cursor, then edit and send.
- **Files and web search.** Drop files into a new chat, paste screenshots or use **+** to attach documents. Ask the agent to combine your material with web research in the same reply. Move related chats into a project whenever you like.
- **Files by reply version.** Each standalone chat or conversation in a regular project gets its own working directory. Download a file from the reply that produced it. If you revise a report and reuse its filename, the earlier reply still has the original copy.

## Quick start

For your own installation, use the **setup code** printed on first launch to create the administrator account. To join an existing site, use an **invitation code** from its administrator. If you received a demo link, open it and select **Enter demo** (进入体验区).

### Prerequisites

Use a regular user account on **x86_64 Linux or WSL2**. On Windows, install Curio and your AI tools in the same WSL2 distribution. Other computers, tablets and phones [connect through a browser](#access-from-other-devices).

Start with Git, Bash 4.3+, curl, tar, gzip, sha256sum and setsid. The setup script downloads Python 3.12, uv, Node.js and pnpm and checks the [sandbox requirements](app/backend/src/isolation/README.md#运行条件).

### 1. Install and start Curio

```bash
git clone https://github.com/H-Major/Curio.git
cd Curio
./scripts/linux/setup.sh
./scripts/linux/dev.sh
```

For download mirrors in mainland China, replace the third line with `./scripts/linux/setup-cn.sh`.

The launcher sets up local HTTPS and opens `https://localhost:8000/`. If the port is busy, use the URL printed in the terminal. Switch between desktop and mobile previews on the home page. Select **关闭动画** to pause the tour and try the search box example yourself.

### 2. Create the administrator account

On the host, click **登录 / 注册** at the top right. Enter the setup code from the terminal, your email and a password. The code lasts 10 minutes. To get a fresh one, stop Curio with Ctrl+C and run `./scripts/linux/dev.sh` again. Bookmark `/app` on your site to go straight to the workspace.

<a id="4-connect-a-service"></a>

### 3. Choose a harness

A harness is the program that calls the model, works with files and runs commands. On startup, Curio looks for compatible programs in the background and connects the administrator’s existing sign-ins, subscriptions and API keys. **If a model is already available in the message box, select it and start chatting.**

Go to **设置 → Harness 设置** and select a harness. Under **程序管理**, the administrator can install a program (一键安装) or pick an existing one (使用已有程序), then enable it for the site (全局启用). For an enabled program, select **添加连接** to sign in or add a key.

| Harness | Connection options |
| --- | --- |
| [Codex](#using-codex) | ChatGPT subscription or OpenAI API key |
| OpenCode | OpenCode Free, an OpenCode account, workspace key, provider API key or custom service |
| Antigravity | Google subscription or Gemini API key. When signing in separately with Google, paste the full redirect URL back into Curio. |
| DeepSeek Harness | DeepSeek subscription, official API key or custom service. Authorize subscriptions on the host, then use them on your other devices. |

Administrators can manage local sign-ins (本机原生复用), update programs or roll back versions in each harness’s settings. Add approved custom service addresses under **设置 → 安全**.

### 4. Ask your first question

Open **新聊天**, choose a harness and model, and try the [search box question](#one-question-several-lines-of-inquiry). Highlight a phrase to start a branch or right-click a reply to branch from the whole answer.

Select the harness name or icon to change the model, reasoning effort and reply length. Each project remembers the last harness and the model and effort you used with each tool. Select **+** to check remaining context and any available quota information.

### 5. Open a development project

1. As administrator, click **+** next to **项目**. Under **工作目录**, click **浏览** to pick a repository or create a directory. Leave it blank for a regular project. For an existing project, choose **… → 工作目录**.
2. Ask “Read the project guide, find the search box and show me which files to change.” Click the directory next to the message box to open the file editor, terminals and Git panel.
3. To review individual tool requests, select **手动审批** under **设置 → 模型与搜索 → 工具权限**. This takes effect on the next message. The default automatic approval mode allows tools to edit files and run commands directly.

Development commands inherit the file permissions of the system account running Curio. You can set up a [separate development account](docs/系统设计/专题设计/管理员开发项目.md#独立开发账号) to control access.

## Access from other devices

Start a task on a computer and use your phone to check progress, approve requests or ask a follow-up. Conversations, drafts and read status sync across devices signed in to the same account. A green dot marks a completed background reply. Red means it failed or stopped unexpectedly.

### Connect your phone

1. Prepare an HTTPS domain and an encrypted tunnel to the host. Stop the foreground service with Ctrl+C. From the repository root, run the following commands. If you use a custom data directory, keep its original absolute path on the first line.

   ```bash
   export CURIO_DATA="$HOME/.curio-local/instance"
   export CURIO_TUNNEL_PORT=8001
   ./scripts/linux/dev.sh
   ```

2. Point the tunnel to the dedicated endpoint at `http://127.0.0.1:8001`. Preserve the original Host and Origin and support HTTPS and secure WebSockets (WSS). For Cloudflare Tunnel, keep Access authentication enabled. See [tunnel configuration](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口).
3. On the host, open **设置 → 公网访问** as administrator, add your domain and enable **开放公网访问**. Open the domain in your phone’s browser and sign in with the same account.

### Invite people to their own workspaces

Enable the sandbox under **设置 → 安全**. Under **设置 → 用户管理**, turn on **开放普通用户注册、登录** and generate a one-time invitation code. Each person gets their own projects, conversations, files and model connections.

### Share a demo link

With the sandbox and public domain ready, open **设置 → 用户管理 → 体验模式**. Select the connections and models to share, enable demo mode and click **复制体验链接**.

Everyone who selects **进入体验区** shares one workspace. Visitors can view, edit and delete shared content, including each other’s drafts. Model requests use the host’s selected connections and quota. The administrator can turn off the demo or generate a new link at any time.

## FAQ

<a id="using-codex"></a>

<details>
<summary><b>How do I sign in to Codex with my ChatGPT subscription?</b></summary>

Under **设置 → Harness 设置 → Codex**, choose **添加连接 → 登录 Codex**. On the host, follow the browser sign-in flow. On a phone using the public domain, Curio offers a device code. If the local browser cannot return to Curio, cancel the sign-in, add the connection again and select **改用设备码登录**.

Before using a device code, enable device code login in ChatGPT’s security settings. Enter the code on the official sign-in page. See [proxy settings](app/backend/README.md#harness-出站代理).

</details>

<details>
<summary><b>How do I start and stop Curio after setup?</b></summary>

Run `./scripts/linux/dev.sh --silent` to start in the background and `./scripts/linux/stop.sh` to stop it. In the foreground, press Ctrl+C. Keep the same environment variables for custom data directories and tunnels when starting and stopping the service.

</details>

<details>
<summary><b>Where are conversations and files stored? How do I back them up?</b></summary>

Curio stores accounts, conversations, drafts and attachments under `~/.curio-local/instance` on the host by default. The selected model service receives your question, relevant context and the file content used for the request. Web search queries go to the search provider.

Manage personal backups under **设置 → 数据备份与恢复**. Back up development directories with their repositories. For upgrades and migrations, see [full instance backup and recovery](app/backend/README.md#账号版整机恢复).

</details>

<details>
<summary><b>How do I update a NATAPP certificate issued in WSL?</b></summary>

Open `/etc/letsencrypt/live/<domain>/` in the WSL distribution where you issued the certificate. In your NATAPP configuration, paste the full contents of `fullchain.pem` into **Certificate** and `privkey.pem` into **Private Key**. Keep the BEGIN and END lines and all line breaks. Save and check the new expiration date in your browser.

</details>

## Development and demos

The default launcher runs in production mode. When working on Curio itself, development mode adds frontend hot reload and restarts the backend when idle. Both modes share accounts and data, so stop one before switching to the other. The development site opens at `https://curio-dev.localhost:8100/`.

| Environment | Setup | Start development mode | Stop development mode |
| --- | --- | --- | --- |
| Linux / WSL2 | `./scripts/linux/setup.sh` | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS | `./scripts/macos/setup.sh` | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows PowerShell | `.\scripts\windows\setup.ps1` | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

Native Windows and macOS support for running harnesses is in development. To explore the UI with [sample data](app/frontend/README.md#快速启动), run `pnpm dev` from `app/frontend`. All three platforms have a `setup-cn` script for regional download mirrors.

## Documentation

Most project documents are in Chinese.

- [Frontend](app/frontend/README.md) · [Backend and deployment](app/backend/README.md) · [Run modes](docs/系统设计/专题设计/三种运行模式.md)
- [Automatic harness setup](docs/产品设计/Harness自动接入与依赖托管PRD.md) · [Development projects](docs/产品设计/管理员开发项目PRD.md) · [Branch context](docs/系统设计/专题设计/上下文管理.md)
- [Architecture](docs/系统设计/系统总体设计.md) · [Documentation index](docs/AGENTS.md) · [Project status](docs/docs-for-agents/项目状态.md) · [Release notes](CHANGELOG.md)

## Contributing

Share a use case or report a bug in [Issues](https://github.com/H-Major/Curio/issues), or open a pull request. See the [contributing guide](CONTRIBUTING.md) for the development workflow and checks.

## License

Curio uses the [GNU AGPLv3](LICENSE.txt) (`AGPL-3.0-only`). When serving a modified version over a network, offer users its complete corresponding source under section 13.

[Copyright notice](NOTICE) · [Third-party licenses](THIRD_PARTY_NOTICES.md) · Copyright 2026 H-Major
