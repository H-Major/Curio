<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree · 好奇树</h1>
  <p><strong>本地优先的非线性 AI 工作台：随时开分支，多线并行深入，脉络始终清晰。</strong></p>
  <p>
    <a href="LICENSE.txt"><img alt="许可证 AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <img alt="Version" src="https://img.shields.io/badge/version-0.3.1-green.svg" />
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

调研陌生领域、拆解技术方案、排查复杂代码、推敲长文写作……深度知识工作中的每一次追问，都会不断生出新的子问题与分支线索。真实的思考天然是**发散的树**，而传统单线聊天框只能把所有话题堆在一条越拉越长的记录里——旁支一多，主线就被淹没，上下文也越来越臃肿。

**CurioTree** 是专为深度知识工作打造的 **非线性AI 工作台**。你可以针对回答中的任意片段或整条回复随时开启子分支，在独立隔离的上下文中并行推进多条思路，并借由双层并排视图与全景图随时回溯全局脉络。工作台统一接入 Codex、OpenCode、Antigravity 等多种 AI Harness，由管理员选择经审核的程序，用户分别管理自己的连接，并原生整合文件上传与路径继承、隔离沙箱下的附件读取与联网搜索，以及面向同源 HTTPS 访问的性能和弱网体验优化。所有对话记录、草稿与附件均保存在本机，账号由服务电脑管理。使用远程模型时，本次提问、所需上下文及获准的附件片段会发送给所选服务。启用联网搜索后还会向相应的搜索服务发送查询。

## 功能特性

- **非线性树状对话与上下文隔离**：支持划词（覆盖正文、代码块、数学公式与 Mermaid 图表）或基于整条回答直接开启子分支，原文高亮标注并可双向回跳；各分支仅继承对应语境、彼此互不干扰，上下文优先保留原文并在超预算时按需自动压缩，多分支可并发流式提问（支持取消、中断重发与多版本重新生成）。
- **单 / 双层并排视图与全景图**：桌面端可并排对照父层与当前分支，在父层继续提问或再开新支路而不打断阅读；整棵对话树可随时展开全景图，全局俯瞰脉络、快速预览与跳转。
- **独立账号**　个人使用只需初始化管理员。邀请他人使用时，每人都有自己的项目、对话、草稿、文件、备份与凭据。管理员管理用户和全局策略，不能直接浏览别人的工作区。
- **多 Harness 接入**　支持管理员选择符合条件的本机程序或安装受管版本，用户独立连接 Codex、OpenCode、Antigravity 或 DeepSeek Harness。也可在测试实例使用离线 Fake 模式。
- **精细化模型控制与实时余量**：支持按节点独立绑定 Harness、模型、思考强度与回答详略度，后台标题生成与分支摘要可分别指定轻量模型；实时追踪并展示账号额度与分支上下文剩余容量。
- **文件上传、路径继承与同轮工具联用**：支持拖放、多选及粘贴截图上传文档与图片，资料自动沿对话路径向下游子分支继承并可指定本轮重点；通过隔离只读读取代理与本地 OCR 安全解析附件，支持在同一轮回答中兼顾授权附件读取与按需联网搜索。
- **同源访问**　生产页面、接口与实时连接共用 HTTPS 站点。服务电脑的本机入口和公网隧道入口分开，局域网 IP 直连已停用。
- **本地优先**　服务电脑保管对话、草稿与附件。沙箱、授权和备份范围见[账号版权限矩阵](docs/产品设计/多用户管理与身份认证系统PRD.md#3-角色权限矩阵)。
- **沉浸式富文本与纸感阅读体验**：原生渲染 Markdown、代码高亮、数学公式与 Mermaid 图表，内置多套低饱和纸感主题、自定义主题色及字号/阅读宽度调节，生成回答期间即可提前编写下一问。

## 近期更新

| 版本              | 日期       | 主要变化                                                                                                                                                                                                                                                                               |
| ----------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **v0.3.1** | 2026-12-21 | 四种 Harness 统一设置、模型偏好和程序管理。WSL2 x86_64 可一键安装 DeepSeek Harness。首次发送只需确认一次，隐藏模型仍可用于分支摘要。受控出站可继承代理，Codex 支持本机网页授权。生产和开发都支持专用公网入口，开发模式支持登录后热更新。 |
| **v0.3.0** | 2026-12-21 | 项目许可证改为 [AGPL-3.0-only](#许可证)。支持管理员认领、邀请注册、持久登录、独立工作区和个人连接。本机 HTTPS 可自动配置和续签。升级前先看[迁入与恢复](app/backend/README.md#项目与升级)。暂勿用于生产，保留外部身份认证。 |
| **v0.2.10** | 2026-12-20 | 首页可直接提问，切换与发送有即时反馈。对话分页并增量同步，前端构建成功后自动刷新。各 Harness 的设置集中在同一页，工作台设备可管理 Antigravity 和 DeepSeek Harness。 |
| **v0.2.9**  | 2026-12-19 | 开发版支持接入本机 DeepSeek Harness。悬停三横线按钮可展开桌面侧栏，右缘与顶栏一样渐隐。图钉随栏滑动，点击固定后显示无箭头的收起按钮。回答操作改为卡片下方的小图标，Markdown 默认使用「极简纸感」。设置改为全屏，与工作区共享侧栏宽度，窄屏使用分类抽屉。支持在本机设置中管理公网域名。 |
| **v0.2.8**  | 2026-12-18 | 接入 Antigravity；首问和续问均可直接输入，生成中可先写下一问。                                                                                                                                                                                                                         |

[查看完整版本更新与升级说明](CHANGELOG.md)

## 快速开始

### 前置要求

- 账号版真实程序目前限 Linux 和 WSL2 x86_64 的[已验证组合](app/backend/src/isolation/README.md#运行条件)。服务需以非 root 账号运行。其他平台暂不开放真实问答，可用 Fake 体验界面。
- 能联网下载依赖。配置脚本准备 `uv`、Node.js、`pnpm` 和 Python 3.12，无需 `sudo`。普通和 `-cn` 脚本最后逐项离线检查各问答服务的内置签名清单和组合资格。管理员登录后可按需选择「一键安装」或「使用已有程序」。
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

**首次使用直接运行下表的前台命令。** 启动器默认使用独立的 `~/.curiotree-local/instance`，自动配置当前用户的 localhost 证书信任并续签。已有手动证书配置优先。系统可能显示原生安全提示，详见[本机 HTTPS](app/backend/README.md#一行命令启动前后端)。本开发分支仅供隔离验证，保留原站点外部认证，勿指向生产目录。

| 平台         | 前台启动                      | 后台静默启动                          | 停止后台服务                   |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

上表默认启动生产模式，构建同版页面并打开 `https://localhost:8000/`，端口占用时使用实际打印的地址。前台按 Ctrl+C 停止。生产运行时不启动 Vite 或热更新。

#### 开发联调与演示

开发和生产**共用同一套账号、对话、附件、程序和设置**。切换前先停止当前模式，保持 `CURIOTREE_DATA` 和凭据主密钥配置不变。首次访问本机开发站 `https://curiotree-dev.localhost:8100/` 时用原账号登录。保存、删除和调用真实模型都会生效。

| 平台 | 启动开发联调 | 停止开发联调 |
| --- | --- | --- |
| Linux / WSL2 | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

**在手机上联调**　如果已有 8001 隧道、精确域名和已启用的公网访问，沿用原启动环境，加上表中的开发参数即可。手机仍打开原 HTTPS 域名，登录后可接收热更新。首次配置见[开发模式公网联调](app/backend/README.md#开发模式公网联调)。

开发时保存 Vue 或样式即可看到更新。后端 Python 源码保存后，在当前操作完成时自动重启。只想试界面时，在 `app/frontend` 运行 `pnpm dev`，使用[独立 Mock](app/frontend/README.md#1-mock-模式启动无需后端模拟-http-与-ws)，无需停止服务。

### 3. 登录或邀请其他人

首次启动请在服务电脑前台读取 10 分钟有效的初始化码，在本机入口创建唯一管理员。已有账号直接用邮箱和密码登录。打开「保持登录」可以在同一设备自动续期，在「我的账号」中可以管理会话。初始化码过期或遗失见[认领与会话](app/backend/README.md#认领与会话)。

管理员只在登录时输入 CurioTree 密码。登录后，管理用户、授权个人连接、恢复备份等操作保留确认提示。修改自己的密码只需输入两次新密码，保存后所有设备都要重新登录。请在共用设备上用完即退出，任何能操作已登录管理员页面的人都能修改密码。

只供自己使用时，保持普通用户访问关闭。需要邀请他人时，管理员先在「设置 → 安全」启用自动沙箱，再到「用户管理」打开「开放普通用户注册、登录」，生成一次性邀请码并私下交给对方。关闭普通访问会立即终止普通用户会话，并作废尚未使用的邀请码和恢复码，保留个人数据。

### 4. 选择问答服务

没有可用程序时仍可浏览历史和编辑草稿。在「设置 → Harness 设置」选择服务。新会话优先保留上次首问的服务，失效时可修复或改选。没有上次记录且只有一项可用时自动预选，多个可用时由你选择。

每个 CurioTree 账号首次发送前确认一次模型。新模型默认可见。隐藏模型会将它移出问答和标题菜单，仍可用于分支摘要。

1. **管理员准备程序。** 在「全局管理」中选择安装方式。程序与依赖通过[资格及沙箱检查](app/backend/src/account_programs/README.md)后才可全局启用。关闭沙箱会暂停真实调用。
   - **一键安装（推荐）**　CurioTree 将审核过的程序安装在服务电脑上，显示「由 CurioTree 管理」。管理员可以用手机或其他电脑操作。没有适用的安装包时，页面会说明原因。
   - **使用已有程序**　仅在服务电脑上显示。展开后点「检测本机程序」，或填写已有程序的绝对路径并确认。程序显示「由用户自行管理」，请通过原渠道更新后重新检测。
2. **每人单独配置。** 打开「仅对我生效」的开关，在「我的连接」添加自己的账号或 Key，再在「模型」中指定默认组合。管理员也要单独连接。共用程序不会复用服务电脑的个人登录、桌面服务或其他用户的凭据。
3. **发送前检查。** 确认服务、连接、模型及本轮工具权限。模型可见不代表有额度。验证工具和实际调用都可能计费，已发出的请求在关闭连接后仍可能产生费用。退出 CurioTree 与断开某个服务的连接是两项独立操作。

如果服务电脑需要代理，请从已设置 `HTTPS_PROXY` 或 `HTTP_PROXY` 的终端启动 CurioTree。后端自动为各账号的 Harness 请求使用[出站代理](app/backend/src/isolation/README.md#继承主机代理)，调整变量后需重启服务。WSL 用户请在启动服务的发行版中确认代理可达。

#### 使用 Codex

管理员需准备匹配的 Codex CLI、ACP 连接组件和 Node。首次从远端安装前，请在服务电脑上展开「使用已有程序」，点击「检测本机程序」准备运行时。个人可登录 ChatGPT 订阅或填写自己的 OpenAI API Key。确认替换会建立新的连接，不能继续用旧授权访问。旧版仅引用宿主登录时，升级后须由本人重新授权。

- **在服务电脑上**，用启动器打印的本机 HTTPS 地址访问。进入「设置 → Codex → 我的连接」，选择「添加连接 → 登录 Codex」，点击「继续授权」并确认「开始授权」。浏览器自动打开官方登录页，无需开启设备代码登录。弹窗被拦截时点击「手动打开登录页」。
- 官方页面关闭后，请保留「我的连接」页面，等待 CurioTree 核验账号并读取模型。显示「授权已完成」后即可使用。若提示代理连接失败或授权链接无效，请参阅[授权排查](app/backend/README.md#harness-出站代理)。
- **使用公网域名**或本机回调端口 1455 已被占用时，使用[设备代码登录](https://developers.openai.com/codex/auth/)。请先在本人 ChatGPT「设置 → 安全」中启用该功能。只在官方授权页输入自己发起登录时收到的设备代码，切勿分享给他人。
- 浏览器无法访问服务电脑的回调地址时，例如 WSL 的回环转发不可用，请取消本次授权，重新添加或替换连接并选择「改用设备代码登录」。无需将 1455 端口开放到公网。

#### 使用 OpenCode

选择免费模型、OpenCode 账号设备授权、Console Key、受支持的提供商 Key 或已批准的 OpenAI 兼容服务。每个登录用户只可使用本人的连接。新连接支持本人跨设备使用。旧连接若显示「仅限本人在本机使用」，需要本人逐条选择「允许本人远程使用」并完成复核。

自定义服务须先由管理员在本机批准地址。升级时重新绑定同一服务及原首个模型可保留原模型列表和档位。联网搜索和附件读取按本轮授权及模型能力开放。免费范围、Go 与 Zen 的计费方式以当前服务商设置为准。详见[OpenCode 接入](docs/系统设计/专题设计/OpenCode接入与设置.md)。

#### 使用 Antigravity

使用本人 Gemini API Key。Google 账号订阅暂未通过受限工具验收，入口保持关闭。使用附件与搜索前，按需验证对应模型的工具组合。同时使用两项需要组合验证，单项结果不能合并。

#### 使用 DeepSeek Harness

后端运行在 **WSL2 x86_64**（glibc 2.28 及以上）时，管理员可在「设置 → Harness 设置 → DeepSeek Harness → 全局管理」选择「一键安装」。[首版官方包](docs/技术验证/DeepSeekHarness接入验证.md#3-包与发布条件)自带运行时，无需另选 Node。若旧版仍提示没有适合的版本，先更新 CurioTree 并重启后端。其他环境尚未开放该包。已有符合条件的 npm 版本也可在服务电脑上选择「使用已有程序」，确认程序和配套 Node。

每位用户添加自己的连接。官方订阅须在服务电脑完成回环授权，核对账号和余额后确认。也可使用官方 Key 或已批准的自定义服务。自定义服务支持 OpenAI Chat 和 Anthropic Messages 两种协议。详见[凭据及登录限制](app/backend/src/personal_credentials/README.md)。

#### 更新、回退与卸载程序

管理员可在「全局管理」中检查更新。待问答、排队和登录结束后，可对由 CurioTree 管理的程序选择「更新版本」「回退版本」或「卸载程序」。更新将使用推荐版，回退要求上一版及配套组件仍可用。使用已有程序时，请在服务电脑上选择「解除关联」，原文件会保留。

全局停用会立即中止所有用户使用该服务的任务，保留个人连接与历史。详见[程序管理](app/backend/src/account_programs/README.md)。

## 常见问题

<details>
<summary><b>如何在手机或同一局域网的其他电脑上使用？</b></summary>

账号版仅支持已登记的公网 HTTPS 域名。本机专用入口不能用于端口共享，局域网 IP 直连已停用。请保留原有公网保护，等[实机与切换验收](docs/技术验证/多用户管理与身份认证系统验证方案.md)完成后再由部署负责人决定是否切换。

</details>

<details>
<summary><b>已使用 Cloudflare Tunnel 和 Access，如何允许公网域名？</b></summary>

**保留外部身份认证。** 只有专用隧道回环端口可作上游，须保持原始公网 Host、同源 HTTPS 和 WSS，保护隧道链路。公网默认关闭。生产与开发均可转发到 `http://127.0.0.1:8001`，须先显式配置隧道端口。禁止转发本机管理入口、Vite 和 Mock 端口。详见[部署约束](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口)。

</details>

<details>
<summary><b>在 WSL 申请或续期证书后，如何更新 NATAPP 的 HTTPS 证书？</b></summary>

在申请证书的 WSL 发行版中依次执行以下命令，把 `chat.example.com` 换成实际证书目录名。每次复制完整输出，保留所有 `BEGIN` 和 `END` 行以及中间的换行。

**第一个输入框「证书内容（Certificate）」**　粘贴完整证书链，包括输出中的每段证书。

```bash
sudo cat /etc/letsencrypt/live/chat.example.com/fullchain.pem
```

**第二个输入框「证书密钥（Private Key）」**　粘贴同一目录下的私钥。仅粘贴到自己的 NATAPP 证书配置页，不要发给任何人，也不要写入文档或提交到 Git。

```bash
sudo cat /etc/letsencrypt/live/chat.example.com/privkey.pem
```

保存后，用浏览器打开该域名的 HTTPS 页面，查看证书到期日是否已更新。

</details>

<details>
<summary><b>通过 UU 远程访问 WSL2 里的 CurioTree，要映射哪些端口？</b></summary>

不要映射 localhost 管理入口或 Vite 开发端口。账号版远程访问仅走专用隧道和已登记的 HTTPS 域名，不能将反向代理当作本机。

</details>

<details>
<summary><b>修改代码后需要重启吗？</b></summary>

默认生产模式需停服后重新运行启动脚本，完成前端构建与后端重启。使用[开发联调](#开发联调与演示)时，前端热更新，后端空闲时重载。语法错误先修复再保存。修改依赖、环境、启动或 Vite 配置后请完整重启。迁移文件有变动时先按[升级流程](docs/系统设计/数据库设计.md#共用运行环境数据库)检查备份和版本。

</details>

<details>
<summary><b>Windows 上为什么不能直接登录 Codex？</b></summary>

原生 Windows 的账号版执行隔离还未通过平台验收。使用 WSL2 时，请在同一发行版内准备已审核的 Linux 程序和沙箱，并在该实例内完成个人授权。不要把 Windows 的登录目录挂入程序环境。

</details>

<details>
<summary><b>数据存放在哪里？可以备份吗？</b></summary>

默认本机实例在 `~/.curiotree-local/instance`。使用其他目录、开通隧道或迁入旧版时，请显式配置 `CURIOTREE_DATA`。在独立目录实验，妥善保管离线副本。旧库升级及个人恢复见[迁移设计](docs/系统设计/数据库设计.md#单用户升级校验与回退)。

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
| 开发联调、生产与 Mock 的设计 | [三种运行模式](docs/系统设计/专题设计/三种运行模式.md) |
| 全部文档导航                 | [docs/AGENTS.md](docs/AGENTS.md)                 |
| 当前进展与已知问题           | [项目状态](docs/docs-for-agents/项目状态.md)     |

## 技术栈

- **前端**：Vue 3、TypeScript、Pinia、Vue Router、Tailwind CSS v4、shadcn-vue、Vite
- **后端**：Python 3.12、FastAPI、SQLAlchemy、Alembic、SQLite
- **AI 接入**　Codex、OpenCode、Antigravity、DeepSeek Harness 与离线 Fake 测试执行方

## 参与贡献

欢迎提交 Issue 与 Pull Request！开发流程、提交规范与验证命令请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

CurioTree 按 [GNU Affero 通用公共许可证第 3 版](LICENSE.txt)（`AGPL-3.0-only`）开源，允许在遵守许可条款的前提下商用、修改和再分发。版权与许可声明见 [NOTICE](NOTICE)。

如果你修改了 CurioTree 并通过网络提供服务，须按第 13 条在显著位置向所有远程交互用户提供免费获取该运行版本完整对应源码的途径。例如，可在界面中提供源码下载链接，包含实际改动和必要的构建、安装脚本。

此前发布的版本仍适用各自随附的许可。第三方依赖和素材沿用各自的许可，详见[第三方声明与许可全文](THIRD_PARTY_NOTICES.md)。

Copyright 2026 H-Major
