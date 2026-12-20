<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree · 好奇树</h1>
  <p><strong>本地优先的非线性 AI 工作台：随时开分支，多线并行深入，脉络始终清晰。</strong></p>
  <p>
    <a href="LICENSE.txt"><img alt="许可证 AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <img alt="Version" src="https://img.shields.io/badge/version-0.3.0-green.svg" />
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
| **v0.3.0** | 2026-12-21 | 项目许可证改为 [AGPL-3.0-only](#许可证)。支持管理员认领、邀请注册、持久登录、独立工作区和个人连接。本机 HTTPS 可自动配置和续签。升级前先看[迁入与恢复](app/backend/README.md#项目与升级)。暂勿用于生产，保留外部身份认证。 |
| **v0.2.10** | 2026-12-20 | 首页可直接提问，切换与发送有即时反馈。对话分页并增量同步，前端构建成功后自动刷新。各 Harness 的设置集中在同一页，工作台设备可管理 Antigravity 和 DeepSeek Harness。 |
| **v0.2.9**  | 2026-12-19 | 开发版支持接入本机 DeepSeek Harness。悬停三横线按钮可展开桌面侧栏，右缘与顶栏一样渐隐。图钉随栏滑动，点击固定后显示无箭头的收起按钮。回答操作改为卡片下方的小图标，Markdown 默认使用「极简纸感」。设置改为全屏，与工作区共享侧栏宽度，窄屏使用分类抽屉。支持在本机设置中管理公网域名。 |
| **v0.2.8**  | 2026-12-18 | 接入 Antigravity；首问和续问均可直接输入，生成中可先写下一问。                                                                                                                                                                                                                         |
| **v0.2.7**  | 2026-12-18 | 分支上下文按需压缩，同一轮支持授权附件与联网搜索，支持复用 OpenCode 桌面端。顶栏悬停可选子分支，首问上方显示引文，侧栏一次展开一棵树，会话随提问和草稿编辑置顶，回答末尾可见时隐藏回底按钮。                                                                                           |

[查看完整版本更新与升级说明](CHANGELOG.md)

## 快速开始

### 前置要求

- 账号版真实程序目前限 Linux 和 WSL2 x86_64 的[已验证组合](app/backend/src/isolation/README.md#运行条件)。服务需以非 root 账号运行。其他平台暂不开放真实问答，可用 Fake 体验界面。
- 能联网下载依赖。配置脚本准备 `uv`、Node.js、`pnpm` 和 Python 3.12，无需 `sudo`。普通和 `-cn` 脚本最后离线检查 Codex 和 ACP 的内置签名清单。问答程序和连接组件均由管理员登录后按需安装或复用。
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

启动器会构建同版页面并打开 `https://localhost:8000/`，端口占用时使用实际打印的地址。前台按 Ctrl+C 停止。生产入口不启动 Vite 或热更新。独立前端开发可用[本机模拟](app/frontend/README.md)。

### 3. 登录或邀请其他人

首次启动请在服务电脑前台读取 10 分钟有效的初始化码，在本机入口创建唯一管理员。已有账号直接用邮箱和密码登录。打开「保持登录」可以在同一设备自动续期，在「我的账号」中可以管理会话。初始化码过期或遗失见[认领与会话](app/backend/README.md#认领与会话)。

只供自己使用时，保持普通用户访问关闭。需要邀请他人时，管理员先在「设置 → 安全」启用自动沙箱，再到「用户管理」打开「开放普通用户注册、登录」，生成一次性邀请码并私下交给对方。关闭普通访问会立即终止普通用户会话，并作废尚未使用的邀请码和恢复码，保留个人数据。

### 4. 选择问答服务

没有可用程序时仍可浏览历史和编辑草稿。在「设置 → Harness 设置」选择服务。

1. **管理员准备程序。** 在「全局管理」中安装托管程序，或在服务电脑的本机入口选择「检测本机程序」并确认要复用的程序。程序与依赖通过[资格及沙箱检查](app/backend/src/account_programs/README.md)后才可全局启用。关闭沙箱会暂停真实调用，系统不会转到宿主直接执行。
2. **每人单独配置。** 打开「仅对我生效」的开关，在「我的连接」添加自己的账号或 Key，再在「模型」中指定默认组合。管理员也要单独连接。共用程序不会复用服务电脑的个人登录、桌面服务或其他用户的凭据。
3. **发送前检查。** 确认服务、连接、模型及本轮工具权限。模型可见不代表有额度。验证工具和实际调用都可能计费，已发出的请求在关闭连接后仍可能产生费用。退出 CurioTree 与断开某个服务的连接是两项独立操作。

#### 使用 Codex

管理员需准备匹配的 Codex CLI、ACP 连接组件和 Node。首次从远端安装前，请在本机完成运行时准备。个人可使用设备授权或自己的 OpenAI API Key。确认替换会建立新的连接，不能继续用旧授权访问。旧版仅引用宿主登录时，升级后须由本人重新授权。

#### 使用 OpenCode

选择免费模型、OpenCode 账号设备授权、Console Key、受支持的提供商 Key 或已批准的 OpenAI 兼容服务。每个登录用户只可使用本人的连接。新连接支持本人跨设备使用。旧连接若显示「仅限本人在本机使用」，需要本人逐条选择「允许本人远程使用」并完成复核。

自定义服务须先由管理员在本机批准地址。升级时重新绑定同一服务及原首个模型可保留原模型列表和档位。联网搜索和附件读取按本轮授权及模型能力开放。免费范围、Go 与 Zen 的计费方式以当前服务商设置为准。详见[OpenCode 接入](docs/系统设计/专题设计/OpenCode接入与设置.md)。

#### 使用 Antigravity

使用本人 Gemini API Key。Google 账号订阅暂未通过受限工具验收，入口保持关闭。使用附件与搜索前，按需验证对应模型的工具组合。同时使用两项需要组合验证，单项结果不能合并。

#### 使用 DeepSeek Harness

当前仅可在本机复用已审核的程序及配套 Node。官方订阅须在服务电脑完成回环授权，核对账号和余额后确认。也可使用官方 Key 或已批准的自定义服务。自定义服务支持 OpenAI Chat 和 Anthropic Messages 两种协议。详见[凭据及登录限制](app/backend/src/personal_credentials/README.md)。

#### 更新或换回程序

管理员可在「全局管理」中检查更新、管理受审核的托管版本。确认没有相关任务在用后再切换。只有前一组合仍通过内容、兼容性和资格检查时，才可「换回上一个版本」。卸载只删除托管程序。「停止复用」不删除本机原件。全局停用则立即中止使用该服务的任务，保留个人连接与历史。详见[程序管理](app/backend/src/account_programs/README.md)。

## 常见问题

<details>
<summary><b>如何在手机或同一局域网的其他电脑上使用？</b></summary>

账号版仅支持已登记的公网 HTTPS 域名。本机专用入口不能用于端口共享，局域网 IP 直连已停用。请保留原有公网保护，等[实机与切换验收](docs/技术验证/多用户管理与身份认证系统验证方案.md)完成后再由部署负责人决定是否切换。

</details>

<details>
<summary><b>已使用 Cloudflare Tunnel 和 Access，如何允许公网域名？</b></summary>

**保留外部身份认证。** 只有专用隧道回环端口可作上游，须保持原始公网 Host、同源 HTTPS 和 WSS，保护隧道链路。公网默认关闭。不要转发本机入口、开发服务器或直接开放监听地址。详见[部署约束](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口)。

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

生产构建启动时校验并加载静态资源，修改代码或配置请重启。开发前端可在本机独立运行 `pnpm dev`，使用隔离模拟数据。

</details>

<details>
<summary><b>Windows 上为什么不能直接登录 Codex？</b></summary>

原生 Windows 的账号版执行隔离还未通过平台验收。使用 WSL2 时，请在同一发行版内准备已审核的 Linux 程序和沙箱，并在该实例内完成个人授权。不要把 Windows 的登录目录挂入程序环境。

</details>

<details>
<summary><b>数据存放在哪里？可以备份吗？</b></summary>

账号版启动器要求显式配置 `CURIOTREE_DATA`。请在独立目录实验，妥善保管离线副本。旧库升级及个人恢复见[迁移设计](docs/系统设计/数据库设计.md#单用户升级校验与回退)。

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
- **AI 接入**　Codex、OpenCode、Antigravity、DeepSeek Harness 与离线 Fake 测试执行方

## 参与贡献

欢迎提交 Issue 与 Pull Request！开发流程、提交规范与验证命令请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

CurioTree 按 [GNU Affero 通用公共许可证第 3 版](LICENSE.txt)（`AGPL-3.0-only`）开源，允许在遵守许可条款的前提下商用、修改和再分发。版权与许可声明见 [NOTICE](NOTICE)。

如果你修改了 CurioTree 并通过网络提供服务，须按第 13 条在显著位置向所有远程交互用户提供免费获取该运行版本完整对应源码的途径。例如，可在界面中提供源码下载链接，包含实际改动和必要的构建、安装脚本。

此前发布的版本仍适用各自随附的许可。第三方依赖和素材沿用各自的许可，详见[第三方声明与许可全文](THIRD_PARTY_NOTICES.md)。

Copyright 2026 H-Major
