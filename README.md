<div align="center">
  <img src="app/frontend/public/favicon.svg" alt="Curio" width="88" height="88" />
  <h1>Curio</h1>
  <p><strong>开源、自部署的个人 AI 工作台。</strong></p>
  <p>让你的 AI Agent 彼此连接。</p>
  <p>
    <a href="#近期更新"><img alt="版本 0.5.15" src="docs/assets/badges/version.svg" height="28" /></a>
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
    <a href="#download">下载 Curio</a> ·
    <a href="https://chat.curio.net.cn/#preview">实机预览</a> ·
    <a href="https://link.curio.net.cn/connect">远程连接</a>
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

同时用几款 Harness，得在不同窗口来回切？几台电脑都在跑任务，得挨个查进度？多个 Agent 一起干活，还得你替它们传话？

Curio 运行在你自己的电脑上。你可以在同一个工作台调用多款 Harness，在手机上接着处理电脑上的任务，也能让不同会话里的 Agent 直接交流。

## 功能特性

### 多端互联

在电脑上启动任务，出门后用手机浏览器看进度、审批操作或接着追问。手机侧栏可以查看「全部设备」的项目和聊天，也可以切换到指定电脑。

保持电脑在线并运行 Curio，在「设置 → 远程连接」[登录中转账号](#连接自己的其他电脑)并允许其他设备连接。然后在手机上打开[远程连接](https://link.curio.net.cn/connect)，登录同一账号并选中电脑。

### 多 Agent 跨设备协作

在输入框键入 `@` 选择要引用的会话，桌面端也可以从侧栏拖入会话。发送引用后，当前 Agent 就能给对方发消息，即使两个会话分别在不同的已连接电脑上。引用仅授予发送消息的权限。

例如，让前端 Agent 向后端确认分页参数，等后端回复后继续接入接口。

### 远程查看文件、运行命令

打开绑定了本地目录的开发项目，在手机、平板或电脑上都能通过右侧栏浏览文件、编辑代码、运行测试和核对 Git 差异。命令在项目所在的电脑上执行。换台设备后，可以继续查看后台终端的输出。

### 一个工作区，多款 Harness

Curio 会自动识别本机已安装的 **Codex**、**OpenCode**、**Antigravity** 和 **DeepSeek Harness**。按各 Harness 支持的方式连接已有订阅账号或 API Key，接入一款就能开始。提问时点输入框旁的模型名，就能选用已连接的账号和模型。

### 分支对话、语音输入与资料

- **从回答另开一条分支。** 划选文本就能沿用原语境继续追问。桌面端可以并排查看原对话和分支，或打开全景图查看会话关系。
- **按住说话。** 在本机 Curio 的「设置 → 输入与语音」下载模型后即可听写。连接其他电脑时仍在本机识别，音频不离开本机。手机和远程网页暂不支持。
- **带着资料提问。** 上传文档和截图，可以结合联网搜索生成报告。生成的文件随对应回答保存，回到旧回答就能下载当时的版本。

<a id="download"></a>

## 下载 Curio v0.5.15

[v0.5.15 正式版](https://github.com/H-Major/Curio/releases/tag/v0.5.15)提供以下下载。升级前请停服备份实例数据。从 v0.5.14 升级无需迁移数据库或升级中转站。更早版本请查阅[升级说明](CHANGELOG.md)。桌面窗口可在「设置 → 检查更新」检查新版，或分别关闭默认开启的自动下载和自动安装。本机浏览器从「设置 → 本地访问密码」查看更新。

| 系统 | 推荐下载 | 其他格式 |
| --- | --- | --- |
| Windows x64 | [![安装版 EXE](https://img.shields.io/badge/%E5%AE%89%E8%A3%85%E7%89%88%20EXE-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-windows-x64-setup.exe) | [![便携版 ZIP](https://img.shields.io/badge/%E4%BE%BF%E6%90%BA%E7%89%88%20ZIP-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-windows-x64-portable.zip) |
| Windows ARM64 | [![安装版 EXE](https://img.shields.io/badge/%E5%AE%89%E8%A3%85%E7%89%88%20EXE-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-windows-arm64-setup.exe) | [![便携版 ZIP](https://img.shields.io/badge/%E4%BE%BF%E6%90%BA%E7%89%88%20ZIP-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-windows-arm64-portable.zip) |
| macOS 14+ · Apple Silicon | [![DMG](https://img.shields.io/badge/DMG-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-macos-arm64.dmg) | |
| Linux x86_64 | [![AppImage](https://img.shields.io/badge/AppImage-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-linux-x86_64.AppImage) | [![Debian · Ubuntu DEB](https://img.shields.io/badge/Debian%20%C2%B7%20Ubuntu%20DEB-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-linux-amd64.deb) [![tar.gz](https://img.shields.io/badge/tar.gz-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-linux-x86_64.tar.gz) |
| Linux ARM64 | [![AppImage](https://img.shields.io/badge/AppImage-2563EB)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-linux-aarch64.AppImage) | [![Debian · Ubuntu DEB](https://img.shields.io/badge/Debian%20%C2%B7%20Ubuntu%20DEB-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-linux-arm64.deb) [![tar.gz](https://img.shields.io/badge/tar.gz-475569)](https://github.com/H-Major/Curio/releases/download/v0.5.15/Curio-0.5.15-linux-arm64.tar.gz) |

macOS 安装包仅支持 Apple 芯片，Intel Mac 暂不支持。

**Linux 和 macOS 一行安装**　首次安装时，以普通用户在终端执行以下命令。

```bash
curl -fsSL https://link.curio.net.cn/install.sh | bash
```

[安装脚本](scripts/install.sh)自动选择官网当前正式版。Linux 从应用菜单打开 Curio，或运行 `~/.local/bin/curio`。macOS 14+（Apple 芯片）从「应用程序」打开 Curio。已安装的用户请在 Curio 设置中检查更新。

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

点击左上角的电脑图标，选「添加连接」进入「设置 → 远程连接」。默认使用 `https://link.curio.net.cn`，可直接登录或注册。展开「服务器选项」可改用可信的[自建站点](app/remote/deploy/README.md)。默认凭邀请码注册，站点免码开放时可选填，填码后使用对应套餐，之后各端用同一中转用户名和密码登录。电脑登录后默认允许同一账号的设备连入，可从电脑列表或站点网页选机。只想连接其他电脑时，关闭「允许其他设备连接本机」。中转站能读取转发内容。暂停保留登录，退出则清除。源码运行时先按[构建说明](app/remote/README.md)准备匹配的代理和站点版本。

### 选择 HTTP 或 HTTPS

所有平台、生产与开发模式都读取同一个启动变量 `CURIO_HTTPS`。浏览器与桌面窗口沿用服务协议，登录、问答和文件操作共用同一实例。切换前先停服，保留原 `CURIO_DATA`，重新启动后可能需要登录。

| 启动设置 | 本机 | 旧单机入口 |
| --- | --- | --- |
| 不设置或 `off` | HTTP 与 WS，跳过证书管理 | 禁用局域网和公网入口，忽略隧道端口 |
| `on` | HTTPS 与 WSS，自动管理本机证书，也可[手动配置](app/backend/README.md#手动提供本机证书) | 默认仍关闭，需另行配置专用入口、域名和访问开关 |

在启动命令前，Windows PowerShell 使用 `$env:CURIO_HTTPS = "on"`，Linux、WSL2 和 macOS 使用 `export CURIO_HTTPS=on`。改回 `off` 可关闭旧域名入口。此设置不影响独立启用的远程连接，也不改变模型服务的连接协议。

### 2. 进入工作台

默认 HTTP 仅本机使用。首次打开时，Curio 自动检测已有工具和连接。若没有可选模型，在欢迎页点「使用 API Key」，选择供应商，填写或复用密钥，按需安装一款兼容工具。点「配置并继续」，选好模型和思考强度。如果已安装的 Harness 有可导入的目录，点「导入项目」，勾选后导入或选「不导入」。其他情况点「开始聊天」。可在「设置 → 本地访问密码」提前设密。

在「导入项目」页，点目录右侧的「导入会话」，预览并勾选历史问答。点「确定」后，按钮显示已选数量。提交项目时一起导入，原记录保持不变。项目已绑定目录时，也可右键点击项目，选择「导入会话」。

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

在「设置 → API Key 管理」查看已识别的本机 Key 和 Curio 已保存的 Key。选「修改应用范围」，勾选其他 Harness 后保存。新增时选择供应商、填入 Key 并点「配置」。自定义服务和本机导入在下方「连接详情与自定义服务」中按 Harness 管理。[配置说明](docs/产品设计/APIKey管理PRD.md) · [供应商和聚合平台接入清单](docs/技术验证/介绍页供应商与模型图标核对.md)

「Harness 设置」管理程序安装与更新、账号登录、免密服务和模型选择。停用本机来源只影响 Curio，原软件的设置保持不变。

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

Windows x64 各版本使用[同一套验收](docs/技术验证/Windows无WSL验收交接.md)，不区分 Windows 10、11、家庭版或专业版。Windows x64 和 macOS ARM64 上的 Codex、OpenCode、Antigravity 和 DeepSeek Harness 均已开放原生问答和本地开发项目。macOS 14 及以上的 Apple Silicon 设备可使用 DMG 安装，签名与公证状态见各版本发布说明。仅需体验界面，可在 `app/frontend` 下运行 `pnpm dev` 使用[内置模拟数据](app/frontend/README.md#快速启动)。三套脚本均提供 `setup-cn` 大陆镜像版本。

**[桌面窗口](app/desktop/README.md)**　Windows x64 默认打开 WebView2 窗口，启动失败自动打开浏览器。Apple Silicon 上的 macOS 14 及以上双击安装版打开 WKWebView 窗口。macOS 源码版可用 `./scripts/macos/dev.sh --open desktop` 显式开窗。关闭窗口不停止后台服务。Windows 安装版新装后默认随当前用户登录静默启动，可在托盘右键菜单取消「开机自启动」。点 × 隐藏到托盘，单击托盘图标恢复原窗口，右键菜单可退出 Curio。

## 近期更新

| 版本 | 日期 | 主要变化 |
| --- | --- | --- |
| **v0.5.15** | 2027-01-02 | Windows 更新优先使用系统手动代理，失败后自动直连续传。更新官网首次使用演示与下载说明。 |
| **v0.5.14** | 2027-01-02 | 支持手机扫码连接、Windows 和 Linux ARM64 安装包，以及 Linux 和 macOS 一行安装。 |
| **v0.5.13** | 2027-01-02 | 电脑间支持公网直连和中转热切换。中转站新增日月配额和自定义邀请码，站点与电脑端需同步升级。 |
| **v0.5.12** | 2027-01-02 | 已配置的 API Key 分三列显示供应商、密钥掩码和已启用的 Harness。补全供应商图标，点击桌面侧栏的 Curio 字标即可切换电脑。 |
| **v0.5.11** | 2027-01-02 | 自定义 API 服务可自动读取模型。远程重连后自动补齐回答，侧聊跟随主聊字号，GIF 预览支持更长动图。 |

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
