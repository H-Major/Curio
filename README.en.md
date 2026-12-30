<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="88" height="88" />
  <h1>Curio</h1>
  <p><strong>An open-source, self-hosted personal AI workspace.</strong></p>
  <p>Run top AI harnesses directly. Branch any thought.<br />Write code and run tests at your desk. Check progress and speak your follow-up from your phone.</p>
  <p>
    <a href="CHANGELOG.md"><img alt="Version 0.5.0" src="docs/assets/badges/version.svg" height="28" /></a>
    <a href="LICENSE.txt"><img alt="License AGPL V3" src="docs/assets/badges/license.svg" height="28" /></a>
    <a href="#quick-start"><img alt="Platform Windows, Linux, WSL and macOS" src="docs/assets/badges/platforms.svg" height="28" /></a>
    <a href="docs/系统设计/专题设计/ACP协议代理.md#统一入口"><img alt="Agent Client Protocol" src="docs/assets/badges/acp.svg" height="28" /></a>
    <br />
    <a href="app/backend/README.md"><img alt="Python 3.12" src="docs/assets/badges/python.svg" height="28" /></a>
    <a href="app/backend/README.md"><img alt="FastAPI" src="docs/assets/badges/fastapi.svg" height="28" /></a>
    <a href="app/frontend/README.md"><img alt="Vue 3" src="docs/assets/badges/vue.svg" height="28" /></a>
    <a href="app/frontend/README.md"><img alt="Vite 6" src="docs/assets/badges/vite.svg" height="28" /></a>
  </p>
  <p>
    <a href="README.md">简体中文</a> · <b>English</b>
  </p>
  <p>
    <a href="#quick-start">Quick start</a> ·
    <a href="app/remote/deploy/README.md#quick-deploy"><strong>Deploy or update a relay</strong></a> ·
    <a href="#features">Features</a> ·
    <a href="#access-from-other-devices">Other devices</a> ·
    <a href="#faq">FAQ</a> ·
    <a href="CHANGELOG.md">Changelog</a> ·
    <a href="#documentation">Documentation</a>
  </p>
</div>

> **[Deploy or update a relay](app/remote/deploy/README.md#quick-deploy)**　Run from the source checkout. Enter your SSH destination, public domain or IP, login method and certificate choice. Updates use your current checkout and preserve the existing configuration and accounts.
>
> ```bash
> uv run --no-project --python 3.12 python app/remote/deploy/deploy.py  # Install
> uv run --no-project --python 3.12 python app/remote/deploy/deploy.py --update  # Update
> ```

Curio brings the leading AI coding tools (harnesses) on your computer together in one unified web workspace—running **Codex**, **OpenCode**, **Antigravity**, and **DeepSeek Harness** directly with your existing subscriptions and API keys. Chat, edit files, run terminals, and review Git diffs in a single flow—or drop in a document, pair it with web search, and turn research into a finished report. Everything runs on your own machine.

## Download Curio v0.5.0

Download the [v0.5.0 stable release](https://github.com/H-Major/Curio/releases/tag/v0.5.0) below. Stop Curio and back up your instance before upgrading. For cross-device messaging, update all participating computers and your self-hosted relay. In the v0.5.0 desktop window, open **设置 → 检查更新** to check for updates or turn off automatic downloads, which are enabled by default. In a local browser, check for updates under **设置 → 本地访问密码**.

| Platform | Recommended | Other formats |
| --- | --- | --- |
| Windows x64 | [![Installer EXE](https://img.shields.io/badge/Installer%20EXE-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.0/Curio-0.5.0-windows-x64-setup.exe) | [![Portable ZIP](https://img.shields.io/badge/Portable%20ZIP-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.0/Curio-0.5.0-windows-x64-portable.zip) |
| macOS 14+ · Apple Silicon | [![DMG](https://img.shields.io/badge/DMG-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.0/Curio-0.5.0-macos-arm64.dmg) | |
| Linux x86_64 | [![AppImage](https://img.shields.io/badge/AppImage-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.0/Curio-0.5.0-linux-x86_64.AppImage) | [![Debian · Ubuntu DEB](https://img.shields.io/badge/Debian%20%C2%B7%20Ubuntu%20DEB-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.0/Curio-0.5.0-linux-amd64.deb) [![tar.gz](https://img.shields.io/badge/tar.gz-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.0/Curio-0.5.0-linux-x86_64.tar.gz) |

## Features

### Leading harnesses. Ready out of the box.

Stop juggling separate clients for every model. Curio drives multiple mainstream AI tools (harnesses) on your computer directly, all inside one workspace.

- **Four mainstream harnesses, natively integrated.** Run **Codex**, **OpenCode**, **Antigravity**, and **DeepSeek Harness**—install in one click or reuse the programs already on your machine.
- **Bring your own subscriptions and keys.** Connect your existing ChatGPT, Google, DeepSeek, or OpenCode subscriptions alongside official or custom API keys—no duplicate billing, no wrapper lock-in.
- **Mix, match, and hand off seamlessly.** Switch harnesses mid-conversation to get a second opinion on the same problem. Each project remembers your preferred harness and model automatically.

### One question. Every direction.

Linear chat wasn’t built for nonlinear thinking. Highlight any phrase in a reply to branch off and dig deeper—without ever losing the main thread.

> “My search box fires a request on every keystroke. How should I optimize it?”

Say Codex suggests **debouncing** the input for **300 ms**. Highlight either phrase and explore every angle in parallel:

```text
Search box requests
├── Debounce → Why not throttle instead?
│   └── IME input → How do I wait until composition finishes?
└── 300 ms → How many more requests would 200 ms send?
```

- **Switch harnesses, gain perspective.** Return to the original thread, switch from Codex to OpenCode to ask about race conditions, and Curio automatically branches from the last reply. Full context carried over; original thread untouched.
- **See the forest and the trees.** Compare parent and child branches side by side on desktop, zoom out to a full tree overview, or toggle the sidebar between tree view and recent activity.

### Code, terminals, and Git. All in one view.

Point Curio at a local repository and put your machine’s full toolchain to work—reading source files, making edits, and running tests right inside the conversation.

- **Complete transparency.** Live plans, command output, and color-coded diffs appear right below each reply. Click any filename to jump straight to the source, and approve tool actions in place.
- **Edit on the spot.** Files are color-coded by Git status—edit source code directly or check off tasks in Markdown preview.
- **Terminals that stay with you.** Run servers and long tests across multiple background terminals. Close the tab, pick up another device, and watch the output keep streaming.
- **Room to experiment.** Inspect line-by-line Git diffs and commit history without switching windows. Want to test two approaches at once? Spin up a Git worktree and run them in parallel.

### Speak your mind. Keep every draft.

- **Hold to speak. Transcribe locally.** Download the speech model once in Settings to dictate on desktop or mobile. Transcription runs right on your host machine—your voice never leaves your hardware.
- **Attach files. Search the web.** Drop in documents or paste screenshots, and let the AI combine your material with live web search in a single turn.
- **Every version, preserved.** Files generated by the AI stay tied to the reply that created them. Revise a report under the same filename as many times as you like—earlier drafts remain one click away.

## Quick start

### Prerequisites

Run as a regular user on **Windows x64, x86_64 Linux or WSL2**. Native Windows runs without WSL. Other devices can [connect through a browser](#access-from-other-devices).

On Linux or WSL2, make sure Git, Bash 4.3+, curl, and standard system utilities (`tar`, `gzip`, `sha256sum`, `setsid`) are available. The setup script installs Python 3.12, uv, Node.js, and pnpm automatically for the [native runtime](app/backend/src/isolation/README.md#运行条件).

### 1. Install and start

On Windows x64, run these commands in PowerShell from the repository root. For mirrors in mainland China, use `.\scripts\windows\setup-cn.ps1` for the first step.

```powershell
.\scripts\windows\setup.ps1
.\scripts\windows\dev.ps1
```

On Linux or WSL2, use Bash.

```bash
git clone https://github.com/H-Major/Curio.git
cd Curio
./scripts/linux/setup.sh
./scripts/linux/dev.sh
```

For download mirrors in mainland China, replace the third line with `./scripts/linux/setup-cn.sh`.

The launcher opens `http://localhost:8000/app` by default. If the port is busy, use the address printed in the terminal. HTTP opens the workspace directly. The HTTPS landing page includes an interactive demo.

All platforms default to `CURIO_REQUIRE_HARNESS_ACCEPTANCE=off`. Available local programs can be enabled without a passing compatibility report. Set it to `on` and restart to restore the previous acceptance checks.

### Connect your computers

**Upgrading** requires re-registration for legacy anonymous relay accounts. Your local password and workspace are preserved. See the [upgrade notes](CHANGELOG.md).

Select the computer icon in the upper left, then **添加连接** to open **设置 → 远程连接**. Confirm `https://relay.curio.net.cn` or choose a trusted [self-hosted relay](app/remote/deploy/README.md). Register with an invitation unless the relay has opened a limited number of places, then sign in with the same relay username and password on each device. Signing in on a computer enables incoming connections from devices on the same account by default. Select the computer in the list or web portal. For outgoing connections only, turn off **允许其他设备连接本机**. A relay can read forwarded content. Pausing keeps your session. Signing out clears it. For source installs, [build the matching agent and relay](app/remote/README.md).

### Choose HTTP or HTTPS

All platforms use `CURIO_HTTPS` for production and development. The default (`off`) serves HTTP and WS on loopback only, skips certificate management, and disables the legacy LAN and tunnel listeners. Set `$env:CURIO_HTTPS = "on"` in PowerShell or `export CURIO_HTTPS=on` in Bash before starting Curio to use HTTPS and WSS with automatically managed local certificates.

The legacy single-host option requires an explicitly configured [dedicated listener](app/backend/README.md#开发模式公网联调), an HTTPS reverse proxy on the host or an encrypted tunnel, a registered domain, and the remote access switch. To change protocols, stop the service and restart with the same `CURIO_DATA`. Your account, conversations, files, and settings are preserved. You may need to sign in again.

### 2. Open the workspace

Local HTTP opens the workspace directly. You can set a local access password in **设置 → 本地访问密码**. HTTPS requires that password at `/app`. Set it on the host if needed. Upgrading clears the local login email and preserves your password and workspace. The relay has its own username and password.

> **Use HTTPS on shared computers.** Switching back to HTTP restores passwordless access even if a password is set. Other users and programs that can reach the loopback port can obtain administrator access, including file and terminal access. Never forward this port.

Once discovery finishes, confirm your Harness, model and reasoning effort to open a new chat. Bookmark /app to return to the workspace.

> Each site has one administrator and a shared demo identity. Review the selected models and issue a fresh demo link after an upgrade.

<a id="4-connect-a-service"></a>

### 3. Connect mainstream harnesses

On startup, Curio discovers compatible programs in the background and connects the administrator’s existing sign-ins, subscriptions, and API keys—**if a model is already ready in the message box, pick it and start chatting.** To add more harnesses, open **设置 → Harness 设置**, install a program or select an existing local installation, enable it, and add a connection:

| Harness | Connection options |
| --- | --- |
| [Codex](#using-codex) | ChatGPT subscription / OpenAI API key |
| OpenCode | OpenCode Free / OpenCode account / workspace key / provider API key / custom endpoint |
| Antigravity | Google subscription / Gemini API key |
| DeepSeek Harness | DeepSeek subscription (authorized on host, usable across devices) / official API key / custom endpoint |

Manage updates and version rollbacks on each harness’s settings page. Curio discovers local connections automatically. Toggle individual sources or select **刷新来源** to refresh them. To save an independent copy, choose **添加连接 → 从本机导入** on the service computer. For OpenCode and DeepSeek Harness, enter an HTTPS base URL, model ID and optional API key under **添加连接 → 自定义服务**. Use **替换连接** to change the address.

### 4. Start chatting—or open a repository

- **Explore with branches:** Open **新聊天**, choose an engine and model, and ask away. Highlight any phrase—or right-click a reply—to spin off a branch. Each project remembers your preferred harness, model, and reasoning effort.
- **Work in a local repo:** Create a project and point it to a local directory to unlock the file explorer, terminals, and Git panel. Tools run automatically by default; switch to manual approval under **设置 → 模型与搜索 → 工具权限** whenever you want to review each action. For stricter file isolation, configure a [dedicated development account](docs/系统设计/专题设计/管理员开发项目.md#独立开发账号).

## Access from other devices

> **Start at your desk. Continue from anywhere.**
> Sign in with the same account and your conversations, drafts, and unread indicators stay in sync across devices. Kick off a job on your desktop, then check progress, approve requests, or dictate a follow-up from your phone.

### Connect your phone

1. Prepare an HTTPS domain and an encrypted tunnel to your host. Stop the foreground service with `Ctrl+C`, then run from the repository root (keep your custom data directory path on the first line if you changed it):

   ```bash
   export CURIO_DATA="$HOME/.curio-local/instance"
   export CURIO_HTTPS=on
   export CURIO_TUNNEL_PORT=8001
   ./scripts/linux/dev.sh
   ```

2. Point the tunnel to the [dedicated endpoint](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口) at `http://127.0.0.1:8001`, preserving the original `Host` and `Origin` headers with HTTPS and WebSocket (WSS) support. Keep Access authentication enabled when using Cloudflare Tunnel.
3. On the host, open **设置 → 公网访问** to add your domain and enable public access. Open the domain on your phone and sign in.

### Share a demo link with people you fully trust

Once the public domain is ready, open **设置 → 体验模式**, choose the connections and models to share, enable demo mode and copy the link. Reset the link or disable the demo to revoke access.

> Visitors share a workspace and can view, edit and delete its contents. They use your model quota. Curio blocks access to project directories, terminals, Git and sensitive settings through the demo interface. **System instructions cannot restrict the OS permissions of a native tool.** Only share privately with people you fully trust.

## FAQ

<a id="using-codex"></a>

<details>
<summary><b>How do I sign in to Codex with a ChatGPT subscription?</b></summary>

Open **设置 → Harness 设置 → Codex** and select **添加连接 → 登录 Codex**. On the host, sign in through your browser; on mobile over a public domain, Curio walks you through device code login. If the local browser cannot redirect back, cancel and retry with **改用设备码登录**.

The backend honors proxy environment variables and can use manual Windows and macOS HTTPS proxies with dual-stack Fake-IP DNS. Enable device code login in your ChatGPT security settings before using a device code. See [proxy settings](app/backend/README.md#harness-出站代理) if you route traffic through a proxy.

</details>

<details>
<summary><b>How do I start and stop Curio day to day?</b></summary>

On Linux and WSL2, source setup adds `curio` without replacing an existing command. It opens the running instance in your browser using its mode, port and protocol, or starts production in the background. If `~/.local/bin` is outside PATH, run `./scripts/linux/open-curio.sh`.

Run `./scripts/linux/dev.sh --silent` to start in the background and `./scripts/linux/stop.sh` to stop. In the foreground, press `Ctrl+C`. Use the same environment variables when starting and stopping a custom data directory or tunnel.

</details>

<details>
<summary><b>Where is my data stored, and how do I back it up?</b></summary>

Accounts, conversations, drafts, and attachments live on your host under `~/.curio-local/instance` by default. Prompts, relevant context, and attached file contents are sent to your chosen model provider; web search queries go to the search provider.

Manage personal backups under **设置 → 数据备份与恢复** and back up development directories alongside their repositories. For full upgrades or migrations, see [full instance backup and recovery](app/backend/README.md#账号版整机恢复).

</details>

<details>
<summary><b>How do I update a NATAPP certificate issued in WSL?</b></summary>

Open `/etc/letsencrypt/live/<domain>/` in the WSL distribution where you issued the certificate. Paste the full contents of `fullchain.pem` into **Certificate** and `privkey.pem` into **Private Key** in your NATAPP settings—keeping the BEGIN/END lines and line breaks intact—then save and verify the new expiration date in your browser.

</details>

## Development and demos

The default launcher runs in production mode. When developing Curio itself, development mode enables frontend hot reload and automatic backend restarts when idle. Both modes share accounts and data, so stop one before starting the other. The dev server defaults to `http://curio-dev.localhost:8100/` and uses HTTPS on the same host and port when enabled.

| Environment | Setup | Start development mode | Stop development mode |
| --- | --- | --- | --- |
| Linux / WSL2 x86_64 | `./scripts/linux/setup.sh` | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS ARM64 | `./scripts/macos/setup.sh` | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows x64 PowerShell | `.\scripts\windows\setup.ps1` | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

Deployment targets are x86_64 Linux, WSL2 and Windows, plus ARM64 macOS. All Windows versions and editions share one verification process. Windows x64 and macOS ARM64 support native chat, local connection reuse and local development projects. Check the release notes for the DMG signing and notarization status. To explore the interface with [sample data](app/frontend/README.md#快速启动), run `pnpm dev` inside `app/frontend`. All three platforms include a `setup-cn` mirror script.

See the [Windows release record](docs/docs-for-agents/开发日志/2026-12-27-39-Windows原生放行.md) for the verified combinations and remaining coverage.

**[Desktop window](app/desktop/README.md)** opens by default on Windows x64 and falls back to the browser if unavailable. Use `.\scripts\windows\dev.ps1 -Open browser` to open the browser directly. On macOS 14 or later with Apple Silicon, double-click the installed app to open the native window. When running from source, use `./scripts/macos/dev.sh --open desktop`. Closing the window keeps the service running.

## Documentation

Most project documents are in Chinese.

- [Frontend](app/frontend/README.md) · [Backend and deployment](app/backend/README.md) · [Run modes](docs/系统设计/专题设计/三种运行模式.md)
- [Automatic harness setup](docs/产品设计/Harness自动接入与依赖托管PRD.md) · [Development projects](docs/产品设计/管理员开发项目PRD.md) · [Branch context](docs/系统设计/专题设计/上下文管理.md)
- [Architecture](docs/系统设计/系统总体设计.md) · [Documentation index](docs/AGENTS.md) · [Project status](docs/docs-for-agents/项目状态.md) · [Release notes](CHANGELOG.md)

## Contributing

Share a workflow, report a bug in [Issues](https://github.com/H-Major/Curio/issues), or open a pull request. See the [contributing guide](CONTRIBUTING.md) for development standards and verification steps.

## License

Curio is licensed under [GNU AGPLv3](LICENSE.txt) (`AGPL-3.0-only`). If you serve a modified version over a network, you must provide users with the complete corresponding source under section 13.

[Copyright notice](NOTICE) · [Third-party licenses](THIRD_PARTY_NOTICES.md) · Copyright 2026 H-Major
