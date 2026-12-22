<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="96" height="96" />
  <h1>Curio · 好奇树</h1>
  <p><strong>非线性 AI 工作台：随时开分支，接入多款 Harness，跨平台部署，多端随时访问。</strong></p>
  <p>
    <a href="LICENSE.txt"><img alt="许可证 AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <img alt="Version" src="https://img.shields.io/badge/version-0.3.2-green.svg" />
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

查资料、拆方案、排查代码、打磨长文时，一个问题往往会引出好几个新问题。思考本来就像一棵**不断分叉的树**，普通聊天框却只能把所有内容塞进一条越来越长的记录：岔题一多，主线就找不到了，模型的上下文也越来越乱。

**Curio** 让对话按树的方式生长。你可以从回答里的任意一段话或整条回答开一个分支，每个分支只带上自己需要的上下文，互不干扰。双栏对照和全景图让你随时看清自己问到了哪里。

Curio 部署在一台电脑上（下文称"服务电脑"），可以自己用，也可以邀请家人、同事一起用。每个人有自己的账号和独立工作区，并用自己的账号或 Key 连接 Codex、OpenCode、Antigravity、DeepSeek Harness 等 AI 服务。

> [!NOTE]
> 对话、草稿和附件保存在服务电脑上。提问时，问题、相关上下文和你允许读取的附件内容会发送给所选的 AI 服务；开启联网搜索时，搜索词会发送给对应的搜索服务。

## 功能特性

- **树状对话**：选中回答中的一段文字（正文、代码、公式、Mermaid 图都可以）或整条回答，即可开分支。原文会高亮，点一下就能来回跳转。每个分支只继承自己这条路径的上下文；内容太长时自动压缩。多个分支可以同时提问，支持停止、重发和重新生成。
- **双栏对照与全景图**：桌面端可以左右并排查看上级对话和当前分支，在上级继续提问也不会打断阅读。全景图能一眼看到整棵对话树，点击即可跳转。
- **多用户系统**：自己用时只需创建一个管理员账号。想和别人一起用时，管理员发一个邀请码即可。每个人的项目、对话、草稿、文件、备份和 AI 连接都互相独立，管理员负责管理用户和全局设置，但看不到别人的工作区。
- **换设备直接用**：在手机或另一台电脑上登录同一个账号，所有对话、连接和偏好都在，不用重新配置。
- **接入多种 AI 服务**：支持 Codex、OpenCode、Antigravity 和 DeepSeek Harness。管理员负责安装程序，每个人用自己的账号或 Key 连接。没有可用服务时，也能用离线模拟模式体验界面。
- **按分支选模型**：每个分支可以单独选择服务、模型、思考强度和回答长度；自动起标题和长对话总结可以指定更省钱的模型。界面实时显示账号额度和剩余上下文。
- **附件与联网搜索**：支持拖入、多选或粘贴截图上传文档和图片。附件会自动带入后续分支，也可以指定本轮重点参考。附件在隔离环境中只读解析，同一轮回答里可以同时读附件和联网搜索。
- **安全的远程访问**：页面和接口统一走 HTTPS。服务电脑本机使用的入口和公网入口相互分开，不能通过局域网 IP 直接访问。
- **舒适的阅读体验**：原生显示 Markdown、代码高亮、数学公式和 Mermaid 图表。内置多套低饱和的纸感主题，可调主题色、字号和阅读宽度。回答生成时就能开始写下一个问题。

## 近期更新

| 版本              | 日期       | 主要变化                                                                                                                                                                                                                                                                               |
| ----------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **v0.3.2** | 2026-12-21 | 项目正式更名为 Curio（Curio · 好奇树），同步包名、环境变量（`CURIO_*`）、默认目录（`~/.curio-local`）、开发域名（`curio-dev.localhost`）、启动脚本（`open-curio.*`）与现行文档，并保留旧实例落盘格式兼容。所有用户连接默认支持跨设备使用；侧栏项目选择器下方常驻新对话入口，空项目可直接提问。 |
| **v0.3.1** | 2026-12-21 | 统一使用账号，个人只需初始化管理员。四种 Harness 统一设置、模型偏好和程序管理。WSL2 x86_64 可一键安装 DeepSeek Harness。首次发送只需确认一次，隐藏模型仍可用于分支摘要。受控出站可继承代理，Codex 支持本机网页授权。生产和开发都支持专用公网入口，本机开发支持热更新，公网开发页自动打包、空闲刷新。改进公网首屏、模型选择和连接检查，简化对话与设置用语，草稿静默保存，加载时保留可读内容。 |
| **v0.3.0** | 2026-12-21 | 项目许可证改为 [AGPL-3.0-only](#许可证)。支持管理员认领、邀请注册、持久登录、独立工作区和个人连接。本机 HTTPS 可自动配置和续签。当前版本的[实例与恢复说明](app/backend/README.md#项目与升级)已更新。暂勿用于生产，保留外部身份认证。 |
| **v0.2.10** | 2026-12-20 | 首页可直接提问，切换与发送有即时反馈。对话分页并增量同步，前端构建成功后自动刷新。各 Harness 的设置集中在同一页，工作台设备可管理 Antigravity 和 DeepSeek Harness。 |
| **v0.2.9**  | 2026-12-19 | 开发版支持接入本机 DeepSeek Harness。悬停三横线按钮可展开桌面侧栏，右缘与顶栏一样渐隐。图钉随栏滑动，点击固定后显示无箭头的收起按钮。回答操作改为卡片下方的小图标，Markdown 默认使用「极简纸感」。设置改为全屏，与工作区共享侧栏宽度，窄屏使用分类抽屉。支持在本机设置中管理公网域名。 |

[查看完整版本更新与升级说明](CHANGELOG.md)

## 快速开始

### 准备工作

- **能真实提问的系统**：目前只有 Linux 和 WSL2（x86_64）通过了[运行检查](app/backend/src/isolation/README.md#运行条件)，且服务不能用 root 账号运行。其他系统可以先用模拟模式体验界面。
- **网络**：需要联网下载依赖。配置脚本会自动准备 `uv`、Node.js、`pnpm` 和 Python 3.12，不需要 `sudo`。
- **Linux / WSL2 自带工具**：Bash 4.3+、`curl`、`tar`、`gzip`、`sha256sum`、`setsid`。

### 1. 下载代码并配置环境

```bash
git clone https://github.com/H-Major/Curio.git
cd Curio
```

运行对应系统的配置脚本（可重复运行）。在中国大陆建议用带 `-cn` 的版本，下载更快：

| 系统                  | 默认                            | 中国大陆加速                       |
| --------------------- | ------------------------------- | ---------------------------------- |
| Linux / WSL2          | `./scripts/linux/setup.sh`    | `./scripts/linux/setup-cn.sh`    |
| macOS                 | `./scripts/macos/setup.sh`    | `./scripts/macos/setup-cn.sh`    |
| Windows（PowerShell） | `.\scripts\windows\setup.ps1` | `.\scripts\windows\setup-cn.ps1` |

### 2. 启动 Curio

**第一次使用请运行下表的"前台启动"命令。** 启动后浏览器会打开 `https://localhost:8000/`（端口被占用时以终端打印的地址为准），按 Ctrl+C 停止。

| 系统         | 前台启动                      | 后台启动                              | 停止后台服务                   |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

- 根地址展示产品介绍。收藏同一站点的 `/app` 可直接打开工作区，登录过期时会提示登录。
- 数据默认保存在 `~/.curio-local/instance`。
- 启动器会自动为本机配置并续签 HTTPS 证书，系统可能弹出一次安全提示，详见[本机 HTTPS](app/backend/README.md#一行命令启动前后端)。已手动配置证书的会优先使用。
- 当前版本仍在验证阶段，请不要指向正式使用的数据目录，已有的外部身份认证也请保留。

#### 开发联调与演示

上面的命令是正式模式。修改代码时可以改用开发模式：保存 Vue 或样式文件后页面立即更新，后端 Python 文件保存后会在当前操作结束时自动重启。

| 系统 | 启动开发模式 | 停止开发模式 |
| --- | --- | --- |
| Linux / WSL2 | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

- 开发模式和正式模式**共用同一份数据**（账号、对话、附件、程序和设置），在开发模式里保存、删除或调用模型都会真实生效。切换前先停止当前模式，并保持 `CURIO_DATA` 等配置不变。
- 开发模式的本机地址是 `https://curio-dev.localhost:8100/`，用原账号登录即可。
- **在手机上调试**：如果已经配置好公网访问（8001 隧道和域名），沿用原来的启动环境加上开发参数即可，手机仍打开原来的域名。首次配置见[开发模式公网联调](app/backend/README.md#开发模式公网联调)。
- 只想看界面效果时，在 `app/frontend` 运行 `pnpm dev`，使用[模拟数据](app/frontend/README.md#1-mock-模式启动无需后端模拟-http-与-ws)，不需要停止服务。

### 3. 创建管理员，邀请其他人

**创建管理员**：第一次启动时，终端会显示一个 10 分钟内有效的初始化码。在服务电脑上打开本机地址，点击介绍页右上角「登录 / 注册」，输入初始化码，创建唯一的管理员账号。初始化码过期或丢失见[认领与会话](app/backend/README.md#认领与会话)。

**日常登录**：用邮箱和密码登录。勾选「保持登录」后同一设备会自动续期，在「我的账号」里可以查看和退出各设备的登录。

**邀请其他人**：只有自己用时，不需要做这一步。

1. 管理员在「设置 → 安全」中开启自动沙箱。
2. 在「用户管理」中打开「开放普通用户注册、登录」。
3. 生成一次性邀请码，私下发给对方，对方用它注册。

关闭普通用户访问后，所有普通用户会立即下线，未使用的邀请码和密码重置码会失效，但他们的数据会保留。

> [!TIP]
> 修改自己的密码只需输入两次新密码，保存后所有设备都要重新登录。在公用电脑上用完请退出登录，因为能操作已登录管理员页面的人都可以改密码。

### 4. 连接 AI 服务

在「设置 → Harness 设置」中选择要用的服务，分两步完成：

1. **管理员安装程序**：在「程序管理」中选择安装方式。程序通过[安全检查](app/backend/src/account_programs/README.md)后才能全局启用；关闭沙箱会暂停真实调用。
   - **一键安装（推荐）**：Curio 自动安装经过审核的版本，显示「由 Curio 管理」。可以在手机或其他电脑上操作。
   - **使用已有程序**：只能在服务电脑上操作。点「检测本机程序」或填写程序路径。显示「由用户自行管理」，需要你自己更新，更新后重新检测。
2. **每个人连接自己的账号**：管理员打开「全局启用」时，自己的「为我启用」也会同时打开；其他人自行打开即可。然后在「我的连接」里添加自己的账号或 Key，在「模型」里选默认模型。Curio 不会使用服务电脑上已登录的账号，也不会共用别人的凭据。

**使用时**：

- 新对话会自动沿用你上次使用的服务、模型和思考强度，直接发送即可。想换的话，点输入框右侧的服务名称。「＋」可以添加附件、调整回答长度。
- 每个账号第一次发送前需要确认一次模型。不想在菜单里看到的模型可以隐藏，隐藏后仍可用于长对话自动总结。
- 模型出现在列表里不代表一定有额度。测试连接和提问都可能产生费用，已发出的请求即使断开连接也可能计费。
- 没有可用服务时，仍可浏览历史和编辑草稿。

**需要代理？** 先在终端设置 `HTTPS_PROXY` 或 `HTTP_PROXY`，再从这个终端启动 Curio，所有账号的 AI 请求都会[自动走代理](app/backend/src/isolation/README.md#继承主机代理)。修改代理后需重启服务。WSL 用户请确认代理在当前发行版中能连通。

#### 使用 Codex

管理员需准备好 Codex 程序（含配套组件和 Node）。第一次远程安装前，先在服务电脑上展开「使用已有程序」，点「检测本机程序」。每个人可以登录自己的 ChatGPT 订阅，或填写自己的 OpenAI API Key。

- **在服务电脑上登录**：打开终端打印的本机地址，进入「设置 → Codex → 我的连接」，选择「添加连接 → 登录 Codex」，点「继续授权」再点「开始授权」。浏览器会打开官方登录页；如果被拦截，点「手动打开登录页」。
- **登录完成后**：回到「我的连接」页面等待，显示「登录成功」即可使用。提示代理或链接有问题时，见[授权排查](app/backend/README.md#harness-出站代理)。
- **通过公网域名登录**（或本机 1455 端口被占用）：使用[设备码登录](https://developers.openai.com/codex/auth/)。先在自己的 ChatGPT「设置 → 安全」中开启「为 Codex、Excel、PowerPoint 和 Word 启用设备代码登录」。设备码只在官方页面输入，不要发给任何人。
- **浏览器打不开回调地址**（例如 WSL 端口转发不可用）：取消本次授权，重新添加连接并选择「改用设备码登录」。不需要把 1455 端口开放到公网。
- **提示当前模型无法联网搜索**：在「我的连接」中点「检查连接」刷新模型能力，仍不行就换一个模型。

#### 使用 OpenCode

可以选择免费模型、OpenCode 账号授权、Console Key、支持的服务商 Key，或管理员允许过的 OpenAI 兼容服务。

**使用服务电脑上已有的服务**：管理员在服务电脑上打开「设置 → OpenCode → 我的连接 → 使用本机连接」，点「允许服务地址」，核对地址后点「导入连接」或「替换连接」。

- 导入内网服务后，其他设备也能直接用，手机不需要连到同一内网。断开连接即取消允许。
- 如果提示需要直连，把服务域名加到启动环境的 `NO_PROXY` 中并重启。内网地址变了就点「重新读取」并重新允许。详见[内网连接限制](app/backend/src/isolation/README.md#opencode-本机内网连接)。

自定义服务必须先由管理员在服务电脑上允许。免费额度和计费方式以服务商为准，详见[OpenCode 接入](docs/系统设计/专题设计/OpenCode接入与设置.md)。

#### 使用 Antigravity

填写自己的 Gemini API Key 即可。Google 账号订阅登录暂未开放。想在同一轮同时使用附件和联网搜索时，请先测试所选模型是否支持。

#### 使用 DeepSeek Harness

服务电脑是 **WSL2 x86_64**（glibc 2.28 及以上）时，管理员可在「设置 → Harness 设置 → DeepSeek Harness → 程序管理」中选择「一键安装」，[官方包](docs/技术验证/DeepSeekHarness接入验证.md#3-包与发布条件)自带运行环境。如果仍提示没有合适的版本，请先更新 Curio 并重启。其他系统可以在服务电脑上选择「使用已有程序」，指定已安装的 npm 版本和 Node。

每个人添加自己的连接：官方订阅需要在服务电脑上完成授权，之后所有设备都能用；也可以用官方 Key，或管理员允许的自定义服务（支持 OpenAI Chat 和 Anthropic Messages 协议）。详见[凭据及登录限制](app/backend/src/personal_credentials/README.md)。

#### 更新、回退与卸载程序

管理员可以在「程序管理」中检查更新。没有正在进行的问答或登录时，可以对「由 Curio 管理」的程序选择「更新版本」「回退版本」或「卸载程序」。使用已有程序时，在服务电脑上选择「解除关联」，原文件会保留。

「全局停用」会立即停止所有人正在使用该服务的任务，但每个人的开关、连接和历史都会保留。详见[程序管理](app/backend/src/account_programs/README.md)。

## 常见问题

<details>
<summary><b>如何在手机或其他电脑上使用？</b></summary>

需要配置一个公网 HTTPS 域名，通过专用隧道访问。不支持用局域网 IP 直接访问，也不要把本机入口的端口共享出去。在[实机验收](docs/技术验证/多用户管理与身份认证系统验证方案.md)完成前，请保留原有的公网保护（如外部身份认证）。

</details>

<details>
<summary><b>已在用 Cloudflare Tunnel 和 Access，如何配置公网域名？</b></summary>

**请保留 Access 等外部身份认证。** 隧道只能转发到专用端口 `http://127.0.0.1:8001`（开发模式默认监听，生产模式需手动配置），并保持原始域名、HTTPS 和 WSS 不变。公网访问默认关闭。不要转发本机管理入口、Vite 或模拟数据的端口。详见[部署约束](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口)。

</details>

<details>
<summary><b>在 WSL 里申请或续期证书后，如何更新 NATAPP 的 HTTPS 证书？</b></summary>

在申请证书的 WSL 发行版中执行下面的命令，把 `chat.example.com` 换成你的证书目录名。复制完整输出，包括所有 `BEGIN`、`END` 行和中间的换行。

**第一个输入框「证书内容（Certificate）」**：粘贴完整证书链。

```bash
sudo cat /etc/letsencrypt/live/chat.example.com/fullchain.pem
```

**第二个输入框「证书密钥（Private Key）」**：粘贴私钥。只粘贴到自己的 NATAPP 配置页，不要发给任何人，也不要写进文档或提交到 Git。

```bash
sudo cat /etc/letsencrypt/live/chat.example.com/privkey.pem
```

保存后用浏览器打开该域名，检查证书到期日是否已更新。

</details>

<details>
<summary><b>用 UU 远程访问 WSL2 里的 Curio，需要映射哪些端口？</b></summary>

不要映射 localhost 本机入口或 Vite 开发端口。远程访问只能通过专用隧道和已登记的 HTTPS 域名。

</details>

<details>
<summary><b>修改代码后需要重启吗？</b></summary>

正式模式需要停止后重新运行启动脚本。[开发模式](#开发联调与演示)下前端即时更新，后端在空闲时自动重启。修改依赖、环境变量、启动脚本或 Vite 配置后需要完整重启。数据库迁移文件有变化时，先按[升级流程](docs/系统设计/数据库设计.md#共用运行环境数据库)备份并检查版本。

</details>

<details>
<summary><b>为什么 Windows 上不能直接登录 Codex？</b></summary>

原生 Windows 还没通过账号隔离检查。请改用 WSL2：在同一个发行版中准备程序和沙箱，并在 Curio 里完成个人登录。不要把 Windows 的登录目录挂进程序环境。

</details>

<details>
<summary><b>数据存在哪里？可以备份吗？</b></summary>

默认保存在 `~/.curio-local/instance`。想换目录或开启公网访问时，请设置 `CURIO_DATA`。旧版单用户数据和浏览器里的旧偏好不会自动导入，请另行保存，再用空目录重新初始化。详见[实例与恢复](app/backend/README.md#项目与升级)。

</details>

> [!NOTE]
> macOS 脚本还没有在真机上完整验证。同时在 Windows 和 WSL2 中使用时，请各用一份独立的代码目录。

## 文档

| 想了解                       | 阅读                                            |
| ---------------------------- | ----------------------------------------------- |
| 产品定位与功能范围           | [产品需求文档](docs/产品设计/产品需求文档.md)    |
| 系统整体架构                 | [系统总体设计](docs/系统设计/系统总体设计.md)    |
| 后端启动、Harness 接入和验证 | [app/backend/README.md](app/backend/README.md)   |
| 前端：Mock 模式、目录与命令  | [app/frontend/README.md](app/frontend/README.md) |
| 开发联调、生产与 Mock 的设计 | [三种运行模式](docs/系统设计/专题设计/三种运行模式.md) |
| 多用户与账号设计             | [多用户管理与身份认证](docs/产品设计/多用户管理与身份认证系统PRD.md) |
| 全部文档导航                 | [docs/AGENTS.md](docs/AGENTS.md)                 |
| 当前进展与已知问题           | [项目状态](docs/docs-for-agents/项目状态.md)     |

## 技术栈

- **前端**：Vue 3、TypeScript、Pinia、Vue Router、Tailwind CSS v4、shadcn-vue、Vite
- **后端**：Python 3.12、FastAPI、SQLAlchemy、Alembic、SQLite
- **AI 接入**：Codex、OpenCode、Antigravity、DeepSeek Harness，以及离线模拟（Fake）Harness

## 参与贡献

欢迎提交 Issue 和 Pull Request！开发流程、提交规范和验证命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

Curio 采用 [GNU Affero 通用公共许可证第 3 版](LICENSE.txt)（`AGPL-3.0-only`）开源。遵守许可条款即可商用、修改和再分发。版权与许可声明见 [NOTICE](NOTICE)。

如果你修改了 Curio 并通过网络提供服务，按第 13 条，须在显著位置向所有远程用户免费提供该运行版本的完整源码，例如在界面中放一个源码下载链接，包含你的改动和必要的构建、安装脚本。

此前发布的版本仍适用各自附带的许可。第三方依赖和素材沿用各自的许可，详见[第三方声明与许可全文](THIRD_PARTY_NOTICES.md)。

Copyright 2026 H-Major
