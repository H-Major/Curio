<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree · 好奇树</h1>
  <p><strong>本地运行的非线性 AI 工作台：划词即开分支，多线并行深入，脉络始终清晰。</strong></p>
  <p>
    <img alt="License" src="https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg" />
    <img alt="Version" src="https://img.shields.io/badge/version-0.2.5-green.svg" />
    <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg" />
    <img alt="Python" src="https://img.shields.io/badge/python-3.12-3776AB.svg" />
    <img alt="Vue" src="https://img.shields.io/badge/vue-3-42b883.svg" />
  </p>
  <p>
    <a href="README.en.md">English</a> | <b>简体中文</b>
  </p>
  <p>
    <a href="#快速开始">快速开始</a> ·
    <a href="#功能特性">功能特性</a> ·
    <a href="#近期更新">近期更新</a> ·
    <a href="#常见问题">常见问题</a> ·
    <a href="#文档">文档</a> ·
    <a href="#参与贡献">参与贡献</a>
  </p>
</div>

---

## 简介

调研陌生领域、拆解技术方案、排查代码问题、推敲长文写作……向 AI 提出的复杂问题，回答里总会牵出新的子问题和线索。真实的思考过程天然是**发散的树**，而普通聊天界面只给你一条越拉越长的线：旁支一多，主线就被淹没。

CurioTree 把对话组织成树：在任意回答里**划选一段文字**，就能为它单独开一个分支深入；分支之间上下文相互隔离，多条思路可以并行推进，也能随时一键跳回原文位置。配合项目管理、文件附件与多模型配置，它适合作为研究、学习、开发、写作等各类知识工作的日常 AI 工作台。对话库保存在本机，CurioTree 本身无需注册。使用远程模型时，本次问题和所需的历史、引用或摘要会发送给你选择的服务。

## 功能特性

- **划词开分支**：选中回答中的任意文本即可就地展开新话题，原文自动高亮并保留双向跳转。
- **精准的上下文隔离**：每个分支只继承它所源自的那一段语境，不被其他支路干扰。
- **富文本渲染**：Markdown、代码高亮、数学公式、Mermaid 图表，且都支持区内划词。
- **单 / 双层视图**：左侧同时查看上一层对话，并可在上一层继续提问或再开分支。
- **全景图**：以整棵树的视角预览所有分支，快速定位与跳转。
- **文件处理**：拖拽文件到输入框上传，仅对上传后的提问及其后代分支可见。
- **流式输出**：支持取消、重新生成（保留历史版本）、多分支并发提问与断线重连。
- **项目与对话树**　按工作主题划分项目，在左上角切换或添加项目，点击选择器右侧的「＋」直接进入「新建会话」。同一项目已有未提问的「新建会话」时会返回该会话，保留草稿。首问发送前可在输入框切换 Harness。多棵树能同时展开，拖动项目行或树根左侧的手柄排序。
- **节点管理**　「新建会话」优先使用已配置的标题辅助模型命名，未设置或生成失败时使用首问开头。根标题与树名同步，未命名子分支也可自动生成标题。右键或长按节点可改名、删除，根菜单还可将整树移到其他项目。键盘可用 Shift+F10。
- **项目归档**　从项目右侧「…」归档，再到「设置 → 已归档内容」恢复或删除。归档、删除项目及删除整树后，页面顶部提供 5 秒撤销。
- **本地数据**　项目菜单可将项目内全部可见树导出为一个 JSON，含历史版本和附件名称。文件原件和草稿留在本地，完整恢复请使用设置中的整库备份。

**旧版升级**　建议先备份，更新后重启服务并刷新已打开的页面。从尚无项目功能的旧版升级时，首次启动会把旧树放入「默认项目」，保留原链接。需要分组时从根菜单选择「移动到项目」。请勿让旧程序打开升级后的库。

## 近期更新

| 版本 | 日期 | 主要变化 |
| --- | --- | --- |
| **v0.2.5** | 2026-12-17 | 接入 OpenCode，可按连接配置模型、授权与额度；产品定位调整为通用 AI 工作台。 |
| **v0.2.4** | 2026-12-16 | 一个项目可管理多棵对话树，支持跨项目移动、归档和撤销。导出范围从单棵树改为整个项目。 |
| **v0.2.3** | 2026-12-16 | 每个节点固定使用创建时选择的 Harness。新分支预选父节点配置，模型和思考强度可单独调整。 |
| **v0.2.2** | 2026-12-15 | 支持从富文本中精确划词开分支，在设置中登录或退出 Codex。修复 PDF 预览和 Mermaid 图表样式问题。 |
| **v0.2.1** | 2026-12-14 | 提问时可添加文件附件，也可设置回答详略度。 |

[查看完整版本更新与升级说明](CHANGELOG.md)

## 快速开始

### 前置要求

- 使用 **Codex** 需要可用账号。也可选择 [OpenCode](#使用-opencode)。只体验界面可使用 Fake。
- 能联网下载依赖。其余工具（`uv`、Node.js、`pnpm`、Python 3.12、Codex ACP 适配器）由配置脚本自动补齐到仓库的 `.local/` 目录，无需 `sudo`，不修改全局环境。
- Linux / WSL2 需 Bash 4.3+、`curl`、`tar`、`gzip`、`sha256sum`、`setsid`。

### 1. 获取代码并配置环境

```bash
git clone https://github.com/H-Major/CurioTree.git
cd CurioTree
```

按操作系统执行对应脚本（中国大陆网络使用 `-cn` 镜像加速版，可重复运行）：

| 平台                  | 默认源                          | 中国大陆镜像                       |
| --------------------- | ------------------------------- | ---------------------------------- |
| Linux / WSL2          | `./scripts/linux/setup.sh`    | `./scripts/linux/setup-cn.sh`    |
| macOS                 | `./scripts/macos/setup.sh`    | `./scripts/macos/setup-cn.sh`    |
| Windows（PowerShell） | `.\scripts\windows\setup.ps1` | `.\scripts\windows\setup-cn.ps1` |

### 2. 启动并打开应用

**推荐：双击一键打开。** 服务未运行时会先在后台静默启动，再自动打开浏览器：

- **Windows**：双击 `scripts\windows\open-curiotree.vbs`
- **macOS**：双击 `scripts/macos/open-curiotree.command`
- **Linux / WSL2**：运行 `./scripts/linux/open-curiotree.sh`

**或使用命令行**（默认端口 `8000` / `5173`，被占用时自动顺延）：

| 平台         | 前台启动                      | 后台静默启动                          | 停止后台服务                   |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

启动后终端会打印 `Local:   http://127.0.0.1:5173/`，在浏览器中打开即可。前台模式按 `Ctrl+C` 停止。

> [!TIP]
> 只想先看看界面？追加 `--provider fake`（Windows 为 `-Provider fake`）即可用 Fake 模拟主服务。已单独启用的 OpenCode 仍可联网。

### 3. 选择问答服务

#### 使用 Codex

首次使用时，在**运行服务的电脑**上打开 Local 地址，点击「登录 Codex」并按浏览器提示完成授权，页面会自动检测连接。随后新建对话树，在输入框确认模型与思考强度，即可提出第一个问题。

若本机已有有效的 `~/.codex/auth.json`，页面会询问你：

- **直接复用**：直接读取本机凭据（不复制副本）。此后本机 CLI 凭据失效会影响 CurioTree。
- **新建独立凭据**：保存在数据目录的 `codex-login/`，与本机 CLI 互不影响。

浏览器未自动打开时，可点击「手动打开登录页」。回调端口不可用时会自动切换为设备授权，展示一次性授权码与「复制授权码并打开登录页」入口。

打开 **设置 → Harness 设置 → Codex**，可在「连接」页检查登录状态、配置程序路径或退出登录。退出仅影响 CurioTree，重启后保持退出状态。在「模型」页选择默认模型、思考强度和要展示的模型。

#### 使用 OpenCode

在 **设置 → 安全** 查看运行方式。默认「自动」优先使用服务所在系统的沙箱。Linux / WSL2 使用 Bubblewrap，Windows 使用 AppContainer，macOS 需要与所选程序兼容的签名组件。组件缺失且可安装时可在这里一键安装。

关闭沙箱或确认沙箱不可用时，OpenCode 仅接受本机调用。程序以当前用户权限直接运行，请只选可信程序。附件读取还需要独立隔离的解析器。已验证范围和 macOS 限制见[平台验证记录](docs/技术验证/Harness沙箱与安全设置验证.md)。

1. 在运行服务的电脑上打开 Local 地址，进入 **设置 → Harness 设置 → OpenCode → 连接**。检测不到程序时可一键安装，也可指定可信的 OpenCode 2.x 独立程序绝对路径。
2. 在 **提供商** 页点击「从本机导入」，选择服务所在系统当前用户的 OpenCode 提供商，点击「添加」。CurioTree 独立保存选中的连接，沿用原账户额度，不同步后续修改。也可手动添加 OpenCode Free、OpenCode 账户（网页授权或工作区 Key）、其他提供商或自定义 OpenAI 兼容服务。停用保留凭据和模型勾选，删除只清理本应用的连接。
3. 在 **模型** 页点击「设为默认」，选择思考强度并保存。新会话发送首问前即可在输入框选择 OpenCode。其他模型手动勾选后才出现在各个选择器中，包括标题辅助和分支摘要。
4. 每个模型旁的「档位」可以单独增删可选强度，也可以「恢复自动」。优先使用导入的档位，其次使用 OpenCode 原生目录。两者都没有时提供 `default`、`low`、`medium`、`high`、`xhigh`、`max`。不确定服务商支持哪些值时，选 `default` 沿用模型默认设置。

使用 OpenCode 2.5.1 及以上的 2.x 版本和支持工具调用的模型时，有两种用法。

- **查公开资料**　在「设置 → 模型与搜索」开启「按需联网搜索」，模型可按需将查询词发给 Exa。关闭后仍可使用远程模型。
- **读附件**　在输入框添加资料，或在子分支继承资料。该轮自动关闭搜索。读取器只读取已授权的附件，图片和扫描件靠本地 OCR 识别文字。读取到的片段会交给所选模型。可用格式以输入框为准。

免费额度有限，避免提交敏感内容。Go 超限后可能扣工作区余额，取决于 Console 的 `Use balance` 设置。Zen 按工作区余额计费，直连模型按供应商规则计费。检测到模型不代表已有权限。详见[接入与设置](docs/系统设计/专题设计/OpenCode接入与设置.md)。

## 常见问题

<details>
<summary><b>如何在手机或同一局域网的其他电脑上使用？</b></summary>

前台启动时，终端会在 `Local:` 下一行以 `Network:` 列出局域网地址，在其他设备上打开即可。登录 Codex 和管理 OpenCode 连接仍需在服务所在电脑完成。OpenCode 默认只允许本机调用，需要逐条连接开启「允许局域网使用」，并确保新任务能在系统沙箱内运行。切换为直接运行时暂停调用，保留已有授权。局域网访问沿用单用户模式，同一网络中能访问该端口的设备共享对话记录和设置，请仅在可信网络使用，并可在「设置」中随时关闭「局域网访问」。Windows 防火墙拦截时，请允许 Node.js 通过专用网络；WSL2 默认 NAT 下打印的是虚拟机地址，局域网访问请使用 Windows 原生启动器。

</details>

<details>
<summary><b>修改代码后需要重启吗？</b></summary>

开发脚本会监听 `app/backend/src/` 下的 Python 文件，保存后后端自动重启，Vite 保持运行。重载会短暂断开连接，并可能中断正在生成的回答。修改启动参数、环境变量或依赖后，请手动重启脚本。

</details>

<details>
<summary><b>Windows 上登录 Codex 失败 / 端口 1455 被占用？</b></summary>

配置与启动脚本在 Windows（含 WSL2）检测到 OAuth 回调端口 `1455` 被系统动态端口范围占用时，会弹出 UAC 提权窗口调整范围并重启 WinNAT（设置 `CURIOTREE_NO_PORT_FIX=1` 可跳过）。若仍无法回调，页面会自动回退到设备授权。如需在首次启动前手动登录，可执行：

```powershell
.\.local\windows\node\node.exe .\app\backend\node_modules\@openai\codex\bin\codex.js login
```

</details>

<details>
<summary><b>数据存放在哪里？可以备份吗？</b></summary>

数据保存在 `platformdirs` 的 CurioTree 用户数据目录，可用环境变量 `CURIOTREE_DATA` 指定其他本地目录（切勿让多个进程共享同一目录）。应用内支持手动备份与恢复；备份包含私人对话记录，请妥善保管。

</details>

> [!NOTE]
> macOS 脚本暂未经实机完整验证；同时在 Windows 与 WSL2 中使用时，请各自保留独立的工作副本。

## 文档

| 想了解                       | 阅读                                            |
| ---------------------------- | ----------------------------------------------- |
| 产品定位与功能范围           | [产品需求文档](docs/产品设计/产品需求文档.md)    |
| 系统整体架构                 | [系统总体设计](docs/系统设计/系统总体设计.md)    |
| 后端启动、问答服务接入和验证 | [app/backend/README.md](app/backend/README.md)   |
| 前端：Mock 模式、目录与命令  | [app/frontend/README.md](app/frontend/README.md) |
| 全部文档导航                 | [docs/AGENTS.md](docs/AGENTS.md)                 |
| 当前进展与已知问题           | [项目状态](docs/docs-for-agents/项目状态.md)     |

## 技术栈

- **前端**：Vue 3、TypeScript、Pinia、Vue Router、Tailwind CSS v4、shadcn-vue、Vite
- **后端**：Python 3.12、FastAPI、SQLAlchemy、Alembic、SQLite
- **AI 接入**：Codex 和 OpenCode（ACP），并提供离线 Fake 模拟 Provider

## 参与贡献

欢迎提交 Issue 与 Pull Request！开发流程、提交规范与验证命令请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

本项目基于 [PolyForm Noncommercial License 1.0.0](LICENSE) 进行**源码可用（source-available）**授权，禁止商业使用；商业用途需另行取得授权。详见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

Copyright 2026 H-Major
