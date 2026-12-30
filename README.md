<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="88" height="88" />
  <h1>Curio</h1>
  <p><strong>开源、自部署的个人 AI 工作台。</strong></p>
  <p>直连多款主流 Harness，思路随时分叉。<br />在电脑上写代码跑测试，在手机上看进度、开口接着问。</p>
  <p>
    <a href="#近期更新"><img alt="版本 0.4.10" src="docs/assets/badges/version.svg" height="28" /></a>
    <a href="LICENSE.txt"><img alt="许可证 AGPL V3" src="docs/assets/badges/license.svg" height="28" /></a>
    <a href="#快速开始"><img alt="支持平台 Windows、Linux、WSL 和 macOS" src="docs/assets/badges/platforms.svg" height="28" /></a>
    <a href="docs/系统设计/专题设计/ACP协议代理.md#统一入口"><img alt="Agent Client Protocol" src="docs/assets/badges/acp.svg" height="28" /></a>
    <br />
    <a href="app/backend/README.md"><img alt="Python 3.12" src="docs/assets/badges/python.svg" height="28" /></a>
    <a href="app/backend/README.md"><img alt="FastAPI" src="docs/assets/badges/fastapi.svg" height="28" /></a>
    <a href="app/frontend/README.md"><img alt="Vue 3" src="docs/assets/badges/vue.svg" height="28" /></a>
    <a href="app/frontend/README.md"><img alt="Vite 6" src="docs/assets/badges/vite.svg" height="28" /></a>
  </p>
  <p>
    <b>简体中文</b> · <a href="README.en.md">English</a>
  </p>
  <p>
    <a href="#快速开始">快速开始</a> ·
    <a href="app/remote/deploy/README.md#quick-deploy"><strong>一键部署与更新中转站</strong></a> ·
    <a href="#功能特性">功能特性</a> ·
    <a href="#多端访问">多端访问</a> ·
    <a href="#常见问题">常见问题</a> ·
    <a href="#近期更新">近期更新</a> ·
    <a href="#文档">文档</a>
  </p>
</div>

> **[一键部署与更新中转站](app/remote/deploy/README.md#quick-deploy)**　在源码根目录运行。首次按提示填写 SSH 地址、中转域名或公网 IP、登录和证书方式。更新使用当前代码，沿用原配置、管理员和账号。
>
> ```bash
> uv run --no-project --python 3.12 python app/remote/deploy/deploy.py  # 首次部署
> uv run --no-project --python 3.12 python app/remote/deploy/deploy.py --update  # 更新已有中转站
> ```

Curio 将你电脑上的主流 AI 工具（Harness）汇聚到个人 AI 工作台——直接调用 **Codex**、**OpenCode**、**Antigravity** 与 **DeepSeek Harness**，原生复用已有订阅与密钥，无需在多个客户端间来回切换。对话、改代码、开终端、看 Git 差异，一气呵成；拖入一份文档，结合联网搜索，片刻成稿。一切，都运行在你的掌控之中。

## 下载 Curio v0.4.10

[v0.4.10 正式版](https://github.com/H-Major/Curio/releases/tag/v0.4.10)提供以下下载。升级前请停服备份实例数据。v0.4.10 桌面窗口可在「设置 → 检查更新」检查新版或关闭自动下载，安装前会询问。本机浏览器从「设置 → 本地访问密码」查看更新。

| 系统 | 推荐下载 | 其他格式 |
| --- | --- | --- |
| Windows x64 | [![安装版 EXE](https://img.shields.io/badge/%E5%AE%89%E8%A3%85%E7%89%88%20EXE-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.4.10/Curio-0.4.10-windows-x64-setup.exe) | [![便携版 ZIP](https://img.shields.io/badge/%E4%BE%BF%E6%90%BA%E7%89%88%20ZIP-475569)](https://github.com/H-Major/Curio/releases/download/v0.4.10/Curio-0.4.10-windows-x64-portable.zip) |
| macOS 14+ · Apple Silicon | [![DMG](https://img.shields.io/badge/DMG-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.4.10/Curio-0.4.10-macos-arm64.dmg) | |
| Linux x86_64 | [![AppImage](https://img.shields.io/badge/AppImage-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.4.10/Curio-0.4.10-linux-x86_64.AppImage) | [![Debian · Ubuntu DEB](https://img.shields.io/badge/Debian%20%C2%B7%20Ubuntu%20DEB-475569)](https://github.com/H-Major/Curio/releases/download/v0.4.10/Curio-0.4.10-linux-amd64.deb) [![tar.gz](https://img.shields.io/badge/tar.gz-475569)](https://github.com/H-Major/Curio/releases/download/v0.4.10/Curio-0.4.10-linux-x86_64.tar.gz) |

## 功能特性

### 主流 Harness，直接上场。

不必为不同模型反复切换客户端。Curio 直接驱动你电脑上的多款主流 AI 工具（Harness），把它们统一带进同一个工作台。

- **四款主流，开箱直连。** 原生接入 **Codex**、**OpenCode**、**Antigravity** 与 **DeepSeek Harness**，一键安装或直接复用本机已有程序。
- **订阅与密钥，物尽其用。** 直接沿用你已有的 ChatGPT、Google、DeepSeek、OpenCode 订阅或官方与自定义 API Key，告别重复付费与繁琐配置。
- **同屏混用，无缝接力。** 对话中途随时切换不同 Harness，同一问题轻松听取多位高手的不同解法；每个项目自动记住你偏好的工具与模型。

### 思路分叉，各行其道。

线性聊天装不下发散的思考。选中回答里的任意词句，顺势开出一条新分支——主线不乱，支线自由生长。

> 「搜索框每输入一个字就发一次请求，怎么优化？」

假如 Codex 建议加上 **防抖**，停顿 **300 毫秒** 后再搜索。划选关键词，几条追问即刻分头展开：

```text
优化搜索框请求
├── 防抖 → 为什么不用节流？
│   └── 拼音输入 → 怎么等选完汉字再搜？
└── 300 毫秒 → 改成 200 毫秒会多发多少请求？
```

- **换个 Harness，换个视角。** 回到原处，把 Codex 换成 OpenCode 追问并发竞态，Curio 自动从上一条回答派生新分支。上下文完整承接，原对话毫发无损。
- **全貌与细节，一览无余。** 桌面端支持并排对照原文与追问，全景图让你鸟瞰整棵对话树；侧栏可在树形结构与最近列表间随心切换。

### 代码、终端与 Git，同屏就位。

绑定本地代码仓库，AI 就能直接动用你电脑上的完整工具链——读源码、改文件、跑测试，一站直达。

- **每一步，清清楚楚。** 回答下方实时呈现执行计划、命令输出与彩色代码差异，点击文件名直达源码；需要你拍板时，在对话中一键审批。
- **顺手改，立刻见效。** 文件树按 Git 状态直观着色，源码随点随改，Markdown 支持预览并直接勾选任务。
- **后台跑，换端也能看。** 多终端并行工作，耗时服务与测试留在后台运行。合上电脑，换台设备依然能实时查看输出。
- **放手试，不怕弄乱。** 内置逐行 Git 差异与提交历史。想并行验证两套改法？建一个 Git 工作树，各跑各的。

### 开口就问，成稿带走。

- **按住说话，本机转写。** 在设置中下载一次语音模型，即可在电脑或手机上按住听写。转写全程运行在部署机本地，隐私不离机。
- **拖入资料，联网成稿。** 拖进文档、贴上截图，让 AI 在同一轮回答中结合附件与联网搜索，直出完整结论。
- **每个版本，各留其档。** AI 生成的报告与文件随回答版本独立保存。即便后续反复改写同名文件，依然能回到旧回答，下载当时的那一版。

## 快速开始

### 准备工作

支持在 **Windows x64、Linux x86_64 或 WSL2 x86_64** 上以普通用户部署。Windows 原生运行无需 WSL。其他设备通过[浏览器访问](#多端访问)。

Linux 与 WSL2 请预先具备 Git、Bash 4.3+、curl 及常规 Linux 系统工具（tar、gzip、sha256sum、setsid）。配置脚本会自动安装 Python 3.12、uv、Node.js 与 pnpm。详见[原生运行条件](app/backend/src/isolation/README.md#运行条件)。

### 1. 安装并启动

Windows x64 在仓库根目录的 PowerShell 中执行以下命令。大陆网络可将第一条改为 `.\scripts\windows\setup-cn.ps1`。

```powershell
.\scripts\windows\setup.ps1
.\scripts\windows\dev.ps1
```

Linux 或 WSL2 使用 Bash。

```bash
git clone https://github.com/H-Major/Curio.git
cd Curio
./scripts/linux/setup.sh
./scripts/linux/dev.sh
```

中国大陆环境可将第三行替换为 `./scripts/linux/setup-cn.sh`。

Linux / WSL2 源码版运行 setup 后可用 `curio` 打开浏览器。已有实例时沿用其模式、端口和协议，未运行时后台启动生产模式。安装脚本不会覆盖已有命令。若 `~/.local/bin` 未加入 PATH，可直接运行 `./scripts/linux/open-curio.sh`。

启动器默认打开 `http://localhost:8000/app`，仅限本机访问，无需安装证书。若端口被占用，请以终端显示的地址为准。默认直接进入工作台。HTTPS 首页保留交互演示。

### 本机 Harness 接入

所有平台共用 `CURIO_REQUIRE_HARNESS_ACCEPTANCE`，默认 `off`。发现可用的 Codex、OpenCode、Antigravity 或 DeepSeek 后直接允许启用，缺少验收记录或历史验收失败均不阻止接入。设为 `on` 并重启可恢复原验收流程。 仍保留手动停用、文件完整性检查与明确撤销的限制。

### 连接自己的其他电脑

**升级提示**　旧匿名中转账号需按站点要求重新注册。本地访问沿用原密码和工作区。详见[升级说明](CHANGELOG.md)。

点击左上角的电脑图标，选「添加连接」进入「设置 → 远程连接」。确认预填的 `https://relay.curio.net.cn` 或填写可信的[自建站点](app/remote/deploy/README.md)。默认凭邀请码注册，站点限额开放期间免填，之后各端用同一中转用户名和密码登录。电脑登录后默认允许同一账号的设备连入，可从电脑列表或站点网页选机。只想连接其他电脑时，关闭「允许其他设备连接本机」。中转站能读取转发内容。暂停保留登录，退出则清除。源码运行时先按[构建说明](app/remote/README.md)准备匹配的代理和站点版本。

### 选择 HTTP 或 HTTPS

所有平台、生产与开发模式都读取同一个启动变量 `CURIO_HTTPS`。浏览器与桌面窗口沿用服务协议，登录、问答和文件操作共用同一实例。切换前先停服，保留原 `CURIO_DATA`，重新启动后可能需要登录。

| 启动设置 | 本机 | 旧单机入口 |
| --- | --- | --- |
| 不设置或 `off` | HTTP 与 WS，跳过证书管理 | 禁用局域网和公网入口，忽略隧道端口 |
| `on` | HTTPS 与 WSS，自动管理本机证书，也可[手动配置](app/backend/README.md#手动提供本机证书) | 默认仍关闭，需另行配置专用入口、域名和访问开关 |

在启动命令前，Windows PowerShell 使用 `$env:CURIO_HTTPS = "on"`，Linux、WSL2 和 macOS 使用 `export CURIO_HTTPS=on`。改回 `off` 可关闭旧域名入口。此设置不影响独立启用的远程连接，也不改变模型服务的连接协议。

### 2. 进入工作台

默认 HTTP 仅本机使用，直接进入工作台。首次使用时等待检测完成，确认 Harness、模型和思考强度即可开始聊天。可在「设置 → 本地访问密码」提前设密。

开启 HTTPS 后，首次打开 `/app` 时如未设密码，请先在本机设置。原有用户沿用原密码，升级时清空本地登录邮箱，保留工作区。这个密码与中转账号相互独立。

> **共享电脑请使用 HTTPS。** 切回 HTTP 后，即使已设置密码也会免登录。能访问本机回环端口的其他用户和程序同样可以取得管理员权限，包括操作文件和终端。请勿转发本机端口。

> 站点只保留一位管理员和共享体验账号。首次升级后如要继续分享，请核对模型选择，重新开启体验并发送新链接。

<a id="4-选择问答服务"></a>

### 3. 接入主流 Harness

启动时会在后台自动发现本机程序，并为管理员接入已有的有效登录、订阅与密钥——**输入框里已有可用模型时，选好就能直接提问。** 如需接入更多主流 Harness，前往「设置 → Harness 设置」，一键安装或选用本机已有程序，启用后添加连接即可：

| Harness | 支持的连接方式 |
| --- | --- |
| [Codex](#使用-codex) | ChatGPT 订阅 / OpenAI API Key |
| OpenCode | OpenCode Free / OpenCode 账号 / 工作区 Key / 服务商 API Key / 自定义服务 |
| Antigravity | Google 订阅 / Gemini API Key |
| DeepSeek Harness | DeepSeek 订阅（本机授权，跨设备可用）/ 官方 API Key / 自定义服务 |

在对应 Harness 的设置页管理程序更新与版本回退。「连接」区自动列出本机来源，可逐条启停或点击「刷新来源」。如需保存独立副本，在服务电脑上选择「添加连接 → 从本机导入」。OpenCode 和 DeepSeek Harness 可在「添加连接 → 自定义服务」直接填写 HTTPS 服务地址、模型 ID 和可选的 API Key。更换地址请使用「替换连接」。

<a id="5-在部署机开发项目"></a>

### 4. 开始对话，或打开本地仓库

- **自由对话与分支**：点击「新聊天」，选好引擎与模型即可开聊。划选任意词句，或右键整条回答，随时开出新分支。每个项目都会自动记住你常用的引擎、模型与思考强度。
- **接入代码仓库**：新建项目并指定本地工作目录，即刻启用文件系统、多终端与 Git 面板。工具默认自动执行，如需逐项把关，可在「设置 → 模型与搜索 → 工具权限」切至手动审批；需要单独划定文件访问范围时，可配置[独立开发账号](docs/系统设计/专题设计/管理员开发项目.md#独立开发账号)。

## 多端访问

> **桌面起头，掌心收尾。**
> 同一账号登录，对话、草稿与未读提醒跨设备实时同步。电脑上跑着任务，出门在外也能用手机看进度、做审批、接着追问。

### 在手机上打开工作区

1. 备好 HTTPS 域名和通往部署机的加密隧道。先按 `Ctrl+C` 停掉当前前台服务，在仓库根目录运行（若使用自定义数据目录，请将首行替换为原绝对路径）：

   ```bash
   export CURIO_DATA="$HOME/.curio-local/instance"
   export CURIO_HTTPS=on
   export CURIO_TUNNEL_PORT=8001
   ./scripts/linux/dev.sh
   ```

2. 将隧道指向[专用入口](docs/系统设计/专题设计/多用户管理与身份认证系统.md#独立入口) `http://127.0.0.1:8001`，保留原始 `Host` 与 `Origin`，并支持 HTTPS 和 WebSocket（WSS）；使用 Cloudflare Tunnel 时保持 Access 身份验证开启。
3. 在本机进入「设置 → 公网访问」，添加域名并开启公网访问。随后用手机浏览器打开该域名登录即可。

### 给完全可信的熟人分享体验链接

公网域名就绪后，进入「设置 → 体验模式」，勾选要开放的连接和模型，再开启并复制链接。重置链接或关闭体验可以撤销访问。

> 体验者共用工作区，能查看、修改和删除其中的内容，调用消耗你的额度。体验区不提供真实目录、Git、终端或敏感设置入口。体验任务和管理员问答都在服务电脑上运行，**系统提示词无法限制操作系统权限**。只向完全可信的人分享，请勿公开链接。

## 常见问题

<a id="使用-codex"></a>

<details>
<summary><b>怎么用 ChatGPT 订阅登录 Codex？</b></summary>

前往「设置 → Harness 设置 → Codex」，点击「添加连接 → 登录 Codex」。本机浏览器会自动打开官方授权页；在手机上通过公网访问时，按提示使用设备码登录。如果本机授权后无法跳回 Curio，取消后重新添加并改选「改用设备码登录」。

服务端优先沿用终端代理，Windows 和 macOS 还可自动读取手动系统代理，支持常见的双栈 Fake-IP。使用设备码前，需先在 ChatGPT 安全设置中开启设备代码登录。代理配置见[出站代理](app/backend/README.md#harness-出站代理)。

</details>

<details>
<summary><b>日常怎么启动和停止？</b></summary>

初始化完成后，运行 `./scripts/linux/dev.sh --silent` 即可后台启动，运行 `./scripts/linux/stop.sh` 停止；前台运行按 `Ctrl+C` 停止。使用自定义数据目录或公网隧道时，启停需保持相同的环境变量。

</details>

<details>
<summary><b>数据存在哪里？怎么备份？</b></summary>

账号、对话、草稿与附件默认保存在部署机的 `~/.curio-local/instance`。提问时，问题、上下文与本次使用的文件内容会发往所选模型服务；开启联网搜索时，搜索词会发往搜索服务。

个人备份在「设置 → 数据备份与恢复」中管理，开发项目源码随各自仓库备份。整机升级或迁移见[整机备份与恢复](app/backend/README.md#账号版整机恢复)。

</details>

<details>
<summary><b>在 WSL 中申请或续期证书后，怎样更新 NATAPP？</b></summary>

在申请证书的 WSL 发行版中打开 `/etc/letsencrypt/live/<域名>/`，将 `fullchain.pem` 完整内容填入 NATAPP 配置页「证书内容（Certificate）」，将 `privkey.pem` 完整内容填入「证书密钥（Private Key）」。保留 BEGIN、END 行与中间换行，保存后在浏览器核对新到期日即可。

</details>

## 开发联调与演示

默认启动为生产模式。参与 Curio 开发时，可切至开发模式以获得前端热更新与后端空闲自动重启。两种模式共用数据，切换前请先停止当前服务；开发站默认地址为 `http://curio-dev.localhost:8100/`，设置 `CURIO_HTTPS=on` 后使用同主机和端口的 HTTPS 地址。

| 环境 | 配置依赖 | 启动开发模式 | 停止开发模式 |
| --- | --- | --- | --- |
| Linux / WSL2 x86_64 | `./scripts/linux/setup.sh` | `./scripts/linux/dev.sh --mode development` | `./scripts/linux/stop.sh --mode development` |
| macOS ARM64 | `./scripts/macos/setup.sh` | `./scripts/macos/dev.sh --mode development` | `./scripts/macos/stop.sh --mode development` |
| Windows x64 PowerShell | `.\scripts\windows\setup.ps1` | `.\scripts\windows\dev.ps1 -Mode development` | `.\scripts\windows\stop.ps1 -Mode development` |

Windows x64 各版本使用[同一套验收](docs/技术验证/Windows无WSL验收交接.md)，不区分 Windows 10、11、家庭版或专业版。Windows x64 和 macOS ARM64 均已开放四款 Harness 原生问答和本地开发项目。macOS 14 及以上的 Apple Silicon 设备可使用 DMG 安装，签名与公证状态见各版本发布说明。仅需体验界面，可在 `app/frontend` 下运行 `pnpm dev` 使用[内置模拟数据](app/frontend/README.md#快速启动)。三套脚本均提供 `setup-cn` 大陆镜像版本。

**[桌面窗口](app/desktop/README.md)**　Windows x64 默认打开 WebView2 窗口，启动失败自动打开浏览器。Apple Silicon 上的 macOS 14 及以上双击安装版打开 WKWebView 窗口。macOS 源码版可用 `./scripts/macos/dev.sh --open desktop` 显式开窗。关闭窗口不停止后台服务。Windows 安装版点 × 隐藏到托盘，单击托盘图标恢复原窗口，右键菜单可退出 Curio。

## 近期更新

未发布的[源码更新](CHANGELOG.md#未发布)包括设置页官网入口、中转注册提示改进和启动器直达工作区。

| 版本 | 日期 | 主要变化 |
| --- | --- | --- |
| **v0.4.10** | 2026-12-30 | 中转站可限额免邀请码注册。加快模型列表显示，安装更新时自动等待短请求结束。 |
| **v0.4.9** | 2026-12-30 | 中转账号支持邀请码注册、用户名和密码登录。添加连接直达设置，暂停保留登录。本机 HTTPS 登录无需邮箱。 |
| **v0.4.8** | 2026-12-30 | 修复清空重输时 Harness 和模型回退的问题。桌面端启动时检查更新，设置新增独立更新页。自建中转站新增 [Web 管理后台](app/remote/deploy/README.md#首次登录管理后台)，需单独升级。介绍页演示完整进入视野后播放一次。 |
| **v0.4.7** | 2026-12-30 | 新增默认关闭的远程连接，可在多机标签间切换工作区，支持局域网直连和自建中转站。 |
| **v0.4.6** | 2026-12-30 | 三端发行包自动检查正式版，可关闭自动下载，安装前需确认。回答篇幅可选「默认」。个人库升至 0019，升级前请停服备份。 |

[完整更新记录与升级说明](CHANGELOG.md)

## 文档

- [前端开发](app/frontend/README.md) · [后端部署与维护](app/backend/README.md) · [三种运行模式](docs/系统设计/专题设计/三种运行模式.md)
- [Harness 自动接入](docs/产品设计/Harness自动接入与依赖托管PRD.md) · [开发项目](docs/产品设计/管理员开发项目PRD.md) · [分支上下文](docs/系统设计/专题设计/上下文管理.md)
- [系统架构](docs/系统设计/系统总体设计.md) · [文档导航](docs/AGENTS.md) · [项目状态](docs/docs-for-agents/项目状态.md)

## 参与贡献

欢迎通过 [Issues](https://github.com/H-Major/Curio/issues) 分享使用场景、反馈问题，或提交 Pull Request。开发流程与验证方式见[贡献指南](CONTRIBUTING.md)。

## 许可证

Curio 采用 [GNU AGPLv3](LICENSE.txt)（`AGPL-3.0-only`）。通过网络提供修改版服务时，须按第 13 条向使用者提供该版本的完整对应源码。

[版权声明](NOTICE) · [第三方许可](THIRD_PARTY_NOTICES.md) · Copyright 2026 H-Major
