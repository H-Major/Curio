<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="88" height="88" />
  <h1>Curio</h1>
  <p><strong>在浏览器里直接使用 Codex、OpenCode、Antigravity 和 DeepSeek Harness</strong></p>
  <p>选中文字开分支，换个 Harness 接着问。在电脑上跑测试，用手机看结果、语音追问。</p>
  <p>
    <a href="#近期更新"><img alt="版本 0.3.11" src="https://img.shields.io/badge/version-0.3.11-green.svg" /></a>
    <a href="LICENSE.txt"><img alt="许可证 AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-blue.svg" /></a>
    <a href="#快速开始"><img alt="部署平台 Linux 和 WSL2" src="https://img.shields.io/badge/Host-Linux%20%7C%20WSL2-5365B9.svg" /></a>
    <a href="#多端访问"><img alt="跨平台访问 Windows、macOS、Linux 和移动端" src="https://img.shields.io/badge/Web-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Mobile-167D83.svg" /></a>
    <br />
    <a href="#3-选一款-harness"><img alt="Codex" src="https://img.shields.io/badge/Codex-20262E.svg" /></a>
    <a href="#3-选一款-harness"><img alt="OpenCode" src="https://img.shields.io/badge/OpenCode-544F68.svg" /></a>
    <a href="#3-选一款-harness"><img alt="Antigravity" src="https://img.shields.io/badge/Antigravity-7249C5.svg" /></a>
    <a href="#3-选一款-harness"><img alt="DeepSeek Harness" src="https://img.shields.io/badge/DeepSeek%20Harness-3169DD.svg" /></a>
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
    <b>简体中文</b> · <a href="README.en.md">English</a>
  </p>
  <p>
    <a href="#快速开始">快速开始</a> ·
    <a href="#功能特性">功能特性</a> ·
    <a href="#多端访问">多端访问</a> ·
    <a href="#常见问题">常见问题</a> ·
    <a href="#近期更新">近期更新</a> ·
    <a href="#文档">文档</a>
  </p>
</div>

**Curio 是一款可以自己部署的开源 AI 工作台。** 它直接调用你电脑上的 AI 工具（Harness）。在同一个网页里，你可以边聊边改文件、开终端、看 Git 差异，也可以拖入一份文档，让 AI 结合联网搜索写一份报告。

## 功能特性

### 一个问题，几条思路

> 搜索框每输入一个字就发一次请求，怎么优化？

假设 Codex 建议「给搜索框加上**防抖**，等用户停止输入 **300 毫秒**后再搜索」。选中「防抖」或「300 毫秒」，点「新建分支」，就能分头追问。

```text
优化搜索框请求
├── 防抖 → 为什么用防抖？节流也可以吗？
│   └── 拼音输入 → 怎么等我选好汉字再搜？
└── 300 毫秒 → 换成 200 毫秒会多发几次请求？
```

回到原对话，把 Codex 换成 OpenCode，问问它怎样避免旧请求的结果覆盖新结果。发送时，Curio 会从最近一条已完成的回答自动开分支。每个分支都沿用分叉前的对话，你随时能回到原处继续问 Codex。

桌面上可以并排对照原文和追问。打开全景图能预览整棵树，双击进入分支。侧栏也能在树形排列和按最近使用时间平铺之间切换。

### 打开仓库，边聊边改

管理员给项目选好工作目录，AI 就能用这台电脑上的工具链读代码、改文件、跑测试。接着上面的例子，可以直接说「给搜索框加上防抖，处理拼音输入，再写个测试，模拟先发出的请求最后才返回」。

| 想做什么 | 在工作区里怎么做 |
| --- | --- |
| 跟进 AI 的操作 | 展开回答下方的「执行详情」，查看计划、命令和代码差异，点文件名打开源码。需要你做选择时，直接在回答下方处理。 |
| 自己改几行 | 「文件系统」用不同颜色标出 Git 变更。编辑源码或在 Markdown 预览里勾选任务，按 Ctrl+S 或 ⌘+S 保存。 |
| 一边跑服务一边测 | 打开多个「终端」，把耗时命令放到后台运行。关掉页面后，换台设备还能接着看输出。 |
| 试两套实现 | 在「Git」里逐行对比改动、查提交历史。同一开发项目的对话分支共用目录。想同时试两套改法，可以新建一个 Git 工作树，给它单独建个项目。 |

### 用语音提问，把结果带走

- **按住说话。** 管理员在「设置 → 输入」下载一次语音模型。电脑和手机都能用麦克风听写，每次最长两分钟。运行 Curio 的电脑用 CPU 边听边转写，松手后文字插入光标处，改好再发。
- **带着资料提问。** 在「新聊天」里拖入文件、粘贴截图，或点「＋」添加附件。一次提问就能让 AI 结合附件和联网搜索整理结果。相关聊天可以移入同一个项目。
- **按回答找文件。** 独立聊天和普通项目里的每段对话都有自己的工作目录。AI 生成的文件随回答版本保存，点文件卡片就能下载。即使后来改写了同名报告，也能从旧回答下载当时的版本。

## 快速开始

自己部署，用首次启动时的**初始化码**创建管理员账号。加入已有站点，用管理员发来的**邀请码**注册。收到体验链接，打开后点「进入体验区」。

### 准备工作

用普通用户在 **Linux 或 WSL2（x86_64）** 中打开终端。Windows 用户在同一个 WSL2 发行版里安装 Curio 和要用的 Harness。其他电脑、平板和手机通过[浏览器访问](#多端访问)。

准备好 Git、Bash 4.3+、curl、tar、gzip、sha256sum 和 setsid。配置脚本会联网准备 Python 3.12、uv、Node.js 和 pnpm，并检查[沙箱运行条件](app/backend/src/isolation/README.md#运行条件)。

### 1. 下载并启动

```bash
git clone https://github.com/H-Major/Curio.git
cd Curio
./scripts/linux/setup.sh
./scripts/linux/dev.sh
```

在中国大陆下载依赖时，可把第三行换成 `./scripts/linux/setup-cn.sh`。

启动器会配置本机 HTTPS 并打开 `https://localhost:8000/`。如果端口已占用，打开终端打印的地址。首页预览可以切换「网页端」和「移动端」。点「关闭动画」就能亲手试试上面的搜索框示例。

### 2. 创建管理员账号

在这台电脑上点首页右上角「登录 / 注册」，输入终端显示的初始化码、邮箱和密码。初始化码有效期为 10 分钟，过期后按 Ctrl+C 停止服务，再运行 `./scripts/linux/dev.sh` 获取新码。平时收藏站点的 `/app` 就能直达工作区。

<a id="4-选择问答服务"></a>

### 3. 选一款 Harness

Harness 是负责调用模型、读写文件和执行命令的程序。Curio 启动时会在后台查找本机程序，为管理员接入已有的有效登录、订阅和密钥。**输入框里已有可用模型时，选中就能提问。**

要接入新工具，打开「设置 → Harness 设置」，选择下面任意一款。管理员在「程序管理」里点「一键安装」或「使用已有程序」，然后打开「全局启用」。程序已启用时，直接点「添加连接」登录或填写密钥。

| Harness | 连接方式 |
| --- | --- |
| [Codex](#使用-codex) | ChatGPT 订阅或 OpenAI API Key |
| OpenCode | OpenCode Free、OpenCode 账号、工作区 Key、服务商 API Key 或自定义服务 |
| Antigravity | Google 订阅或 Gemini API Key。单独登录 Google 账号时，按提示把授权后的完整地址粘贴回 Curio。 |
| DeepSeek Harness | DeepSeek 订阅、官方 API Key 或自定义服务。订阅在运行 Curio 的电脑上完成授权，之后可跨设备使用。 |

管理员可在对应的 Harness 设置里管理「本机原生复用」、更新或回退程序，在「设置 → 安全」添加允许的自定义服务地址。

### 4. 发出第一问

点「新聊天」，选好 Harness 和模型，发出[示例里的问题](#一个问题几条思路)。回答完成后，可以选中文字追问，也可以右键点击整条回答，选择「新建分支」。

点输入框旁的 Harness 名称或图标，可调整模型、思考强度和回答篇幅。每个项目会记住上次使用的工具，以及各工具的模型和思考强度。点「＋」能查看上下文余量。工具提供额度信息时，这里也会显示剩余额度。

### 5. 在部署机开发项目

1. 管理员点侧栏「项目」旁的「＋」，在「工作目录」点「浏览」，选择已有仓库或新建目录。留空即可创建普通项目。已有项目可以从「… → 工作目录」设置。
2. 直接发任务，例如「读一下项目说明，找出搜索框的实现，告诉我该改哪几个文件」。点输入框旁的目录，打开文件系统、终端和 Git。
3. 需要逐次查看工具请求时，在「设置 → 模型与搜索 → 工具权限」选择「手动审批」，从下一次发送起生效。默认的「自动审批」允许工具直接修改文件、运行命令。

开发项目默认使用启动 Curio 的系统账号，命令沿用这个账号的文件权限。需要单独划定访问范围时，可配置[独立开发账号](docs/系统设计/专题设计/管理员开发项目.md#独立开发账号)。

## 多端访问

电脑上开始的任务，可以在手机上看进度、处理审批、接着提问。用同一账号登录，对话、草稿和已读状态会同步。侧栏绿点表示后台回答已完成，红点表示失败或中断。

### 在手机上打开工作区

1. 准备一个 HTTPS 域名和通往运行 Curio 的电脑的加密隧道。先按 Ctrl+C 停止前台服务。在仓库根目录执行下面的命令，使用自定义数据目录时把第一行换成原来的绝对路径。

   ```bash
   export CURIO_DATA="$HOME/.curio-local/instance"
   export CURIO_TUNNEL_PORT=8001
   ./scripts/linux/dev.sh
   ```

2. 将隧道指向[专用入口](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口) `http://127.0.0.1:8001`，保留原始 Host 和 Origin，支持 HTTPS 与 WebSocket（WSS）。使用 Cloudflare Tunnel 时保留 Access 身份验证。
3. 在运行 Curio 的电脑上，用管理员账号打开「设置 → 公网访问」，添加域名并开启「开放公网访问」。手机浏览器打开该域名，用原账号登录。

### 邀请其他人注册

管理员在「设置 → 安全」开启沙箱，在「设置 → 用户管理」打开「开放普通用户注册、登录」，生成一次性邀请码。每人用自己的账号登录，分别管理项目、对话、附件和模型连接。

### 给访客分享体验链接

开启沙箱并配置公网域名后，在「设置 → 用户管理 → 体验模式」勾选要分享的连接和模型，开启体验模式，点「复制体验链接」。

访客点「进入体验区」后共用一个工作区，可以接着编辑彼此的草稿，也能查看、修改和删除其中的内容。模型调用使用分享者的额度。管理员可以随时关闭体验或重新生成链接。

## 常见问题

<a id="使用-codex"></a>

<details>
<summary><b>怎么用 ChatGPT 订阅登录 Codex？</b></summary>

在「设置 → Harness 设置 → Codex」中点「添加连接 → 登录 Codex」。本机浏览器会打开官方授权页。手机通过公网域名登录时，按提示使用设备码。本机网页授权后无法跳回 Curio 时，取消授权，重新添加连接并选「改用设备码登录」。

使用设备码前，在 ChatGPT 的安全设置中启用设备代码登录，再到官方页面输入设备码。网络配置见[出站代理](app/backend/README.md#harness-出站代理)。

</details>

<details>
<summary><b>日常怎么启动和停止？</b></summary>

首次创建管理员后，运行 `./scripts/linux/dev.sh --silent` 可在后台启动，运行 `./scripts/linux/stop.sh` 停止。前台运行时按 Ctrl+C 停止。使用自定义数据目录或公网隧道时，保持启动和停止时的环境变量一致。

</details>

<details>
<summary><b>对话和文件存在哪里？怎么备份？</b></summary>

Curio 在本机的 `~/.curio-local/instance` 目录保存账号、对话、草稿和附件。提问时，所选模型服务会收到问题、相关上下文和本次使用的文件内容。开启联网搜索后，搜索词会发给搜索服务。

在「设置 → 数据备份与恢复」管理个人备份。开发项目的源码保存在所选目录，随仓库单独备份。升级或迁移整台电脑时，按[整机备份与恢复](app/backend/README.md#账号版整机恢复)操作。

</details>

<details>
<summary><b>在 WSL 中申请或续期证书后，怎样更新 NATAPP？</b></summary>

在申请证书的 WSL 发行版中，打开 `/etc/letsencrypt/live/<域名>/`。将 `fullchain.pem` 的完整内容填入自己的 NATAPP 配置页「证书内容（Certificate）」，将 `privkey.pem` 的完整内容填入「证书密钥（Private Key）」。两项都保留 BEGIN、END 行和中间的换行。保存后在浏览器查看域名证书的新到期日。

</details>

## 开发联调与演示

默认启动命令运行生产模式。修改 Curio 本身时，开发模式提供前端热更新和后端空闲时自动重启。两种模式共用账号与数据，切换前先停止当前服务。开发站地址为 `https://curio-dev.localhost:8100/`。

| 环境 | 配置依赖 | 启动开发模式 | 停止开发模式 |
| --- | --- | --- | --- |
| Linux / WSL2 | `./scripts/linux/setup.sh` | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS | `./scripts/macos/setup.sh` | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows PowerShell | `.\scripts\windows\setup.ps1` | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

Windows 原生版和 macOS 的 Harness 运行环境正在适配。体验界面可以在 `app/frontend` 下执行 `pnpm dev`，使用[内置模拟数据](app/frontend/README.md#快速启动)。三套配置脚本均提供 `setup-cn` 镜像版本。

## 近期更新

| 版本 | 日期 | 主要变化 |
| --- | --- | --- |
| **v0.3.11** | 2026-12-26 | 未读提醒跨设备同步。执行详情实时展示命令和文件差异，点文件名直达源码。修复 Codex 与 Antigravity 的余量显示。升级前停服备份，个人库升至 0016。 |
| **v0.3.10** | 2026-12-25 | 新增本地语音输入和统一工具审批。切换 Harness 后发送自动开分支，文件树按 Git 状态着色。升级前停服备份，个人库升至 0015。 |
| **v0.3.9** | 2026-12-25 | 项目分别记住工具、模型和思考强度。旧版「原生默认」会话续问时选择具体模型。修复异步续答和文件遗漏。 |
| **v0.3.8** | 2026-12-25 | 独立聊天、普通项目和开发项目都能按回答版本下载文件。修复手机输入框折行后的高度问题。 |
| **v0.3.7** | 2026-12-24 | 部分 Codex 和 OpenCode 会话可从指定回答派生原生会话。右侧栏整合资料和 Git 工具。网络中断后自动核实发送与停止结果。 |

[完整更新记录与升级说明](CHANGELOG.md)

## 文档

- [前端开发](app/frontend/README.md) · [后端部署与维护](app/backend/README.md) · [三种运行模式](docs/系统设计/专题设计/三种运行模式.md)
- [Harness 自动接入](docs/产品设计/Harness自动接入与依赖托管PRD.md) · [开发项目](docs/产品设计/管理员开发项目PRD.md) · [分支上下文](docs/系统设计/专题设计/上下文管理.md)
- [系统架构](docs/系统设计/系统总体设计.md) · [文档导航](docs/AGENTS.md) · [项目状态](docs/docs-for-agents/项目状态.md)

## 参与贡献

欢迎通过 [Issues](https://github.com/H-Major/Curio/issues) 分享使用场景、报告问题，或提交 Pull Request。开发流程和验证方法见[贡献指南](CONTRIBUTING.md)。

## 许可证

Curio 采用 [GNU AGPLv3](LICENSE.txt)（`AGPL-3.0-only`）。通过网络提供修改版服务时，按第 13 条向使用者提供该版本的完整对应源码。

[版权声明](NOTICE) · [第三方许可](THIRD_PARTY_NOTICES.md) · Copyright 2026 H-Major
