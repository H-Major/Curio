# CurioTree 后端

> [账号版设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md)已接入。启动器已切至双入口，后文有关旧应用的连接及权限说明不构成账号版授权。保持外部认证。

## 一键配置环境

在仓库根目录执行，按操作系统分别位于 `scripts/linux/`、`scripts/macos/`、`scripts/windows/`，中国大陆网络可使用对应 `-cn` 镜像加速脚本（如 `./scripts/linux/setup-cn.sh`）。以 Linux / WSL2 为例，需 Bash 4.3+、curl、tar、gzip、sha256sum、setsid 及联网下载权限：

```bash
./scripts/linux/setup.sh
```

Linux 和 macOS 脚本优先使用已有工具，缺少 uv、符合要求的 Node.js 和 npm、或前端指定版本的 pnpm 时，在仓库的 `.local/` 或 `.local/macos/` 目录补齐。Windows 使用 `.local/windows/` 下的工具。下载的 uv 和 Node.js 压缩包会校验 SHA-256。脚本按锁文件准备 Python 3.12 虚拟环境和前端依赖，检查 SQLite。

普通及 `-cn` 配置末步都运行 [prepare_harnesses.py](src/prepare_harnesses.py)，按注册目录逐个离线检查内置签名、有效期、应用兼容范围、撤销记录和组合资格。无已签清单时单独报告。此步不访问实例、不探测本机程序、不自动安装。校验失败仍可启动，请先核对时钟和安装来源。复查可在后端目录执行 `uv run --frozen python src/prepare_harnesses.py`。此结果不能证明本机已具备运行条件。

管理员认领后在「设置 → Harness 设置 → Codex → 全局管理」选择「一键安装」或「使用已有程序」。构建前端可用的 Node 版本范围较宽，真实问答还需满足[一键安装依赖](src/account_programs/README.md#codex-一键安装依赖)与[平台资格](src/account_programs/qualification.py)。当前 Linux x86_64 和 WSL2 的 Codex 组合要求受审 Node 22.22.2。若已安装的其它 Node 使配置脚本跳过下载，先检查启动脚本的工具目录和 PATH，确保服务进程优先找到已审核的版本。重启后由本机管理员确认「检测本机程序」。已选用不合格组合时，移除该组合后重新选用并检查就绪状态。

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

首次在服务电脑的交互终端运行仓库根目录的 `./scripts/linux/dev.sh`、`./scripts/macos/dev.sh` 或 `.\scripts\windows\dev.ps1`，按终端显示的一次性初始化码认领管理员。只在隔离环境验证本开发版，保留原站点外层认证。脚本默认使用 `registered`，旧参数 `codex` 仍解析为同一注册目录。离线联调可传 `--provider fake`，PowerShell 用 `-Provider fake`。

**默认本机启动无需设置环境变量。** 当前用户的 `~/.curiotree-local/instance` 是新的独立账号实例，Windows 的 `~` 指当前用户目录。不会查找或迁移旧库。指定其他实例时，从同一终端导出绝对路径 `CURIOTREE_DATA`，启动和停止保持一致。设置隧道端口或迁移旧版时必须显式指定，离线维护也须写明实例。POSIX 数据根归服务账号所有且权限为 0700。旧副本权限异常时先离线核实，勿改动生产目录。

### 自动管理本机证书

三个 TLS 变量均未设置时，启动器按[本机 HTTPS 生命周期](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md#本机-https-生命周期)自动签发、安装当前用户信任和续签，无需安装 mkcert 或在应用中确认。系统自身的安全提示仍可能出现。生产证书仅用于 localhost，开发站单独签发 curiotree-dev.localhost 证书，自动续签不处理公网域名、NATAPP 或 Cloudflare 的证书。

| 环境 | 信任位置及依赖 |
| --- | --- |
| WSL2 | 通过 Windows PowerShell 将公开签发证书写入 Windows 当前用户的受信任根证书颁发机构。仅传公开证书，私钥保留在 WSL。需启用 Windows 互操作，使用 Windows 浏览器 |
| Windows | 当前用户的 `CurrentUser\Root`，使用系统 Windows PowerShell。参见 [Chromium 的 Windows 信任库](https://chromium.googlesource.com/chromium/src/+/main/net/cert/internal/trust_store_win.cc) |
| macOS | 使用 [Apple security 工具](https://github.com/apple-oss-distributions/Security/blob/main/SecurityTool/macOS/security.c)及当前用户登录钥匙串，按各自的本机站点名授权 SSL 策略 |
| 原生 Linux | 使用 [Chromium 的用户 NSS 证书库](https://chromium.googlesource.com/chromium/src/+/main/docs/linux/cert_management.md)。缺少 `certutil` 时，Debian/Ubuntu 的配置和启动脚本尝试使用已配置的系统软件源、索引摘要及 `dpkg-deb` 单独取出工具到仓库忽略的 `.local/nss`，不使用 sudo。离线、包不可用时请准备 `libnss3-tools` 或 `nss-tools` |

自动证书和服务私钥按实例保存在 `~/.curiotree-local/https/`，独立于数据根、账号密钥和备份。不要复制私钥或将其提交到仓库。重启时复用有效证书。运行中每小时检查，剩余 30 天内自动更换。续签失败时查看终端，修复用户证书库权限后可重启重试。浏览器若仍提示不受信，请先重启浏览器，确认使用相同系统用户及对应信任库。使用独立证书库的浏览器或受组织策略限制的设备可改用手动配置，切勿跳过警告。

### 手动提供本机证书

在启动终端导出[环境变量](.env.example)。任一 TLS 变量存在（含空字符串）即选择手动模式。证书和私钥须成对提供。证书的 SAN 只能包含 `DNS:localhost`，私钥不能有链接或共享权限。若 Python 默认信任库已包含颁发者，可省略 CA。浏览器也要信任该颁发者。启动器严格校验，不会为手动证书写入信任库、改写文件或续签。

```bash
export CURIOTREE_TLS_CERT=/absolute/path/to/localhost.pem
export CURIOTREE_TLS_KEY=/absolute/path/to/localhost-key.pem
export CURIOTREE_TLS_CA=/absolute/path/to/issuer.pem
./scripts/linux/dev.sh
```

手动路径均须为绝对路径，证书和私钥放在仓库和数据根外。POSIX 私钥权限用 0600，Windows 使用受限 ACL。切换模式或更换手动证书时先停止服务。恢复自动管理时执行 `unset CURIOTREE_TLS_CERT CURIOTREE_TLS_KEY CURIOTREE_TLS_CA`，PowerShell 可执行 `Remove-Item Env:CURIOTREE_TLS_CERT,Env:CURIOTREE_TLS_KEY,Env:CURIOTREE_TLS_CA -ErrorAction SilentlyContinue`。

### 启动、停止及入口

- 默认生产模式由[启动器](src/main.py)通过 `VITE_USE_MOCK=false pnpm build` 构建到专用临时目录，校验证书、版本和构建完整性。缺失或不匹配时终止。生产同源提供页面、API 和实时连接，无 Vite 代理、热重载或更新 SSE。启动后用 HTTPS 匿名请求 `GET /api/v1/health/ready`，仅本机 204 空响应代表就绪。
- 就绪后自动打开 `https://localhost:8000/`。用 `CURIOTREE_NO_OPEN=1` 关闭自动打开。指定 `CURIOTREE_PORT` 可换起始端口，冲突时本机端口最多顺延 99 次，`CURIOTREE_STRICT_PORT=1` 禁止顺延。建议保持固定端口，换站点需要重新登录。实际端口保存在实例的 `.launcher/runtime.json`。重复启动只打开已就绪的同一实例。
- 首次请使用交互终端。前台 Ctrl+C 正常关闭两个入口。后台传 `--silent`、`CURIOTREE_SILENT=1` 或 Windows `-Silent`，停止用同一数据目录下的 `./scripts/linux/stop.sh`、`./scripts/macos/stop.sh` 或 `.\scripts\windows\stop.ps1`。双击入口 `open-curiotree.sh`、`open-curiotree.command`、`open-curiotree.vbs` 需能继承上述变量。后台不打印秘密，出错时切回前台排查。
- [双监听](src/listeners.py)都只绑定 IPv4 回环。本机入口强制 HTTPS，禁止对外映射。另行设置 `CURIOTREE_TUNNEL_PORT` 才为同机受控隧道预留固定 HTTP 上游端口，冲突即停。只有同机受限回环段允许明文。端口配置不开放公网权限，必须另行核对精确域名及公网开关。隧道必须全程受保护，对浏览器提供 HTTPS/WSS，保留原始 Host 和 Origin 并清除伪造转发头。禁止转发其他端口或依赖源 IP 放行。

### 开发联调

在仓库根目录运行 `./scripts/linux/dev.sh --mode development`，停止用 `./scripts/linux/stop.sh --mode development`。macOS 用 `scripts/macos` 下的同名脚本，Windows 用 `dev.ps1 -Mode development` 和 `stop.ps1 -Mode development`。不带模式的命令和双击入口均为生产。后台开关同上。参见[三端命令](../../README.md#开发联调与演示)。

按[三种运行模式设计](../../docs/系统设计/专题设计/三种运行模式.md#切换模式)，开发联调与生产运行共用 `CURIOTREE_DATA`、同一套系统库和个人工作区、程序及凭据主密钥。一个实例只允许一个后端持库，切换时先停后启。进入开发站用原账号登录，无需重复认领。开发期间可选用下方的专用隧道。FastAPI 只将前端资源与热更新转给 Vite。验收见 [RM-01～12](../../docs/技术验证/运行模式验证方案.md)。

- 本机浏览器打开 `https://curiotree-dev.localhost:8100/`。可调整 `CURIOTREE_DEV_PORT`，端口被占用时提示换端口。手动证书变量为 `CURIOTREE_DEV_TLS_CERT`、`CURIOTREE_DEV_TLS_KEY` 和可选的 `CURIOTREE_DEV_TLS_CA`，SAN 仅含开发主机名。需要自动管理时，请取消设置这三个变量。探针可用 `uv run --frozen python src/smoke.py --mode development`。
- [开发监护](src/development.py)通过私有管道启动内部 Vite 和单个[后端进程](src/development_worker.py)。后端自动重载只看 `src/**/*.py` 的内容。出现语法错误时旧服务继续运行，导入失败时修复并保存后再试。修改迁移文件时暂停重载，按升级流程停服核对。修改配置、依赖、证书或启动脚本后需完整重启。
- [资源提供器](src/frontend.py)不接收账号材料，Vite 退出时撤销资源通道，等待在途操作完成后停服。请重新运行开发启动命令。业务登录和 WS 仍由后端验证。`--provider fake` 仅模拟模型，所有业务写入仍然持久化。

#### 开发模式公网联调

1. 保留原实例的 `CURIOTREE_DATA` 绝对路径和主密钥设置。先停当前服务。若已配置 `CURIOTREE_TUNNEL_PORT=8001`，直接用上方开发命令启动。首次配置可在 Linux / WSL2 的同一终端执行下方示例。使用自定义实例时将第一行换成实际路径。
2. 受保护的同机隧道指向 `http://127.0.0.1:8001`。公网域名提供 HTTPS 和 WSS，保留原始 Host、Origin、Cookie 和 WebSocket 子协议。业务 `/api/v1/ws` 与构建通知 `/__dev/hmr` 都需要升级。保留服务端缓存头与 ETag，不要强制缓存 API 或 HTML。继续使用外部认证。不要映射 8000、8100、5173 或内部 Vite 端口。
3. 在本机开发站用管理员账号进入「设置 → 公网访问」，核对精确域名并开启公网访问。手机打开原 HTTPS 域名。登录后直接进入工作区并接收构建通知，仍无本机管理权限。同域已有会话会重新校验。
4. 开发与生产切换时刷新旧标签页。要恢复仅本机联调，停止开发服务，取消导出 `CURIOTREE_TUNNEL_PORT` 再启动。若需立即撤销所有公网会话，在本机关闭公网开关。端口配置本身不会改动开关和名单。

```bash
export CURIOTREE_DATA="$HOME/.curiotree-local/instance"
export CURIOTREE_TUNNEL_PORT=8001
./scripts/linux/dev.sh --mode development
```

macOS 改用 `./scripts/macos/dev.sh --mode development`。Windows PowerShell 在已指定 `$env:CURIOTREE_DATA` 的终端执行 `$env:CURIOTREE_TUNNEL_PORT = '8001'`，再执行 `.\scripts\windows\dev.ps1 -Mode development`。实际隧道端口以启动器输出为准，修改启动参数或环境后需完整重启。

开发公网入口使用与生产相同的分块与缓存策略。前端改动会自动打包，成功后在空闲时刷新。失败期间继续提供上一版。本机 Vite 热更新不受影响。修改启动器、构建配置或依赖后需完整重启。

## 单独启动后端

以下命令在 `app/backend/` 执行，与三端脚本共用上述数据目录和 HTTPS 规则。默认使用 `registered`，可传 `--provider fake`。生产模式不加 `--build` 需要已有的同版构建。直接运行 `uv run --frozen python src/main.py --mode development` 则需 Node 和已安装的前端依赖，无需 dist。SQLite 需为 3.51.3 以上或已验证的 3.44.6、3.50.7。

```bash
uv sync --frozen --python 3.12
(cd ../frontend && VITE_USE_MOCK=false pnpm build)
uv run --frozen python src/main.py
uv run --frozen pytest -q tests/test_listeners.py tests/test_local_https.py
uv run --frozen pytest -q tests/launcher_smoke.py
```

## 认领与会话

首个管理员仅在本机入口认领。全新实例的首次前台启动只在服务电脑交互终端显示一次 10 分钟初始化码。不要重定向输出、复制到链接或发往群聊。若过期、丢失或先以后台方式启动，正常停服后在受保护的前台终端重启同一实例，旧码立即失效。认领后禁止删除 `.identity.lock`、`.identity.secret` 或 `system.sqlite3` 重置实例。身份文件不一致时停服恢复成套副本。

[账号版认证协议](../../docs/系统设计/接口设计.md#91-登录与设备)使用站点绑定的 HttpOnly Cookie。普通注册登录和公网入口初始均关闭。先在本机检查域名与专用入口，单独开启公网。设为自动沙箱才允许开放普通用户。关闭普通访问立即撤销普通会话、未用邀请码和恢复码，原用户数据保留。管理员能用自己签发的恢复码重设普通用户密码，须线下确认身份并安全传递。管理员登录后无需再输入站点密码。修改本人密码只提交两次新密码，成功后撤销所有设备会话。无法登录时由本机所有者离线恢复。普通用户仍按[登录与设备](../../docs/系统设计/接口设计.md#91-登录与设备)在敏感操作前复核，改密须提供原密码。

建户通常返回 201，长时间迁入或可接续故障返回 202，勿重新注册。用 `uv run --frozen pytest -q tests/test_identity_api.py tests/test_identity_races.py tests/test_entry.py tests/test_listeners.py` 回归入口及认证链路。

## 每人工作区与实时授权

[系统入口](src/api.py)与[工作区](src/workspace.py)各自直接注册路由，避免 FastAPI 在启动枚举时重复构建校验器。系统和个人路由启动时均须与[权限表](src/route_access.py)精确相符，每个工作区装配时再次核对。各方法的错误响应在[接口契约](src/contracts.py)中共同引用一个错误模型，[边界](src/entry.py)实际返回错误前仍按这个模型验证。新路由同时跑 `tests/test_entry.py`、`tests/test_listeners.py` 和下面的回归，检查实际 TLS/WS、启动拒绝及离线 Schema。

[工作区网关](src/workspaces/gateway.py)以认证主体选择独立工作区。业务请求带会话 ID，写请求另带同源 Origin 和 CSRF。先读项目列表取得本人的库标识。工作区写入、分支同步和 WS 首帧均核对库标识，任何操作都不能通过指定用户或库选择另一人的工作区。详见[完整契约](../../docs/系统设计/接口设计.md#93-现有路由收口)。恢复只冻结本人工作区，要求没有在途任务、上传、登录或连接检查。普通用户还须通过密码复核。被动额度采样由服务排空，结束后按当前代次重启。换库后丢弃原页面快照，重新获取项目目录。

在独立实例以 `CURIOTREE_PROVIDER=fake` 联调[账号页面](../frontend/README.md#登录设置和跨页恢复)和受控问答。真实调用按[程序隔离与联调](src/isolation/README.md)核对平台资格、程序、沙箱、[主密钥](src/personal_credentials/README.md)及个人连接。旧版主机发现与登录仅用于[隔离兼容测试](tests/legacy_service.py)，下文旧 CLI 验证步骤无账号授权效力。账号版不接受旧宿主凭据导入或局域网共享开关。容量参数参见[初始容量与超限](../../docs/系统设计/后端架构设计.md#83-初始容量与超限)。回归命令如下。

```bash
uv run --frozen pytest -q tests/test_workspace_gateway.py tests/test_workspace_transfers.py tests/test_workspace_capacity.py tests/test_task_authority.py tests/test_realtime.py tests/test_realtime_entry.py
uv run --frozen python src/schema.py
```

## 离线重置唯一管理员密码

保留外部认证，正常停止服务。在服务电脑交互终端使用实例文件所有者账号，确认 `CURIOTREE_DATA` 指向目标实例且已有完整系统库、身份秘密及认领记录。在 `app/backend/` 运行以下命令。

```bash
uv run --frozen python src/manage_identity.py reset-admin
```

[维护命令](src/manage_identity.py)取得与服务相同的排他锁，显示脱敏目标。核对后输入 `RESET`，再按提示输入两次新密码。不要通过命令行参数、环境变量、重定向或管道传密码。服务占用、目标异常、身份文件不全或终端无法隐藏输入时拒绝操作。管理员密码、授权代次、会话撤销和成功审计同事务提交。重新启动后验证旧设备失效、新密码可登录，核对 `admin.offline_reset` 审计。普通用户通过管理员签发的一次性恢复码找回。

新密码和重复密码均按 NFC 规范化，保留空格，长度为 15～128 个 Unicode 码点。[校验组件](src/identity/security.py)内置常见弱口令检查，支持由运维额外提供本机已泄露密码清单。将 `CURIOTREE_PASSWORD_BLOCKLIST` 指向仓库外受控只读文件，每行一个 NFC 后 UTF-8 的 SHA-256 十六进制摘要，文件至多 16 MiB。在线服务和离线维护使用同一配置，文件异常时拒绝设置新密码。不得将清单、真实密码或运行数据写入仓库。账号实际保存独立随机盐的 Argon2id 哈希。运行 `uv run --frozen pytest -q tests/test_identity_security.py` 复测。

## Harness 出站代理

服务进程自动读取启动终端导出的 HTTP 或 HTTPS 代理和 `NO_PROXY`。已配置时照常启动，无需为每个账号或程序重复填写。前台和后台启动相同。已有实例会沿用启动时的环境，修改变量后请先正常停止该实例，再从目标终端启动。代理只影响[受控出站](src/isolation/README.md#继承主机代理)，程序下载线路和公网入口另行管理。

Codex 提示无法通过代理连接时，检查后端所在环境能否访问该代理、代理能否为公网 IP 建立 CONNECT 隧道，以及证书是否有效。[本机网页登录](src/isolation/README.md#codex-本机网页登录)使用当前浏览器打开官方页面，浏览器需能直接回到服务电脑的 `127.0.0.1:1455`。请勿把该端口加入公网转发或反向代理。无法回调时取消并[改用设备代码登录](../../README.md#使用-codex)。排查时不要分享代理 URL、授权链接、凭据或设备码。

若浏览器能登录但回到 CurioTree 后报代理错误，服务电脑的 DNS 可能返回了无法通过证书验证的公网地址。Codex 订阅会在发送业务请求前经同一代理尝试[备用解析](src/isolation/README.md#codex-订阅的备用解析)。若代理限制了 DNS 服务，请检查服务电脑的 DNS 和代理规则，修复后从「我的连接」重新授权。

若官方页面已经关闭，CurioTree 仍在核验账号或读取模型，请等待原事务结束。0.2.10 版由宿主 CLI 接收回调并按退出状态报告登录结果。账号版还会在隔离环境核对本人身份和模型目录。为避免首次代理建连超过 CLI 的等待时间，后端会在通知 CLI 完成前先核验账号，详见[本机网页登录](src/isolation/README.md#codex-本机网页登录)。若最后显示「授权未完成」，排查时请注明提示出现在哪一步和大致等待时长。

若回调页显示「授权链接无效」，说明请求已到达监听器，但未通过校验。页面会主动清除查询参数。请关闭此页，在「我的连接」取消未完成的授权，重新发起登录并只使用最新打开的窗口。刷新或复制地址栏里的回调地址无法恢复授权。

## 新增 Harness

1. 参考 [spec.py](src/harness_plugins/opencode/spec.py) 实现受审驱动和模型选择 ID，声明登录、能力、程序及版本来源。只在 [BUILTINS](src/harness_plugins/registry.py) 登记一次。新协议或上游格式需相应适配实现，真实执行另验平台与组合。
2. 在 `app/backend` 运行 `uv run --frozen python ../frontend/generate_harness_index.py` 及 `uv run --frozen python src/schema.py`。核对授权和类型。新版页面带 `X-Harness-Contract: 2`，保存偏好还需 `If-Match`。兼容范围见[接口](../../docs/系统设计/接口设计.md#平级-harness-契约)。
3. 运行[公共契约和前端回归](../../docs/技术验证/Harness插件契约测试方案.md#5-执行入口)，核对[版本任务与审核](../../scripts/harness/README.md)。仅注册不授予执行资格。第五插件的独立进程演练见 [run_directory.py](tests/harness_contract/run_directory.py) 和 [run_maintenance.py](tests/harness_contract/run_maintenance.py)。

## 接入 Codex

> 以下至「入口和约定」之前的单用户接入、桌面复用与直接执行步骤仅供旧版兼容测试。账号版只接入审核过的程序副本、签名安装和本人独立授权。勿将旧设置用于公网部署。

[配置与使用](../../README.md#使用-codex)均在运行服务的电脑上完成。配置及启动不处理 OAuth 端口。仅点击登录时尝试网页授权，回调端口被占用时回退设备码。局域网设备只读取脱敏的能力状态。

- [检测](src/codex_programs/discovery.py)优先使用已确认的手动路径。自动查找顺序为本机 CLI、应用专用 CLI、桌面端内置程序、旧项目副本。WSL 仅接受当前发行版内的 Linux 程序。路径失效后需要确认候选或恢复自动检测。
- 旧 ACP 组件按手动绝对路径、系统 PATH、CurioTree 本地安装（专用目录及旧后端依赖）、`experiments/acp-verify` 验证目录的顺序查找。直接通过 npm 安装适配器会连带下载 CLI。账号版不使用旧配置脚本安装组件。
- 在 `CURIOTREE_DATA/codex-programs/` 下按系统、架构及 WSL 发行版隔离 [偏好](src/codex_programs/manager.py)、缓存和安装文件。按[签名清单](src/harness_versions/catalog.json)选择当前平台的 CLI 与 ACP。校验归档和[实际入口](src/codex_programs/probe.py)，两者通过配对检查后再整组切换。
- 登录、凭据刷新、问答和后台任务共用同一套已验证程序。独立登录目录为 `codex-login/`。仅在主动登录且本机凭据可用时询问是否复用。退出只影响应用。切换程序后旧会话和授权失效，保留历史与节点归属。详见[本机接口](../../docs/系统设计/接口设计.md#codex-程序管理)。

## 程序安装与更新

[版本管理](src/harness_versions/)在 `CURIOTREE_DATA/harness-versions/` 保存签名清单和检查时间。Codex、OpenCode 共用一份清单，Antigravity 单独使用[格式 2 清单](src/harness_versions/antigravity.json)。每份清单各自保留 24 小时自动检查间隔，用户可手动重查。安装、更新和恢复使用后台任务，更新只处理能核实归属的文件。清单不随项目迁移。升级代码时用 `uv sync --frozen` 安装新增的验签依赖。见[维护与签发](../../scripts/harness/README.md)和[平台测试](../../docs/技术验证/Harness版本管理验证.md)。

## 接入 OpenCode

按[快速开始](../../README.md#使用-opencode)从设置页启用。服务端优先使用已有的 OpenCode 2.x CLI。没有可用 CLI 时，本机用户可确认使用[桌面端内置程序](src/opencode/desktop.py)，或按需安装清单内适配当前系统的版本。WSL 只检查当前发行版。桌面端程序通过独立的管理认证和 ACP 握手后才可使用。

[适配器](src/opencode/provider.py)按连接隔离 ACP 会话、目录和额度。单独停用提供商会释放会话，保留凭据、模型勾选和局域网授权。[管理端点](../../docs/系统设计/接口设计.md#opencode-扩展)仅接受本机写操作。程序与连接保存在 `CURIOTREE_DATA` 下的 `opencode-home/`，备份和导出都不含此目录。如需复用个人 OpenCode 账户，请在提供商页选择「从本机导入」。[本机读取](src/opencode/local_providers.py)仅在明确的本机请求下运行，使用服务进程用户的 OpenCode 数据与全局配置，不运行个人 CLI、项目配置或认证命令。请勿把整个 CLI 目录复制进去。

OpenCode 2.5.1 起根据[搜索与附件权限](../../docs/系统设计/专题设计/OpenCode接入与设置.md#44-搜索与附件)按需启动独立的 ACP 进程。四种配置分别为无工具、仅 Exa 搜索、仅读授权附件和两者同时可用。自定义兼容服务需支持 Chat Completions 工具调用，纯文本服务可关闭全局搜索后使用。附件复用 [ReaderBroker](src/reader_broker.py)，依赖可用的 bwrap。图片文字识别需要 Tesseract 和语种包，扫描 PDF 还需要 Poppler。

默认测试不需要安装 OpenCode。下列命令需在 `app/backend` 执行，且 `opencode` 在 PATH 中。测试在临时目录用真实程序和本地模拟供应商验证流式、取消、并发、重启、搜索开关、附件继承、读后搜索和授权隔离。检测到 OCR 依赖时会生成图片和扫描 PDF 样本。外层命名空间阻断外网，只有回环网卡时才执行搜索断网、占位 Key 的供应商目录与档位测试。

```bash
CURIOTREE_TEST_OPENCODE="$(command -v opencode)" uv run --frozen bwrap --unshare-net --bind / / --dev /dev --proc /proc --die-with-parent -- .venv/bin/python -m pytest -q tests/test_opencode_native.py
```

将 `CURIOTREE_TEST_OPENCODE` 设为[桌面端内置程序](../../docs/系统设计/专题设计/OpenCode接入与设置.md#桌面端内置程序)的绝对路径（例如 `/opt/OpenCode/resources/opencode-cli`），还可验证[桌面端选择、模拟问答和重启续问](tests/test_opencode_native.py)。Windows 或 macOS 在当前终端设置同名环境变量后，可从 `app/backend` 单独运行下面的测试。测试用临时库和本地模拟模型，自动排除已有独立 CLI，无需卸载。未设置环境变量时只运行[发现与异常测试](tests/test_opencode_desktop.py)。

```sh
uv run --frozen python -m pytest -q tests/test_opencode_desktop.py tests/test_opencode_native.py::test_native_desktop_choice
```

## 接入 Antigravity

Antigravity 和 DeepSeek Harness 允许所有工作台设备管理连接、程序、版本和模型。接口复用会话及来源校验，写入要求有效 Origin。远端 CLI 调用仍要求系统沙箱。权限详见[接口设计](../../docs/系统设计/接口设计.md#antigravity-与-deepseek-harness-管理权限)，回归运行 `uv run pytest -q tests/test_antigravity.py tests/test_dsh.py tests/test_public_domains.py`。

[后端适配器](src/antigravity_cli/)通过 `agy acp` 启动独立会话。WSL 只使用当前发行版的 Linux CLI。普通启动不会安装程序，选择已有程序或一键安装后再授权。每条连接在本机按身份隔离，程序与账号偏好保存在数据目录的 `antigravity-home/`，禁止将该目录加入导出、备份或 Git。详见[接口](../../docs/系统设计/接口设计.md#antigravity-扩展)。

```bash
uv run --frozen pytest -q tests/test_antigravity.py tests/test_antigravity_versions.py
CURIOTREE_TEST_AGY="$(command -v agy)" uv run --frozen pytest -q tests/test_antigravity_native.py
```

第二行仅在已有可信 CLI 时运行。它使用临时 HOME 和回环模拟服务，不读个人凭据。真实账号的同轮附件与搜索验证需在设置页明确发起，可能消耗额度。详见[验证记录](../../docs/技术验证/Antigravity接入验证.md)。

## Harness 沙箱与安全设置

[策略与状态](src/sandbox/policy.py)按后端所在系统判断。默认自动，关闭或确认无可用组件时仅本机直接运行。配置与程序完整性异常、管理认证失败或启动结果不明会中止操作。首次启动不下载或提权。[本机管理接口](src/sandbox/routes.py)持久化 `CURIOTREE_DATA/sandbox.json`，下载缓存和已安装组件分别放在同级 `sandbox-cache/`、`sandbox-components/`。三者独立于对话库和备份。

- Linux / WSL2 探测 `/usr/bin/bwrap`、`/bin/bwrap`。安装使用系统包管理器及其授权窗口，符合条件的 Debian / Ubuntu 软件源支持国内镜像、断点续传和回退官方源。
- Windows 源码环境使用经过系统签名验证的 PowerShell 和校验过摘要的随库适配代码。C# 改动须同步 [SOURCES](src/sandbox/windows_host.py) 和原生隔离测试。正式组件由 [Windows 构建脚本](../../scripts/windows/build-sandbox.ps1)使用发布证书签名。
- macOS 由 [macOS 构建脚本](../../scripts/macos/build-sandbox.sh)使用 Developer ID 签名。缺少匹配组件时按不兼容处理，不修改用户 CLI。
- 两种签名包都把 `components/<平台>/manifest.json` 和对应程序随应用分发。不要提交证书、构建产物或测试目录。发布前按[验证记录](../../docs/技术验证/Harness沙箱与安全设置验证.md)复核目标平台。日常回归运行 `uv run --frozen pytest -q tests/test_sandbox*.py`，原生命令见上。

## 入口和约定

- `src/api.py` 与 `contracts.py` 定义 REST、WS 和静态资源。API 前缀为 `/api/v1`，按[入口与权限契约](../../docs/系统设计/接口设计.md#9-多用户身份与授权)执行，旧版引导 Cookie 无效。
- `db.py`、`migrations/` 管理 SQLite。个人库由服务端指定所有者后在隔离副本升级，不要直接对实例执行 Alembic。`records.py` 管理树、锚点和版本，`context.py` 负责规范化和输入预算。
- `commands.py` 定义事务，`scheduler.py` 调度准备、生成和推送，`sessions.py` 管理会话与用量。`providers.py` 定义接口和 Fake，`codex.py` 封装 SDK 1.1.0、专用搜索与额度协议。
- `maintenance.py` 管理设置、在线备份和恢复。备份包含私人对话，排除本机程序路径、安装文件及账号复用授权。仅恢复受管备份。恢复前需结束运行和准备中的任务，恢复成功需重新订阅并获取快照。
- 配置项见 `.env.example`，变量需导出到终端。输入预算按 UTF-8 字节保守估算，取配置上限与已知窗口 80% 的较小值。新建子节点时优先带入来源轮及其之前的问答原文，超预算才用分支摘要服务压缩最早的若干轮，完整保留来源轮。会话失效且合法历史超限时由本轮问答模型压缩。两种流程均取消摘要内容比对，保留非空和最终预算检查。每次最多 12 次调用、累计 300 秒。

## 项目与升级

- 从 `GET /api/v1/projects` 获取库身份和目录版本，再用 `GET /api/v1/trees?project_id=…` 列根。工作区写入携带 `X-Library-Id`，目录命令还需幂等键及[对应条件头](../../docs/系统设计/接口设计.md#73-命令)。旧页面需刷新。
- [catalog.py](src/catalog.py) 处理归属、排序和移动。[lifecycle.py](src/lifecycle.py) 管理范围确认、归档、5 秒撤销和到期清理。待删内容清完或撤销前暂缓整库备份与恢复。[project_export.py](src/project_export.py) 从一致快照生成项目 JSON v4，替代单树导出。恢复使用整库备份。
- 账号版使用[系统库 s0003](system_migrations/versions/harness_plugins.py) 和 [个人库 0014](migrations/versions/harness_preferences.py)。每人独立管理库代次、附件、连接、备份及缓存。项目导出仍为 JSON v4。带归属的个人备份沿用 bundle_v2，写 0014，读 0013 和 0014。旧单库和无归属附件包只在首管升级时校验转换，禁止手工放入用户目录认领。
- 使用临时目录运行 [test_catalog.py](tests/test_catalog.py) 与 [test_backup_v2.py](tests/test_backup_v2.py)。已有库不要直接降级或用作测试夹具。

### 账号版 Harness 偏好升级

1. 停服并核对[整机备份](#账号版整机恢复)，保留旧程序及匹配的离线副本。普通启动会按原标记链升级系统库。首次登记的插件默认关闭，已移除的插件保留程序记录并撤销启用。重新加入后由管理员重新启用。
2. 每个工作区先处理未完成的恢复，再[升级旧库](src/workspaces/upgrade.py)。准备空间按个人库和 WAL 总大小的四倍加主机预留量检查。核对归属、结构、附件、业务内容及[偏好转换](../../docs/系统设计/数据库设计.md#偏好转换与回退)后在原卷切换。就地升级保留库代次与幂等回执，恢复本人备份会换代并清除目录回执。中断可重启接续。若校验失败，保留 `.harness-upgrade/`、原库和所有侧文件，核对停服副本。不要手删标记或用旧程序直开新库。
3. OpenCode 仅按本人停服时已有目录还原旧勾选。缺少目录时，新发现的模型默认展示。查看本人目录 `.harness-upgrade.json` 的 `unresolved_connections`，首管迁入时见 `.provision.json` 的 `database.preferences_conversion`。恢复旧个人备份时，服务日志只提示无法还原的连接数。请在「模型」中核对展示范围。

在临时目录回归两条升级链、待选根和故障恢复，运行 `uv run --frozen pytest -q tests/harness_contract/test_migration.py tests/test_identity_storage.py tests/test_owned_library.py tests/test_owned_backups.py`。

### 从单用户版迁入

1. 保持外部认证。按[冻结与回退](../../docs/系统设计/数据库设计.md#单用户升级校验与回退)停写并离线备份旧版全部数据、附件、配置、原有备份、未完换库日志和应用独立授权。在独立受限的目录里验证恢复，防止其他系统账号访问。演练只使用合成副本。不可将测试命令连接到在用数据。
2. 为迁入准备旧版的一致副本，POSIX 根目录权限为 0700，按[主密钥维护](src/personal_credentials/README.md)准备仓库和数据根之外的专用密钥路径。迁入需要冻结副本、暂存库、待转换备份和主机预留空间。先查看可用容量与所有权。若旧版有未完成恢复，先停服按原路径完成成套核对，禁止手工编辑恢复日志。
3. 在受保护的本机入口首次启动时，仅对待迁入的副本设置 `CURIOTREE_UPGRADE_LEGACY=true`。用首次初始化码认领。工作区在 `.curio-preparation/<账号 ID>` 分阶段核验，完成后安装到 `users/<账号 ID>/`。操作完成即撤掉升级变量，保留锁与身份秘密。默认关闭公网和普通访问。旧宿主机账号仅保留停用引用。程序、端点和跨设备访问分别确认。
4. 页面收到 202 时已受理。服务定时或重启后以同一 ID 继续。异常时先停服，由实例所有者在后端目录运行 `uv run --frozen python src/manage_identity.py status` 查看脱敏阶段和错误。空间不足时扩容，凭据问题按离线维护恢复原密钥，校验不一致时保存现场并核对原副本。不要删任务、释放邀请码、手工改用户状态或移动半套目录。
5. 登录首管复核项目、顺序、正文、锚点、草稿、原件、缺失项、历史备份和连接。初始核验摘要保存在本人目录的 `.provision.json`。迁入保留原来源，须限制访问并在验证后由运维移至受保护的离线位置，特别是旧明文授权。不得直接移除由 CurioTree 管理的同名程序、版本、系统策略、锁或新身份数据。新写入后禁止降级覆盖。
6. 本地回归运行 `uv run --frozen pytest -q tests/test_account_workspaces.py tests/test_owned_library.py tests/test_owned_backups.py tests/test_personal_credentials.py`。覆盖 0001～0012、副本校验、断点接续、密钥轮换与到期清理。真实设备及生产验收另见[验证方案](../../docs/技术验证/多用户管理与身份认证系统验证方案.md)。

迁入或切换程序版本后，如果已有连接但看不到模型，先核对「全局启用」和「为我启用」，再在「我的连接」点击「检查个人连接」取得当前程序的模型目录。旧连接若仅限本机，可在本机检查，或由本人先确认允许远程使用。检查会联系服务商。仅在确需重新授权或重新绑定端点时替换连接，替换后会分配新 ID。例外与限制见[旧连接迁入说明](src/personal_credentials/README.md#给工作区和适配器调用方)。

### 账号版整机恢复

[整机操作手册](src/site_recovery/README.md)适用于已认领的 s0003 与个人库 0014，也兼容原 s0002 与 0013 的完整组合。保全停服副本，分别保管加密归档、解密文件、凭据主密钥和独立登记簿。登记会锁住原实例。先核验，再决定原机复服或新目录恢复。两者互斥，重新运行过的实例须重新停服备份。无最新有效登记不得凭旧副本重新上线。

在 `app/backend` 用临时数据复测。原版 0.2.10 数据库层另按[回退演练](tests/CUTOVER.md)验证。原生终端、真实链路、物理设备及提供方授权仍须按[放行条件](../../docs/技术验证/多用户管理与身份认证系统验证方案.md#取消-basic-auth-前的检查)逐项验证。

```bash
uv run --frozen --group recovery pytest -q tests/test_setup_preflight.py tests/test_cutover_upgrade.py tests/test_offline_drill.py tests/test_site_recovery.py
```

## 验证

日常从仓库根目录[按改动选测](../../CONTRIBUTING.md#验证与检查)。例如只调整全局启用联动时用 `uv run scripts/check.py --group activation`。修改身份、凭据、隔离或恢复逻辑时执行对应专项。以下为后端目录下的完整检查入口。

```bash
uv run ruff check
uv run pyright
uv run pytest
uv run python src/schema.py
```

Schema 脚本在当前目录生成 openapi.json、ws-client.json 和 ws-server.json。默认单测使用临时库和模拟服务。Linux 或 WSL2 可用本机已安装的程序进行[离线流式验证](tests/test_codex_native.py)。将下列两个示例替换为当前系统下可信程序和组件的绝对路径，分别验证 CLI 和桌面端内置程序。测试只连接回环模拟服务，使用临时凭据。同轮用例通过 MCP 读取临时文件，再模拟搜索事件，不接入公网搜索。

```bash
CURIOTREE_TEST_CODEX=/path/to/codex \
CURIOTREE_TEST_CODEX_ACP=/path/to/package/dist/index.js \
uv run --no-sync bwrap --unshare-net --bind / / --dev /dev --proc /proc --die-with-parent \
  -- .venv/bin/python -m pytest -q -rs tests/test_codex_native.py
```

在已启动的隔离实例上执行 `uv run --frozen python src/smoke.py --port 8000`，仅检查本机受信 HTTPS 探针、匿名业务和实时连接拒绝。账号及工作区接通后可显式加 `--prompt`，使用预先配置好问答服务的专用测试账号。确认后会创建真实对话并可能消耗模型额度。

## 流式回答验收

普通提问、重生成和重试收到首个正文分片后即在对应问题下显示，后续分片按序追加，允许前端节流渲染。用多分片回答验证生成中至少两次可见的正文增长，结束后核对完整正文无重复、无缺字。模型尚未返回正文时显示等待提示。

`GET /runs/{id}` 与分支的 `active_run` 使用相同的 UI 关联规则。快照的 `message_id` 对应 `turn.question_message_id`，数据库 `runs.message_id` 仍指向回答消息。生成期间 `turn.active_answer_version_id` 临时指向任务的 `answer_version_id`，重生成成功后才切换持久化路径。断线后先订阅并取快照，只追加更高序号的 `run.delta`。

## 划词与旧数据

右键创建子分支时，草稿和提交均传 `{"kind":"answer","message_version_id":"…"}`，省略全部选区字段。旧划词请求仍可省略 `kind`。参见[接口契约](../../docs/系统设计/接口设计.md#子分支请求示例)和[回归测试](tests/test_answer_anchors.py)。

划词位置以浏览器渲染后的可选文本为准。后端 `src/selectable.py` 对照前端 `markdown.ts` 与 `textModel.ts`，使用 Markdown 解析器处理表格、列表、实体和行内样式，按 Unicode 码点校验左闭右开区间。公式、代码块和 Mermaid 图表支持区内划词，定位文本按[接口约定](../../docs/系统设计/接口设计.md#子分支请求示例)追加各自源码。图片仍不可选，禁止跨区域划词。首次启动自动执行 0006 刷新旧回答定位缓存。

[0007](migrations/versions/harness.py) 将原无归属节点补为 Codex，保存每个节点独立的模型与强度。账号版从[注册目录](src/harness_plugins/registry.py)逐项装配，按节点绑定的 ID 调用，没有已选目标的空白根可编辑草稿。每个执行方默认使用 `CURIOTREE_CONCURRENCY` 个名额。可导出 `CURIOTREE_HARNESS_CONCURRENCY='{"codex":2}'` 单独覆盖。隔离测试见 [test_harness.py](tests/test_harness.py)。

启动时 Alembic 0002 自动备份旧库并重建规范化文本，保留消息原文、版本 ID 和已有锚点。恢复 0001 备份时先升级临时副本，再替换当前库。无需重新生成旧回答。

### 节点标题

在「设置 → 模型与搜索」选择辅助模型和思考强度。「新建会话」首问受理后用首问开头暂命名，已配置的标题辅助模型在后台生成标题并同步树名与根标题。手动命名优先。非根节点首问会在后台生成标题，创建时填写自定义标题可跳过。可通过侧栏或全景图中的节点菜单改名。

账号版请通过节点菜单改名。[旧版批量命名工具](src/backfill_titles.py)仅用于明确授权的 0012 单用户库。必须先停服、备份，再显式设置 `CURIOTREE_DATA` 为该库所在目录的绝对路径。该工具会将首问和选文发往旧版配置的 Codex，消耗额度并覆盖非根节点的手动标题。禁止用于账号实例、保留的迁入来源及个人目录。
