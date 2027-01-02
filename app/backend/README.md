# Curio 后端

> [个人工作台](../../docs/系统设计/专题设计/个人AI工作台.md)在可信电脑上通过 HTTP 直接使用。启用 HTTPS 后用[本地访问密码](#认领与会话)登录，无需邮箱。保留原有外部认证。

## 一键配置环境

部署目标为 Linux / WSL2 x86_64、Windows 原生 x64、macOS ARM64。Windows 各系统版本共用同一套安装、诊断和[原生验收](../../docs/技术验证/Windows无WSL验收交接.md)。Windows x64 和 macOS ARM64 已启用原生问答、本地开发项目和安装版默认桌面窗口，程序资格仍须逐项核对。

在仓库根目录执行，按操作系统分别位于 `scripts/linux/`、`scripts/macos/`、`scripts/windows/`，中国大陆网络可使用对应 `-cn` 镜像加速脚本（如 `./scripts/linux/setup-cn.sh`）。以 Linux / WSL2 为例，需 Bash 4.3+、curl、tar、gzip、sha256sum、setsid 及联网下载权限：

```bash
./scripts/linux/setup.sh
```

三端脚本通过 uv 运行[公共 Node 准备程序](src/node_runtime.py)，校验归档与入口，按需修复项目工具目录。启动器在首次构建或启动开发服务前复核。安装依赖与锁文件策略不变。

普通及 `-cn` 配置脚本都运行 [prepare_harnesses.py](src/prepare_harnesses.py)，按注册目录逐个离线检查内置签名、有效期、应用兼容范围、撤销记录和组合资格。无已签清单时单独报告。此步不访问实例、不探测本机程序、不自动安装。校验失败仍可启动，请先核对时钟和安装来源。复查可在后端目录执行 `uv run --frozen python src/prepare_harnesses.py`。此结果不能证明本机已具备运行条件。

Linux 和 WSL2 x86_64 的[验收与签发](../../scripts/harness/验收服务.md#首次部署)复用当前后端环境。新实例首次启动时初始化系统库。旧实例须停服保全整机副本再迁移至 s0008。

[AC-46 自动接入](../../docs/系统设计/专题设计/Harness自动接入与依赖托管.md)在正式服务账号就绪后后台运行。Linux 与 WSL2 x86_64 的 Codex 和 npm 版 DeepSeek Harness 共用经复核的 Node 22.22.2。按需下载已审核的 codex-acp，未验证组合在本机验收。管理员自动复用有效来源，含可能明文传输密钥的 HTTP 服务。测试提供者不扫描主机。

### 安装包后端入口

[三端打包 M1](../../docs/系统设计/专题设计/三端打包发布方案.md#3-m1-后端与桌面去仓库化改造详细规格) 使用只读安装目录的 `curio-package.json`、预构建前端与两套数据库迁移。安装包以生产模式运行。可通过 `--data` 或 `CURIO_DATA` 指定实例，默认使用平台应用数据目录。[实例内的可选 launch.env](../../docs/系统设计/专题设计/三端打包发布方案.md#24-curio_datalaunchenv-配置契约d7) 支持端口、HTTPS 和出站代理等白名单配置。进程环境优先。在本机「设置 → 本地访问密码」可停止服务。

[M2 启动壳](../../packaging/launcher/) 以前台子进程托管 `src/main.py`，使用单独的启动壳锁，并复用 Python 服务锁及 `runtime.json` / `stop.json`。壳内停服、`Curio --stop` 和设置页停服使用同一代次协议。`--managed-generation` 与 `--attach-generation` 只供安装包内部调用；后者只打开指定代次的既有服务。源码脚本仍按原来的方式启动和停服。

[M3 统一组包](../../packaging/README.md) 从 `uv.lock` 按哈希安装生产依赖，使用 [frontend_build.py](src/frontend_build.py) 共享生产前端校验，并在仓库外验证真实启动、前端交付、单实例及停服。

### 维护终端准备

启动脚本只在运行期间设置工具路径。手动执行下文的 `uv`、`pnpm` 命令前，先在已完成配置的仓库根目录打开终端。若使用仓库内的工具，在当前终端执行对应命令，再进入所需子目录。

Linux、WSL2 或 macOS 使用 Bash。

```bash
tools="$PWD/.local"
if [[ "$(uname -s)" == Darwin ]]; then tools="$tools/macos"; fi
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH"
uv --version
```

Windows 使用 PowerShell。

```powershell
$tools = Join-Path (Get-Location) '.local\windows'
$env:Path = "$tools\node;$tools\uv;$tools\pnpm\node_modules\.bin;$env:Path"
uv --version
```

## 一行命令启动前后端

Windows 和 macOS 的配置脚本另行准备[可选桌面环境与用户入口](../desktop/README.md)。生产、开发和复用服务均接受 `-Open`（PowerShell）或 `--open`。可选 `auto`（按验收结果）、`desktop`（显式开窗）、`browser`（浏览器）和 `none`（只运行服务）。后台参数独立生效，`CURIO_NO_OPEN=1` 优先。停服命令不接受打开参数。Linux、WSL2 保持原有自动打开行为。

Linux / WSL2 源码版运行 setup 后可用 `curio` 在浏览器直接进入工作区（`/app`）。已有实例时沿用其模式、端口和协议，未运行时后台启动生产模式。安装脚本不会覆盖已有命令。若 `~/.local/bin` 未加入 PATH，可直接运行 `./scripts/linux/open-curio.sh`。

在服务电脑运行仓库根目录的 `./scripts/linux/dev.sh`、`./scripts/macos/dev.sh` 或 `.\scripts\windows\dev.ps1`，默认在本机免登录进入工作台。只在隔离环境验证本开发版，保留原站点外层认证。脚本默认使用 `registered`，旧参数 `codex` 仍解析为同一注册目录。离线联调可传 `--provider fake`，PowerShell 用 `-Provider fake`。

**默认本机启动无需设置环境变量。** 当前用户的 `~/.curio-local/instance` 是新的独立账号实例，Windows 的 `~` 指当前用户目录。不会查找或迁移旧库。指定其他实例时，从同一终端导出绝对路径 `CURIO_DATA`，启动和停止保持一致。在 HTTPS 模式配置隧道端口时必须显式指定，离线维护也须写明实例。POSIX 数据根归服务账号所有且权限为 0700。旧副本权限异常时先离线核实，勿改动生产目录。

### Harness 自动验收开关

所有平台共用 `CURIO_REQUIRE_HARNESS_ACCEPTANCE`，默认 `off`。发现可用的 Codex、OpenCode、Antigravity 或 DeepSeek 后直接允许启用，缺少验收记录或历史验收失败均不阻止接入。设为 `on` 并重启可恢复原验收流程。 例如在 PowerShell 中设置 `$env:CURIO_REQUIRE_HARNESS_ACCEPTANCE = "on"`。只影响程序接入，不改变单个连接授权、文件校验和原生平台开放范围。

### 选择站点协议

生产和开发均从启动进程读取 [CURIO_HTTPS](.env.example)。未设置或 `off` 只启动回环 HTTP/WS，不读取本机 TLS 配置或信任库，不签发和续签证书，也不启用隧道。改为 `on` 后使用 HTTPS/WSS。无效值拒绝启动，HTTPS 配置失败不会降级。两种协议都支持本机浏览器、可选桌面、登录、会话保持、问答和文件。协议不改变 Harness 的出站校验或运行资格。

切换时先停止服务，保持原实例目录和密钥设置。启动记录保存实际协议，旧记录按 HTTPS 处理。账号、对话、附件和设置保留。HTTP 和 HTTPS 使用不同的 Cookie 名称，登录态绑定精确来源，换协议可能需要重新登录。关闭 HTTPS 不删除既有证书、远程设置或域名。

### 自动管理本机证书

仅在 `CURIO_HTTPS=on` 且对应站点三个 TLS 变量均未设置时，启动器按[本机 HTTPS 生命周期](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md#本机-https-生命周期)自动签发、安装当前用户信任和续签，无需安装 mkcert 或在应用中确认。系统自身的安全提示仍可能出现。生产证书仅用于 localhost，开发站单独签发 curio-dev.localhost 证书，自动续签不处理公网域名、NATAPP 或 Cloudflare 的证书。

| 环境 | 信任位置及依赖 |
| --- | --- |
| WSL2 | 包括缺少 WSL 环境变量但已注册 WSLInterop 的 systemd 服务。通过 Windows PowerShell 将公开签发证书写入 Windows 当前用户的受信任根证书颁发机构。仅传公开证书，私钥保留在 WSL。需启用 Windows 互操作，使用 Windows 浏览器 |
| Windows | 当前用户的 `CurrentUser\Root`，使用系统 Windows PowerShell。参见 [Chromium 的 Windows 信任库](https://chromium.googlesource.com/chromium/src/+/main/net/cert/internal/trust_store_win.cc) |
| macOS | 使用 [Apple security 工具](https://github.com/apple-oss-distributions/Security/blob/main/SecurityTool/macOS/security.c)及当前用户登录钥匙串，按各自的本机站点名授权 SSL 策略 |
| 原生 Linux | 使用 [Chromium 的用户 NSS 证书库](https://chromium.googlesource.com/chromium/src/+/main/docs/linux/cert_management.md)。缺少 `certutil` 时，Debian/Ubuntu 的配置和启动脚本尝试使用已配置的系统软件源、索引摘要及 `dpkg-deb` 单独取出工具到仓库忽略的 `.local/nss`，不使用 sudo。离线、包不可用时请准备 `libnss3-tools` 或 `nss-tools` |

自动证书和服务私钥按实例保存在 `~/.curio-local/https/`，独立于数据根、账号密钥和备份。不要复制私钥或将其提交到仓库。重启时复用有效证书。运行中每小时检查，剩余 30 天内自动更换。续签失败时查看终端，修复用户证书库权限后可重启重试。浏览器若仍提示不受信，请先重启浏览器，确认使用相同系统用户及对应信任库。使用独立证书库的浏览器或受组织策略限制的设备可改用手动配置，切勿跳过警告。

### 续签与清理失败

看到“未能确认旧证书已清理”时，先看哪个站点仍在使用。生产站点为 `localhost`，开发站点为 `curio-dev.localhost`。两个站点有各自的 `active.json`，其中 `slot` 冒号前的目录仍在使用。不要删除这个目录或撤销对应的信任。

Windows 撤销旧信任超时后，启动器只读复查一次。若仍存在或读不到，保留公开的 `issuer.pem` 供核对。已退役或发布失败的证书会单独清理服务私钥。若文件被占用，先关闭占用者并重新核对。不要根据名称前缀或目录时间批量删除证书。临时验收还须对照[启动前的信任清单](../../docs/技术验证/Windows无WSL验收交接.md#清理与交回结果)。

### 手动提供本机证书

在启动终端导出[环境变量](.env.example)。开启 HTTPS 后，任一 TLS 变量存在（含空字符串）即选择手动模式。证书和私钥须成对提供。证书的 SAN 只能包含 `DNS:localhost`，私钥不能有链接或共享权限。若 Python 默认信任库已包含颁发者，可省略 CA。浏览器也要信任该颁发者。启动器严格校验，不会为手动证书写入信任库、改写文件或续签。

```bash
export CURIO_HTTPS=on
export CURIO_TLS_CERT=/absolute/path/to/localhost.pem
export CURIO_TLS_KEY=/absolute/path/to/localhost-key.pem
export CURIO_TLS_CA=/absolute/path/to/issuer.pem
./scripts/linux/dev.sh
```

手动路径均须为绝对路径，证书和私钥放在仓库和数据根外。POSIX 私钥权限用 0600，Windows 使用受限 ACL。切换模式或更换手动证书时先停止服务。恢复自动管理时执行 `unset CURIO_TLS_CERT CURIO_TLS_KEY CURIO_TLS_CA`，PowerShell 可执行 `Remove-Item Env:CURIO_TLS_CERT,Env:CURIO_TLS_KEY,Env:CURIO_TLS_CA -ErrorAction SilentlyContinue`。

### 启动、停止及入口

- 默认生产模式由[启动器](src/main.py)通过 `VITE_USE_MOCK=false pnpm build` 构建到专用临时目录，校验版本和构建完整性，启用 HTTPS 时另行校验证书。缺失或不匹配时终止。生产同源提供页面、API 和实时连接，无 Vite 代理、热重载或更新 SSE。启动后按所选协议匿名请求 `GET /api/v1/health/ready`，仅本机 204 空响应代表探活通过。
- [页面与资源](src/frontend.py)使用已校验的内存快照。探活通过后、报告就绪前仅回收本次创建的临时构建目录，遇占用时保留到退出再尝试。直接加载的持久 `dist` 不参与回收。
- 就绪后按[打开方式](../desktop/README.md)分派客户端。浏览器默认入口为 `http://localhost:8000/`，开启 HTTPS 后为 `https://localhost:8000/`，桌面窗口打开同站 `/app`。窗口启动失败时回退浏览器，服务继续运行。用 `CURIO_NO_OPEN=1` 关闭自动打开。指定 `CURIO_PORT` 可换起始端口，冲突时本机端口最多顺延 99 次，`CURIO_STRICT_PORT=1` 禁止顺延。建议保持固定端口，换站点需要重新登录。实际端口保存在实例的 `.launcher/runtime.json`。重复启动只打开已就绪的同一实例。
- 前台 Ctrl+C 正常关闭两个入口。后台传 `--silent`、`CURIO_SILENT=1` 或 Windows `-Silent`，停止用同一数据目录下的 `./scripts/linux/stop.sh`、`./scripts/macos/stop.sh` 或 `.\scripts\windows\stop.ps1`。双击入口 `open-curio.sh`、`open-curio.command`、`open-curio.vbs` 需能继承上述变量。后台不打印秘密，出错时切回前台排查。
- [本机和专用入口](src/listeners.py)均只绑定 IPv4 回环。无论协议如何，都不要直接对外映射本机端口。两种运行模式默认关闭专用入口。在 `CURIO_HTTPS=on` 时，可通过「设置 → 公网访问」保存本机 `tunnel-port.json`（默认建议 8001，保存后重启生效），或同时显式设置 `CURIO_DATA` 和有效 `CURIO_TUNNEL_PORT`（环境变量优先，设为 `off` 可覆盖关闭）。端口冲突即停。远程访问还需登记精确域名并开启公网访问。

### 开发联调

在仓库根目录运行 `./scripts/linux/dev.sh --mode development`，停止用 `./scripts/linux/stop.sh --mode development`。macOS 用 `scripts/macos` 下的同名脚本，Windows 用 `dev.ps1 -Mode development` 和 `stop.ps1 -Mode development`。不带模式的命令和双击入口均为生产。后台开关同上。参见[三端命令](../../README.md#开发联调与演示)。

按[三种运行模式设计](../../docs/系统设计/专题设计/三种运行模式.md#切换模式)，开发联调与生产运行共用 `CURIO_DATA`、同一套系统库和个人工作区、程序及凭据主密钥。一个实例只允许一个后端持库，切换时先停后启。HTTPS 开发站沿用原本地访问密码。开发期间可选用下方的专用隧道。FastAPI 只将前端资源与热更新转给 Vite。验收见 [RM-01～12](../../docs/技术验证/运行模式验证方案.md)。

- 本机浏览器默认打开 `http://curio-dev.localhost:8100/`，开启 HTTPS 时打开 `https://curio-dev.localhost:8100/`，开发窗口打开同站 `/app`。可调整 `CURIO_DEV_PORT`，端口被占用时提示换端口。手动证书变量为 `CURIO_DEV_TLS_CERT`、`CURIO_DEV_TLS_KEY` 和可选的 `CURIO_DEV_TLS_CA`，SAN 仅含开发主机名。需要自动管理时，请取消设置这三个变量。探针可用 `uv run --frozen python src/smoke.py --mode development`。
- [开发监护](src/development_supervisor.py)通过私有管道启动内部 Vite 和单个[后端进程](src/development_worker.py)。后端自动重载监视 `src/**/*.py` 和 [curio-link 构建输入](../remote/README.md#本地构建)。重载前校验远程接口清单，按需编译代理。语法、清单校验或编译失败时旧服务继续运行，修正并保存后重试。后端导入失败后也可保存源码重试。修改迁移文件时暂停重载，按升级流程停服核对。修改配置、Python 或前端依赖、证书或启动脚本后需完整重启。
- Windows 开发模式重载时复用原监听端口。旧服务空闲后，新进程先加载模块，期间旧服务仍能响应。预加载失败会提示并保留旧服务，修正并再次保存后重试。只有旧服务退出后，新进程才接管监听和实例。详见[进程管理](../../docs/系统设计/专题设计/三种运行模式.md#进程管理)。
- [资源提供器](src/frontend.py)在本机开发入口转发应用源码中的 JPEG 和 Vue 外部 CSS 模块，且不接收账号材料。Vite 退出时撤销资源通道，等待在途操作完成后停服。请重新运行开发启动命令。业务登录和 WS 仍由后端验证。`--provider fake` 仅模拟模型，所有业务写入仍然持久化。

#### 开发模式公网联调

1. 保留原实例的 `CURIO_DATA` 绝对路径和主密钥设置。先停当前服务。两种模式都要显式启用 HTTPS 和专用端口。首次配置可在 Linux / WSL2 的同一终端执行下方示例。使用自定义实例时将第一行换成实际路径。
2. 受保护的同机隧道或局域网 HTTPS 反向代理指向 `http://127.0.0.1:8001`。浏览器侧域名提供 HTTPS 和 WSS，保留原始 Host、Origin、Cookie 和 WebSocket 子协议。业务 `/api/v1/ws` 与构建通知 `/__dev/hmr` 都需要升级。保留服务端缓存头与 ETag，不要强制缓存 API 或 HTML。继续使用外部认证。不要映射 8000、8100、5173 或内部 Vite 端口。
   - 仅局域网使用时，在内网 DNS 将独立域名指向代理的局域网地址。代理仅在局域网接口接收 HTTPS，使用客户端信任的域名证书并限制来源网段。将原始 Host 和 Origin 保留到专用回环上游。该入口按远程权限处理，仍需下一步的域名登记和开关。本机自动证书不覆盖该域名。
3. 在本机开发站进入「设置 → 公网访问」，核对精确域名并开启公网访问。手机打开原 HTTPS 域名。登录后直接进入工作区并接收构建通知，仍无本机管理权限。同域已有会话会重新校验。
4. 开发与生产切换时刷新旧标签页。要恢复仅本机联调，可在「设置 → 公网访问」点击「关闭隧道」或停止开发服务、取消导出 `CURIO_TUNNEL_PORT` 再启动。若需立即撤销所有公网会话，在本机关闭公网开关或关闭隧道。环境变量 `CURIO_TUNNEL_PORT` 优先于设置页保存的 `tunnel-port.json`；设置页保存后须重启服务生效。

```bash
export CURIO_DATA="$HOME/.curio-local/instance"
export CURIO_HTTPS=on
export CURIO_TUNNEL_PORT=8001
./scripts/linux/dev.sh --mode development
```

macOS 改用 `./scripts/macos/dev.sh --mode development`。Windows PowerShell 执行 `.\scripts\windows\dev.ps1 -Mode development`。实际隧道端口以启动器输出为准，修改启动参数或环境后需完整重启。

开发公网入口使用与生产相同的分块与缓存策略。前端改动会自动打包，成功后在空闲时刷新。失败期间继续提供上一版。本机 Vite 热更新不受影响。修改启动器、构建配置或依赖后需完整重启。

## 语音输入

[AC-43](../../docs/产品设计/语音输入PRD.md) 使用 uv 锁定的 CPU 运行库，启动无需下载模型。管理员在本机「设置 → 输入与语音」下载共享模型。模型管理与识别仅开放本机入口，控制其他电脑时音频留在操作端。默认存储在 `~/.curio-local/instance/speech-models/`，指定实例时使用 `CURIO_DATA/speech-models/`。按[固定清单](src/speech/models.py)核对文件，取消保留断点，删除会影响所有账号。模型损坏时可从设置重新下载。运行时不调用第三方识别服务。识别进程空闲约两分钟后退出。调试请勿记录音频或转写内容。

## 单独启动后端

以下命令在 `app/backend/` 执行，与三端脚本共用上述数据目录和协议规则。默认使用 `registered`，可传 `--provider fake`。生产模式不加 `--build` 需要已有的同版构建。直接运行 `uv run --frozen python src/main.py --mode development` 则需 Node 和已安装的前端依赖，无需 dist。SQLite 需为 3.51.3 以上或已验证的 3.44.6、3.50.7。

```bash
uv sync --frozen --python 3.12
(cd ../frontend && VITE_USE_MOCK=false pnpm build)
uv run --frozen python src/main.py
uv run --frozen pytest -q tests/test_listeners.py tests/test_local_https.py
uv run --frozen pytest -q tests/launcher_smoke.py
```

## 认领与会话

默认 HTTP 仅适用于可信的个人电脑。能访问回环端口的本机用户和程序均可直接使用工作区，即使已设置密码也是如此。共享电脑应启用 HTTPS。禁止转发本机入口。

本机 HTTP 通过 `POST /auth/local` 自动建立工作区和会话。可在「设置 → 本地访问密码」提前设密。启用 HTTPS 后，未设密时先在本机设置，公网入口禁止初始化。登录只提交密码与记住登录的选择。升级到 [s0008](system_migrations/versions/local_password.py) 时清空原所有者的邮箱与匹配键，保留密码哈希、身份 ID、工作区及现有会话。未设密码的实例仍保持未设。认领后禁止删除 `.identity.lock`、`.identity.secret` 或 `system.sqlite3` 重置实例。身份文件不一致时停服恢复成套副本。

[登录与设备](../../docs/系统设计/接口设计.md#91-登录与设备)使用站点绑定的 HttpOnly Cookie。本地访问密码只用于此实例的 HTTPS 登录，独立于中转站账号。公网入口默认关闭，在本机核对域名与专用入口后单独开启。改密提交两次新密码，HTTP 还需当前密码，成功后撤销所有者的全部设备会话。无法登录时由本机所有者离线恢复。

[体验模式](../../docs/系统设计/专题设计/个人AI工作台.md#体验用户的权限)默认关闭，仅面向完全可信的熟人。管理员先选定可用的 Harness 和模型，开启后在有效公网域名下复制链接。访客经原有外层认证和同源准备、点击兑换后，共用一个体验工作区。链接和准备凭证须保密。关闭或轮换立即撤销体验会话与任务。体验使用本机程序，系统提示词不能强制限制其系统权限。回归见 [test_demo.py](tests/test_demo.py)。

HTTPS 首次设置本地访问密码通常返回 201，工作区尚在准备或遇到可接续故障返回 202，等待原任务继续。用 `uv run --frozen pytest -q tests/test_identity_api.py tests/test_identity_races.py tests/test_entry.py tests/test_listeners.py` 回归入口及认证链路。

## 每人工作区与实时授权

[系统入口](src/api.py)与[工作区](src/workspace.py)各自直接注册路由，避免 FastAPI 在启动枚举时重复构建校验器。系统和个人路由启动时均须与[权限表](src/route_access.py)精确相符，每个工作区装配时再次核对。各方法的错误响应在[接口契约](src/contracts.py)中共同引用一个错误模型，[边界](src/entry.py)实际返回错误前仍按这个模型验证。新路由同时跑 `tests/test_entry.py`、`tests/test_listeners.py` 和下面的回归，检查实际 TLS/WS、启动拒绝及离线 Schema。

[工作区网关](src/workspaces/gateway.py)以认证主体选择独立工作区。业务请求带会话 ID，写请求另带同源 Origin 和 CSRF。先读项目列表取得本人的库标识。工作区写入、分支同步和 WS 首帧均核对库标识，任何操作都不能通过指定用户或库选择另一人的工作区。详见[完整契约](../../docs/系统设计/接口设计.md#93-现有路由收口)。恢复只冻结本人工作区，要求没有在途任务、上传、登录或连接检查。备份和恢复仅管理员可用。被动额度采样由服务排空，结束后按当前代次重启。换库后丢弃原页面快照，重新获取项目目录。

在独立实例以 `CURIO_PROVIDER=fake` 联调[账号页面](../frontend/README.md#登录设置和跨页恢复)和受控问答。真实调用按[原生执行与联调](src/isolation/README.md)核对平台资格、程序、[主密钥](src/personal_credentials/README.md)及个人连接。容量参数参见[初始容量与超限](../../docs/系统设计/后端架构设计.md#83-初始容量与超限)。回归命令如下。

```bash
uv run --frozen pytest -q tests/test_workspace_gateway.py tests/test_workspace_transfers.py tests/test_workspace_capacity.py tests/test_task_authority.py tests/test_realtime.py tests/test_realtime_entry.py
uv run --frozen python src/schema.py
```

<a id="离线重置唯一管理员密码"></a>

## 离线重置本地访问密码

保留外部认证，正常停止服务。在服务电脑交互终端使用实例文件所有者账号，确认 `CURIO_DATA` 指向目标实例且已有完整系统库、身份秘密及认领记录。在 `app/backend/` 运行以下命令。

```bash
uv run --frozen python src/manage_identity.py reset-admin
```

[维护命令](src/manage_identity.py)取得与服务相同的排他锁，仅允许重置已设置的本地访问密码。核对实例后输入 `RESET`，再按提示输入两次新密码。不要通过命令行参数、环境变量、重定向或管道传密码。服务占用、目标异常、身份文件不全或终端无法隐藏输入时拒绝操作。本地访问密码、授权代次、会话撤销和成功审计同事务提交。重新启动后验证旧设备失效、新密码可登录，核对 `admin.offline_reset` 审计。

新密码和重复密码均按 NFC 规范化，保留空格，长度为 8～128 个 Unicode 码点。[校验组件](src/identity/security.py)内置常见弱口令检查，支持由运维额外提供本机已泄露密码清单。将 `CURIO_PASSWORD_BLOCKLIST` 指向仓库外受控只读文件，每行一个 NFC 后 UTF-8 的 SHA-256 十六进制摘要，文件至多 16 MiB。在线服务和离线维护使用同一配置，文件异常时拒绝设置新密码。不得将清单、真实密码或运行数据写入仓库。账号实际保存独立随机盐的 Argon2id 哈希。运行 `uv run --frozen pytest -q tests/test_identity_security.py` 复测。

## Harness 出站代理

服务进程自动读取启动终端导出的 HTTP 或 HTTPS 代理和 `NO_PROXY`。未指定代理变量时，Windows 使用当前用户的手动系统代理，macOS 读取系统网络设置中的安全网页代理（HTTPS）与域名排除项。无需为每个账号或程序重复填写。前台和后台启动相同。已有实例会沿用启动时的环境，修改变量后请先正常停止该实例，再从目标终端启动。代理只影响[受控出站](src/isolation/README.md#继承主机代理)，程序下载线路和公网入口另行管理。

使用 Fake-IP 时无需切换系统 DNS。Curio 识别常见的 IPv4、IPv6 代理占位地址，通过同一 HTTP(S) 代理解析真实目标。代理需要允许访问加密解析服务并支持 CONNECT。若系统只配置了自动脚本或 SOCKS，请使用可用的 HTTP(S) 代理环境变量。详见[代理的虚拟地址](src/isolation/README.md#代理的虚拟地址)。

Codex 提示无法通过代理连接时，检查后端所在环境能否访问该代理、代理能否为公网 IP 建立 CONNECT 隧道，以及证书是否有效。[本机网页登录](src/isolation/README.md#codex-本机网页登录)使用当前浏览器打开官方页面，浏览器需能直接回到服务电脑的 `127.0.0.1:1455`。请勿把该端口加入公网转发或反向代理。无法回调时取消并[改用设备代码登录](../../README.md#使用-codex)。排查时不要分享代理 URL、授权链接、凭据或设备码。

若浏览器能登录但回到 Curio 后报代理错误，服务电脑的 DNS 可能返回了无法通过证书验证的公网地址。Codex 订阅会在发送业务请求前经同一代理尝试[备用解析](src/isolation/README.md#codex-订阅的备用解析)。若代理限制了 DNS 服务，请检查服务电脑的 DNS 和代理规则，网络恢复后重新检查连接。只有服务商明确要求登录时才重新授权。

若官方页面已经关闭，Curio 仍在核验账号或读取模型，请等待原事务结束。0.2.10 版由宿主 CLI 接收回调并按退出状态报告登录结果。账号版还会在隔离环境核对本人身份和模型目录。为避免首次代理建连超过 CLI 的等待时间，后端会在通知 CLI 完成前先核验账号，详见[本机网页登录](src/isolation/README.md#codex-本机网页登录)。若最后显示「授权未完成」，排查时请注明提示出现在哪一步和大致等待时长。

若回调页显示「授权链接无效」，说明请求已到达监听器，但未通过校验。页面会主动清除查询参数。请关闭此页，在「我的连接」取消未完成的授权，重新发起登录并只使用最新打开的窗口。刷新或复制地址栏里的回调地址无法恢复授权。

## 新增 Harness

1. 参考 [spec.py](src/harness_plugins/opencode/spec.py) 实现受审驱动和模型选择 ID，声明登录、能力、程序及版本来源。只在 [BUILTINS](src/harness_plugins/registry.py) 登记一次。新协议或上游格式需相应适配实现，真实执行另验平台与组合。
2. 在 `app/backend` 运行 `uv run --frozen python ../frontend/generate_harness_index.py` 及 `uv run --frozen python src/schema.py`。核对授权和类型。新版页面带 `X-Harness-Contract: 2`，保存偏好还需 `If-Match`。契约见[接口](../../docs/系统设计/接口设计.md#平级-harness-契约)。
3. 运行[公共契约和前端回归](../../docs/技术验证/Harness插件契约测试方案.md#5-执行入口)，核对[版本任务与审核](../../scripts/harness/README.md)。仅注册不授予执行资格。第五插件的独立进程演练见 [run_directory.py](tests/harness_contract/run_directory.py) 和 [run_maintenance.py](tests/harness_contract/run_maintenance.py)。

## 程序安装与更新

管理员在[程序管理](src/account_programs/README.md)中准备和启用程序。由管理员在「我的连接」完成个人授权。见[使用说明](../../README.md)和[个人凭据](src/personal_credentials/README.md)。

## Harness 原生执行

[原生进程](src/isolation/README.md)以部署系统账号启动。旧的三端沙箱组件、安装、诊断和策略已移除。管理员普通聊天可读取个人配置。体验任务采用独立临时配置、体验系统指令和授权模型。工作目录、提示词和审批均无法缩减系统账号的权限。只向完全可信的熟人分享，避免加载来源不明的文件、扩展和程序。

平台包、程序指纹、代理与连接授权仍分别核对。旧资格不直接授权原生执行。Windows 和 macOS 的正式开关独立于桌面外壳，按[平台证据](../../docs/技术验证/个人AI工作台验证方案.md#平台与遗留问题)决定。

## 远程连接一期

[实施计划](../../docs/docs-for-agents/远程连接一期实施计划.md) · [代理与主机授权](../../docs/系统设计/后端架构设计.md#远程连接与中转服务) · [协议](../../docs/系统设计/接口设计.md#代理私有管道)

- 在本机「远程连接」中确认站点地址，提交注册或登录时自动启用。默认站点用邀请码注册，再用用户名与密码登录。单独开启允许连入后才发布本机。停用保留加密登录并断开连接，退出清除登录。默认关闭时不启动后台代理，测试地址仅运行一个短命进程。旧单机公网域名和转发端口相互独立。
- [代理管理](src/remote/supervisor.py)从源码目录的 `app/remote/bin/curio-link[.exe]` 或安装目录的 `runtime/remote/curio-link[.exe]` 拉起子进程。平台 dev 脚本启动时和开发后端重载前[按需重建本机代理](../remote/README.md)。仅源码模式可用 `CURIO_LINK_PATH` 指定开发二进制绝对路径。凭据只经继承的管道交付。实例 `remote.json` 保存非敏感配置和私密记录引用，密文在平台用户配置目录的 Curio/remote 下。勿将此引用与密钥复制到新实例。
- 二期安装端使用 [Go 代理](../remote/README.md#公网直连)承载 ICE、QUIC 和中转，站点和安装端同步升级。换路由 `ipc.path` 冻结写入、核对原授权、更新流的路径代次并恢复。WS、上传和原业务任务继续使用同一个工作区。仅直连也约束入站、浏览器交接和后台跨机消息。
- [本机入口](src/remote/routes.py)仅对已认证本机管理员开放。入站业务经[私有 ASGI 分派](src/remote/host.py)进入目标工作区。修改 [route_access.py](src/route_access.py) 的远程标注或参数后，按[本地构建](../remote/README.md#本地构建)运行 `sync-projection` 或用 [schema.py](src/schema.py) 在临时目录导出 `projection.json`，复核方法、参数、请求头和能力，更新 [Go 共用清单](../remote/protocol/projection.json)后重新构建代理、站点与兼容包。新增路由默认不开放。
- 在本目录用 `uv run --frozen pytest -q tests/test_remote.py::test_remote_contract` 检查共享样例。联调先构建 Go 程序，设置 `CURIO_TEST_RELAY` 和 `CURIO_LINK_PATH` 为站点与代理的绝对路径，选跑 `test_link` 或 `test_portal`。测试使用临时数据和回环站点。显式设置 `CURIO_TEST_LAN=1` 才运行需要组播的 `test_offline_lan`。显式设置 `CURIO_TEST_LONG_UPLOAD=1` 才运行超过 300 秒的 `test_long_upload`。自动化只验证受控链路，物理网络和平台结果另见[分期验收](../../docs/技术验证/远程连接与中转服务验证方案.md#分期记录)。

## 入口和约定

- `src/api.py` 与 `contracts.py` 定义 REST、WS 和静态资源。API 前缀为 `/api/v1`，按[入口与权限契约](../../docs/系统设计/接口设计.md#9-多用户身份与授权)执行，旧版引导 Cookie 无效。
- `db.py`、`migrations/` 管理 SQLite。个人库由服务端指定所有者后在隔离副本升级，不要直接对实例执行 Alembic。`records.py` 管理树、锚点和版本，`context.py` 负责规范化和输入预算。
- `commands.py` 定义事务，`scheduler.py` 调度准备、生成和推送，`sessions.py` 管理会话与用量。`providers.py` 定义接口和 Fake，`codex.py` 封装 SDK 1.1.0、专用搜索与额度协议。
- `maintenance.py` 管理设置、在线备份和恢复。备份包含私人对话，排除本机程序路径、安装文件及账号复用授权。仅恢复受管备份。恢复前需结束运行和准备中的任务，恢复成功需重新订阅并获取快照。
- 配置项见 `.env.example`，变量需导出到终端。输入预算按 UTF-8 字节保守估算，取配置上限与已知窗口 80% 的较小值。新建子节点时优先带入来源轮及其之前的问答原文，超预算才用分支摘要服务压缩最早的若干轮，完整保留来源轮。会话失效且合法历史超限时由本轮问答模型压缩。两种流程均取消摘要内容比对，保留非空和最终预算检查。每次最多 12 次调用、累计 300 秒。

## 项目与升级

- 从 `GET /api/v1/projects` 获取库身份和目录版本，再用 `GET /api/v1/trees?project_id=…` 列根。工作区写入携带 `X-Library-Id`，目录命令还需幂等键及[对应条件头](../../docs/系统设计/接口设计.md#73-命令)。旧页面需刷新。
- [chat_groups.py](src/chat_groups.py) 在个人库内按需创建独立聊天及归档分组。`GET /api/v1/trees?project_id=chats` 单列未发首问 `chat_draft`，首问受理后才进入 `trees`。归档、恢复和移入项目沿用整树移动命令。分组随个人库备份恢复，不出现在项目列表和导出中。见[独立聊天接口](../../docs/系统设计/接口设计.md#独立聊天)。
- [records.py](src/records.py) 在有效写入事务内分别置顶项目与树。沿用已有位置与目录事件。根列表用 [drafts.py](src/drafts.py) 批量查询根下子草稿提示，不返回草稿正文。旧版手动排序仅支持[历史成功回执重放](../../docs/系统设计/接口设计.md#手动排序兼容)。
- [catalog.py](src/catalog.py) 处理归属、排序和移动。[lifecycle.py](src/lifecycle.py) 管理范围确认、归档、5 秒撤销和到期清理。待删内容清完或撤销前暂缓整库备份与恢复。[project_export.py](src/project_export.py) 从一致快照生成项目 JSON v4，替代单树导出。恢复使用整库备份。
- 个人工作台使用[系统库 s0008](system_migrations/versions/local_password.py) 和 [个人库 0026](migrations/versions/path_spans.py)。管理员和体验工作区分别保存库代次、附件及缓存，体验仅能使用已授权的模型。项目导出仍为 JSON v4。带归属的个人备份沿用 bundle_v2，写 0026，读 0013～0026。拒绝单用户库和无归属附件包，不支持放入用户目录认领。
- 使用临时目录运行 [test_catalog.py](tests/test_catalog.py) 与 [test_backup_v2.py](tests/test_backup_v2.py)。已有库不要直接降级或用作测试夹具。

[切换 Harness 自动分支](../../docs/系统设计/专题设计/切换Harness自动分支.md)在 0015 标记自动派生的回答锚点，已有手动分支保持原展示。[会话未读游标](../../docs/系统设计/数据库设计.md#会话未读游标)在 0016 记录各分支终态未读与已读序号，旧库迁移默认已读。[提问排队与引导](../../docs/系统设计/专题设计/提问排队与引导.md)在 0017 保存队列、操作回执及按回答归属的补充，在 0018 补充记录引导接收时的回答正文偏移 `answer_offset`。重启或恢复后保留待发内容并暂停，已知失败可重试，送达未知的条目不得重新外发。0019 允许回答篇幅为 `default`，发送时省略篇幅指令。保留已保存的偏好和历史任务值。0020 为真实项目一次性分配[图标颜色](../../docs/系统设计/数据库设计.md#项目图标颜色)，只在暂存副本升级。0021 增加[跨会话交流](../../docs/系统设计/专题设计/跨会话交流.md)的引用、消息和去重记录。

### 账号版 Harness 偏好升级

1. 停服并核对[整机备份](#账号版整机恢复)，保留旧程序及匹配的离线副本。普通启动会按原标记链升级系统库。首次登记的插件默认关闭，已移除的插件保留程序记录并撤销启用。重新加入后由管理员重新启用。
2. 每个工作区先处理未完成的恢复，再[升级旧库](src/workspaces/upgrade.py)。准备空间按个人库和 WAL 总大小的四倍加主机预留量检查。核对归属、结构、附件、业务内容及[偏好转换](../../docs/系统设计/数据库设计.md#偏好转换与回退)后在原卷切换。就地升级保留库代次与幂等回执，恢复本人备份会换代并清除目录回执。中断可重启接续。若校验失败，保留 `.harness-upgrade/`、原库和所有侧文件，核对停服副本。不要手删标记或用旧程序直开新库。
3. OpenCode 仅按本人停服时已有目录还原旧勾选。缺少目录时，新发现的模型默认展示。查看本人目录 `.harness-upgrade.json` 的 `unresolved_connections`。恢复旧个人备份时，服务日志只提示无法还原的连接数。请在「模型」中核对展示范围。

在临时目录回归两条升级链、待选根和故障恢复，运行 `uv run --frozen pytest -q tests/harness_contract/test_migration.py tests/test_identity_storage.py tests/test_owned_library.py tests/test_owned_backups.py`。

### 初始化账号实例

全新实例在本机初始化个人工作区。已有账号实例请先阅读[升级清理说明](../../docs/系统设计/数据库设计.md#个人工作台迁移)。启动器不接收单用户库，原目录和无归属备份请单独保存，另选空目录初始化。不要把旧库复制到账号目录。个人工作区和体验区初始化共用工作区创建流程。

### 账号版整机恢复

[整机操作手册](src/site_recovery/README.md)适用于已认领的 s0007～s0008 与个人库 0013～0026、s0005～s0006 与个人库 0015～0018、s0003～s0006 与个人库 0014，也兼容原 s0002 与 0013 的完整组合。**升级前保全停服副本。从 s0006 或更早版本升级或恢复时会直接清除普通账号及其受管数据，撤销原体验链接与会话。** 前后端同步更新。首次启动自动迁移，旧程序须配套回退离线副本。分别保管加密归档、解密文件、凭据主密钥和独立登记簿。登记会锁住原实例。先核验，再决定原机复服或新目录恢复。两者互斥，重新运行过的实例须重新停服备份。无最新有效登记不得凭旧副本重新上线。

在 `app/backend` 用临时数据复测。原生终端、真实链路、物理设备及提供方授权仍须按[放行条件](../../docs/技术验证/多用户管理与身份认证系统验证方案.md#取消-basic-auth-前的检查)逐项验证。

```bash
uv run --frozen --group recovery pytest -q tests/test_setup_preflight.py tests/test_offline_drill.py tests/test_personal_upgrade.py tests/test_site_recovery.py
```

## 验证

日常从仓库根目录[按改动选测](../../CONTRIBUTING.md#验证与检查)。例如只调整 Harness 启停时用 `uv run scripts/check.py --group activation`。修改身份、凭据、隔离或恢复逻辑时执行对应专项。以下为后端目录下的完整检查入口。

```bash
uv run ruff check
uv run pyright
uv run pytest
uv run python src/schema.py
```

Schema 脚本在当前目录生成 openapi.json、ws-client.json 和 ws-server.json。默认单测使用临时库和模拟服务。Linux 或 WSL2 可用本机已安装的程序进行[离线流式验证](tests/test_codex_native.py)。将下列两个示例替换为当前系统下可信程序和组件的绝对路径，分别验证 CLI 和桌面端内置程序。测试只连接回环模拟服务，使用临时凭据。同轮用例通过 MCP 读取临时文件，再模拟搜索事件，不接入公网搜索。

```bash
CURIO_TEST_CODEX=/path/to/codex \
CURIO_TEST_CODEX_ACP=/path/to/package/dist/index.js \
uv run --no-sync bwrap --unshare-net --bind / / --dev /dev --proc /proc --die-with-parent \
  -- .venv/bin/python -m pytest -q -rs tests/test_codex_native.py
```

在已启动的隔离实例上执行 `uv run --frozen python src/smoke.py --port 8000`，按相同的 `CURIO_HTTPS` 设置检查本机探针、匿名业务和实时连接拒绝。在已配置问答服务的专用测试实例上可显式加 `--prompt`。HTTP 自动打开工作区，HTTPS 交互输入本地访问密码。确认后会创建真实对话并可能消耗模型额度。

## 流式回答验收

普通提问、重生成和重试收到首个正文分片后即在对应问题下显示，后续分片按序追加，允许前端节流渲染。用多分片回答验证生成中至少两次可见的正文增长，结束后核对完整正文无重复、无缺字。模型尚未返回正文时显示等待提示。

`GET /runs/{id}` 与分支的 `active_run` 使用相同的 UI 关联规则。快照的 `message_id` 对应 `turn.question_message_id`，数据库 `runs.message_id` 仍指向回答消息。生成期间 `turn.active_answer_version_id` 临时指向任务的 `answer_version_id`，重生成成功后才切换持久化路径。断线后先订阅并取快照，只追加更高序号的 `run.delta`。

## 划词与旧数据

右键创建子分支时，草稿和提交均传 `{"kind":"answer","message_version_id":"…"}`，省略全部选区字段。旧划词请求仍可省略 `kind`。参见[接口契约](../../docs/系统设计/接口设计.md#子分支请求示例)和[回归测试](tests/test_answer_anchors.py)。

划词位置以浏览器渲染后的可选文本为准。后端 `src/selectable.py` 对照前端 `markdown.ts` 与 `textModel.ts`，使用 Markdown 解析器处理表格、列表、实体和行内样式，按 Unicode 码点校验左闭右开区间。公式、代码块和 Mermaid 图表支持区内划词，定位文本按[接口约定](../../docs/系统设计/接口设计.md#子分支请求示例)追加各自源码。图片仍不可选，禁止跨区域划词。首次启动自动执行 0006 刷新旧回答定位缓存。

[0007](migrations/versions/harness.py) 将原无归属节点补为 Codex，保存每个节点独立的模型与强度。账号版从[注册目录](src/harness_plugins/registry.py)逐项装配，按节点绑定的 ID 调用，没有已选目标的空白根可编辑草稿。每个执行方默认使用 `CURIO_CONCURRENCY` 个名额。可导出 `CURIO_HARNESS_CONCURRENCY='{"codex":2}'` 单独覆盖。隔离测试见 [test_harness.py](tests/test_harness.py)。

启动时 Alembic 0002 自动备份旧库并重建规范化文本，保留消息原文、版本 ID 和已有锚点。恢复 0001 备份时先升级临时副本，再替换当前库。无需重新生成旧回答。

### 节点标题

在「设置 → 模型与搜索」选择辅助模型和思考强度。新建对话以首问、未命名子分支以选文或首问生成[后备标题](src/commands.py)。统一合并空白后取前 20 个字符，不追加省略号。已配置的标题辅助模型在后台生成标题。手动标题优先，根标题与树名同步。侧栏或全景图中的节点菜单支持改名。
