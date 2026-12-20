<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="CurioTree" width="96" height="96" />
  <h1>CurioTree · 好奇树</h1>
  <p><strong>本地优先的非线性 AI 工作台：随时开分支，多线并行深入，脉络始终清晰。</strong></p>
  <p>
    <img alt="License" src="https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange.svg" />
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

**CurioTree** 是专为深度知识工作打造的 **非线性AI 工作台**。你可以针对回答中的任意片段或整条回复随时开启子分支，在独立隔离的上下文中并行推进多条思路，并借由双层并排视图与全景图随时回溯全局脉络。工作台统一接入 Codex、OpenCode、Antigravity 等多种 AI Harness，自动复用本机程序或按需一键安装，并原生整合文件上传与路径继承、隔离沙箱下的附件读取与联网搜索，以及面向同源 HTTPS 访问的性能和弱网体验优化。所有对话记录、草稿与附件均保存在本机，账号由服务电脑管理。调用远程模型时，仅向你所选的服务发送本次提问及所需的上下文内容。

## 功能特性

- **非线性树状对话与上下文隔离**：支持划词（覆盖正文、代码块、数学公式与 Mermaid 图表）或基于整条回答直接开启子分支，原文高亮标注并可双向回跳；各分支仅继承对应语境、彼此互不干扰，上下文优先保留原文并在超预算时按需自动压缩，多分支可并发流式提问（支持取消、中断重发与多版本重新生成）。
- **单 / 双层并排视图与全景图**：桌面端可并排对照父层与当前分支，在父层继续提问或再开新支路而不打断阅读；整棵对话树可随时展开全景图，全局俯瞰脉络、快速预览与跳转。
- **多 Harness 接入、本机复用与一键安装**：统一接入 Codex、OpenCode（含 Free、Go/Zen、主流官方提供商与自定义 OpenAI 兼容端点）、Antigravity（Google 账号与 Gemini API Key）及开发版 DeepSeek Harness，并保留离线 Fake 模式。自动识别并复用本机已有 CLI 或桌面端内置程序，缺失时可在页面内按需一键安装（支持国内镜像加速、断点续传与完整性校验，不污染系统 PATH），并支持已安装程序的版本更新与一键回退。
- **精细化模型控制与实时余量**：支持按节点独立绑定 Harness、模型、思考强度与回答详略度，后台标题生成与分支摘要可分别指定轻量模型；实时追踪并展示账号额度与分支上下文剩余容量。
- **文件上传、路径继承与同轮工具联用**：支持拖放、多选及粘贴截图上传文档与图片，资料自动沿对话路径向下游子分支继承并可指定本轮重点；通过隔离只读读取代理与本地 OCR 安全解析附件，支持在同一轮回答中兼顾授权附件读取与按需联网搜索。
- **同源访问**　生产页面、接口与实时连接共用 HTTPS 站点。服务电脑的本机入口和公网隧道入口分开，局域网 IP 直连已停用。
- **本地优先**　服务电脑保管对话、草稿与附件。沙箱、授权和备份范围见[账号版权限矩阵](docs/产品设计/多用户管理与身份认证系统PRD.md#3-角色权限矩阵)。
- **沉浸式富文本与纸感阅读体验**：原生渲染 Markdown、代码高亮、数学公式与 Mermaid 图表，内置多套低饱和纸感主题、自定义主题色及字号/阅读宽度调节，生成回答期间即可提前编写下一问。

## 近期更新

| 版本              | 日期       | 主要变化                                                                                                                                                                                                                                                                               |
| ----------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **v0.3.0** | 2026-12-20 | 多用户与身份认证分阶段开发中，暂勿用于生产。公网访问仍需外部身份认证。 |
| **v0.2.10** | 2026-12-20 | 首页可直接提问，切换与发送有即时反馈。对话分页并增量同步，前端构建成功后自动刷新。各 Harness 的设置集中在同一页，工作台设备可管理 Antigravity 和 DeepSeek Harness。 |
| **v0.2.9**  | 2026-12-19 | 开发版支持接入本机 DeepSeek Harness。悬停三横线按钮可展开桌面侧栏，右缘与顶栏一样渐隐。图钉随栏滑动，点击固定后显示无箭头的收起按钮。回答操作改为卡片下方的小图标，Markdown 默认使用「极简纸感」。设置改为全屏，与工作区共享侧栏宽度，窄屏使用分类抽屉。支持在本机设置中管理公网域名。 |
| **v0.2.8**  | 2026-12-18 | 接入 Antigravity；首问和续问均可直接输入，生成中可先写下一问。                                                                                                                                                                                                                         |
| **v0.2.7**  | 2026-12-18 | 分支上下文按需压缩，同一轮支持授权附件与联网搜索，支持复用 OpenCode 桌面端。顶栏悬停可选子分支，首问上方显示引文，侧栏一次展开一棵树，会话随提问和草稿编辑置顶，回答末尾可见时隐藏回底按钮。                                                                                           |

[查看完整版本更新与升级说明](CHANGELOG.md)

## 快速开始

### 前置要求

- 使用 **Codex** 需要可用账号。也可选择 [OpenCode](#使用-opencode) 或 [Antigravity](#使用-antigravity)。只体验界面可使用 Fake。
- 能联网下载依赖。配置脚本按需准备 `uv`、Node.js、`pnpm`、Python 3.12 和独立的 Codex ACP 连接组件，无需 `sudo`。普通和 `-cn` 脚本都不会安装 Codex CLI、OpenCode CLI 或 Antigravity CLI。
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

**开发分支正在切换到账号版。** 当前仅供隔离验证，原站点继续保持外部身份认证。先按[本机 HTTPS 准备](app/backend/README.md#一行命令启动前后端)设置独立的 `CURIOTREE_DATA`、仅含 localhost 的受信证书及受限私钥。禁止对生产目录试启动。

| 平台         | 前台启动                      | 后台静默启动                          | 停止后台服务                   |
| ------------ | ----------------------------- | ------------------------------------- | ------------------------------ |
| Linux / WSL2 | `./scripts/linux/dev.sh`    | `./scripts/linux/dev.sh --silent`   | `./scripts/linux/stop.sh`    |
| macOS        | `./scripts/macos/dev.sh`    | `./scripts/macos/dev.sh --silent`   | `./scripts/macos/stop.sh`    |
| Windows      | `.\scripts\windows\dev.ps1` | `.\scripts\windows\dev.ps1 -Silent` | `.\scripts\windows\stop.ps1` |

启动器会构建同版页面并打开 `https://localhost:8000/`，端口占用时使用实际打印的地址。前台按 Ctrl+C 停止。生产入口不启动 Vite 或热更新。独立前端开发可用[本机模拟](app/frontend/README.md)。

### 3. 选择问答服务

没有可用服务时也能打开工作台、浏览历史和编辑草稿。在新会话的输入框旁选择「配置 Codex」「配置 OpenCode」或「配置 Antigravity」，配置完成后返回原草稿，自行发送。

#### 使用 Codex

在**运行服务的电脑**上打开 Local 地址，进入 **设置 → Harness 设置 → Codex** 的「连接」区。

1. 先检测已有的 Codex CLI，再查找 CurioTree 专用副本、桌面端内置程序和旧项目副本。检测通过即可使用。WSL 只使用当前发行版内的 Linux 程序和凭据。
2. 找不到程序时，可以粘贴可信的程序绝对路径并点击「检测并使用」，也可直接点击「下载安装 Codex CLI」。下载仅供 CurioTree 使用，支持取消和续传，不修改系统 PATH。自动线路先访问官方源，慢网时比较国内镜像。还可选择「国内优先」或「仅官方源」。
3. 若只缺连接组件，点击「准备连接组件」。之前指定的程序失效时，可确认「改用此程序」、重新指定路径或「恢复自动检测」。
4. 点击「登录」。已有有效的本机登录时，可选择直接复用或新建独立凭据。独立登录保存在数据目录的 `codex-login/`。复用时，本机 CLI 登录失效也会影响 CurioTree。退出登录仅影响 CurioTree。
5. 授权完成后，在「模型」区选择默认模型、思考强度和展示范围。回到输入框确认组合，发送首问。

#### 使用 OpenCode

在 **设置 → 安全** 查看运行方式。默认「自动」优先使用服务所在系统的沙箱。Linux / WSL2 使用 Bubblewrap，Windows 使用 AppContainer，macOS 需要与所选程序兼容的签名组件。组件缺失且可安装时可在这里一键安装。

关闭沙箱或确认沙箱不可用时，OpenCode 仅接受本机调用。程序以当前用户权限直接运行，请只选可信程序。附件读取还需要独立隔离的解析器。已验证范围和 macOS 限制见[平台验证记录](docs/技术验证/Harness沙箱与安全设置验证.md)。

1. 在运行服务的电脑上打开 Local 地址，进入 **设置 → Harness 设置 → OpenCode** 的「连接」区。优先使用已有的 CLI。如果只装了 OpenCode 桌面端，点击「使用桌面端」即可复用内置程序，无需再安装 CLI。未识别时可填写可信的 OpenCode 2.x 程序或桌面端安装目录的绝对路径，点击「检测并使用」，也可一键安装 CLI。WSL 后端只使用当前发行版内的 Linux 程序。
2. 在 **提供商** 区点击「从本机导入」，选择服务所在系统当前用户的 OpenCode 提供商，点击「添加」。CurioTree 独立保存选中的连接，沿用原账户额度，不同步后续修改。也可手动添加 OpenCode Free、OpenCode 账户（网页授权或工作区 Key）、其他提供商或自定义 OpenAI 兼容服务。停用保留凭据和模型勾选，删除只清理本应用的连接。
3. 在 **模型** 区点击「设为默认」，选择思考强度并保存。新会话发送首问前即可在输入框选择 OpenCode。其他模型手动勾选后才出现在各个选择器中，包括标题辅助和分支摘要。
4. 每个模型旁的「档位」可以单独增删可选强度，也可以「恢复自动」。优先使用导入的档位，其次使用 OpenCode 原生目录。两者都没有时提供 `default`、`low`、`medium`、`high`、`xhigh`、`max`。不确定服务商支持哪些值时，选 `default` 沿用模型默认设置。

使用 OpenCode 2.5.1 及以上的 2.x 版本和支持工具调用的模型时，有两种用法。

- **查公开资料**　在「设置 → 模型与搜索」开启「按需联网搜索」，模型可按需将查询词发给 Exa。关闭后仍可使用远程模型。
- **读附件**　在输入框添加资料，或在子分支继承资料。该轮自动关闭搜索。读取器只读取已授权的附件，图片和扫描件靠本地 OCR 识别文字。读取到的片段会交给所选模型。可用格式以输入框为准。

免费额度有限，避免提交敏感内容。Go 超限后可能扣工作区余额，取决于 Console 的 `Use balance` 设置。Zen 按工作区余额计费，直连模型按供应商规则计费。检测到模型不代表已有权限。详见[接入与设置](docs/系统设计/专题设计/OpenCode接入与设置.md)。

#### 使用 Antigravity

1. 在运行服务的电脑上打开 **设置 → Harness 设置 → Antigravity** 的「连接」区，选择已有的 `agy`，或指定可执行文件的绝对路径。只装了桌面端仍需 CLI。Linux glibc x64（含相应的 WSL2 发行版）可以一键安装，下载可取消和续传。其他系统可按[官方指引](https://antigravity.google/docs/install/?tab=cli)安装后重新检测。
2. 点「添加连接」并取名。使用个人 Google 账号时先核对显示的账号再确认。Linux / WSL2 还可以独立登录其他账号。也可填写单独计费的 Gemini API Key。局域网访问已开启且系统沙箱可用时，其他设备能使用所有已启用的连接。
3. 回到输入框，选择 Antigravity 和带连接名的模型就能提问。要读取附件和联网搜索，请在「模型」区点「验证工具」，同时勾选两项并确认。验证会发送一次公开样例，可能消耗额度。[查看已验证范围](docs/技术验证/Antigravity接入验证.md)。

#### 更新或换回程序

在服务所在电脑打开 **设置 → Harness 设置 → 对应程序** 的「连接」区。Codex 与 OpenCode 共用一份清单，Antigravity 单独检查，每份清单每 24 小时最多自动检查一次，也可点「检查更新」。检查只读取版本信息。首次安装时，如果推荐版已下架或不兼容，会依次尝试最多两个已审核的备用版。没有备用版时会在页面说明。

CurioTree 安装的程序可以点「更新到推荐版」。正在回答时会等任务结束再切换，等待期间可取消。本机保留了可用旧版时，可以点「换回上一个版本」。自己安装的程序仍由原渠道更新。详见[安装与更新说明](docs/产品设计/Harness版本管理PRD.md)。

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
<summary><b>Windows 上登录 Codex 失败 / 端口 1455 被占用？</b></summary>

配置和启动都不会为 Codex 申请管理员权限或修改系统网络。点击「登录」时才尝试网页授权。浏览器没有自动打开时，可点「手动打开登录页」。回调端口被占用时，应用会自动切换到设备授权，点击「复制授权码并打开登录页」并按提示操作。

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
- **AI 接入**：Codex 和 OpenCode（ACP），并提供离线 Fake 模拟 Provider

## 参与贡献

欢迎提交 Issue 与 Pull Request！开发流程、提交规范与验证命令请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

本项目基于 [PolyForm Noncommercial License 1.0.0](LICENSE) 进行**源码可用（source-available）**授权，禁止商业使用；商业用途需另行取得授权。详见 [LICENSE](LICENSE) 与 [NOTICE](NOTICE)。

Copyright 2026 H-Major
