# Windows 无 WSL 验收交接

AC-47 · 交给在另一台 Windows 电脑上执行验收的 Coding Agent。按 [WIN-01～20](Windows原生适配验证方案.md#场景与断言)逐项交回结果。已有 [Windows 11 家庭版原生 x64 记录](Windows家庭版验收/Windows原生适配验收报告.md)。接续前核对[网页交付与待办](Windows家庭版验收/四款真实账号网页验收.md)、[v0.3.14 修复结果](Windows家庭版验收/v0.3.14修复复验.md)、[真实账号的网络条件](Windows家庭版验收/真实账号补验.md#代理与失败定位)、设备、提交和[逐项结果](Windows家庭版验收/用例台账.csv)，条件未变时只补缺项及相关修复。新设备仍需单独说明首次配置和 WSL 状态。

## 先明确验收范围

- 以含[本次更新](../docs-for-agents/开发日志/2026-12-27-20-Windows统一架构与验收.md)的 v0.4.0 提交为基线，记录实际 SHA。核对 [AC-50](个人AI工作台验证方案.md#验收矩阵)。Windows 10、11、家庭版、专业版等共用同一清单，按问题记录复现环境。不要沿用旧版普通账号注册或 AppContainer 验收条件。旧实例升级会清理普通账号和受管资料，先验证备份，所有破坏性演练只用临时库。
- 上一台是 Windows 11 专业版 x64，原生进程由 WSL2 调度。已验[四款真实短答、恢复与开发项目分项](Windows原生适配验证方案.md#专业版合并后验收)以及 [Codex、Google 订阅](Windows原生适配验证方案.md#专业版订阅复验)。浏览器问答和逐款工具交付使用模拟上游。临时账号、授权、二进制样本和真实问答用的临时脚本均未随仓库分发。
- [原生问答](../../app/backend/src/isolation/platforms/__init__.py)和[开发项目](../../app/backend/src/development/host.py)各有一处 `WINDOWS_RELEASED = False`。正式界面无法启动这两类原生任务符合当前设计。保持开关和签发状态不变，用专项验证实现。不得改成宿主直跑、安装 WSL、提权或关闭防护来取得通过结果。
- 先测原提交。纯验收在独立克隆中运行，报告留在仓库外。需要修代码时先保存原始失败，按本次用户授权和仓库工作树规则另行处理。区分原提交与修复后的结果。未经要求不推送、不发布。

## 第一步　确认主机并首次配置

使用普通用户原生 64 位 PowerShell 和 Git for Windows。已有独立克隆可直接进入仓库根目录。尚未克隆时，在本地磁盘的短路径下运行以下命令。避开网络映射盘、目录联接、同步目录和已有工作区。

```powershell
git clone --branch dev-v0.4.0-personal-ai-workbench https://github.com/H-Major/Curio.git 'Curio 验收'
if ($LASTEXITCODE -ne 0) { throw 'Clone failed' }
Set-Location -LiteralPath '.\Curio 验收'
```

以下命令从仓库根分段执行。记录耗时、退出结果和首次失败环节。原始输出仅供本机排查。Windows PowerShell 5.1 读取中文文档时可用 `Get-Content -Raw -Encoding UTF8`。

```powershell
git status --short --branch
git worktree list
git rev-parse HEAD
git --version
$PSVersionTable.PSVersion
Get-CimInstance Win32_OperatingSystem | Select-Object OSArchitecture
[Environment]::Is64BitOperatingSystem
$env:PROCESSOR_ARCHITECTURE
[Environment]::Is64BitProcess
Get-ExecutionPolicy -List
```

记录实际 WSL 状态。仅发现 `wsl.exe`、没有发行版或本次没用 WSL 都不足以断定未安装。无法确认时写「未知」。核对[主机与进程架构](../../app/backend/src/isolation/platforms/windows/host.py)，需要 Windows 原生 x64。ARM64、32 位和模拟执行不计入原生 x64 证据。没有版本或版本类型门槛。

**WIN-01**　先在干净克隆选一条。大陆网络优先镜像。保留初次下载和回退记录，不要先手工补全依赖。脚本执行被策略拦截时保留错误和策略范围，遵循设备管理要求。

```powershell
.\scripts\windows\setup-cn.ps1
# 标准源用 .\scripts\windows\setup.ps1
```

核对项目内工具和实际位数，记录有无复用 uv、Python、npm 或 pnpm 缓存。确认打开新终端后原有 CLI、登录与全局配置未变。清单过期、缺包、未取得执行资格分开报告。

```powershell
& .\.local\windows\uv\uv.exe --version
& .\.local\windows\node\node.exe -p "process.version + ' ' + process.platform + ' ' + process.arch"
& .\.local\windows\pnpm\node_modules\.bin\pnpm.cmd --version
& .\app\backend\.venv\Scripts\python.exe -c "import sys,platform,sqlite3; print(sys.version.split()[0],sys.platform,platform.machine(),sqlite3.sqlite_version)"
```

条件允许时用独立目录交叉验证 PowerShell 5.1 和 7、两种源、中文空格路径、中断重跑与损坏依赖恢复。仅在可丢弃的副本中构造故障。缓存命中不能记作冷安装，某一组受阻时先完成其他组。

## 第二步　运行原生专项

后端 pytest 夹具会隔离启动终端的 `CURIO_PORT`，真实监听用例自行设置端口。仓库外独立脚本仍需自行区分真实站点端口与 ASGI 测试客户端的默认站点。若通过 `PYTEST_ADDOPTS` 指定外部临时根，请用正斜杠和本次新建的专用子目录，避免反斜杠被解析为转义。[实测记录](../docs-for-agents/开发日志/2026-12-27-21-Windows原生工作台验收.md)另列普通权限下的文件符号链接和目录联接结果。

从仓库根目录运行。将 pytest 的临时目录置于仓库外，避免与真实密钥、实例或工作区交叉。若目标提交早于本次更新，`-IncludeSite` 所引用的普通账号旧用例可能已经不存在，请先核对脚本和实际提交。

无需登录、模型额度、证书信任或公网入口。使用 [check-native.ps1](../../scripts/windows/check-native.ps1)，**按已有条件选一条**。完整命令包含基础项。缺少样本时先跑站点组，不必等全部工具安装。

```powershell
.\scripts\windows\check-native.ps1 -IncludeSite
# 备齐固定样本后可改选下一行
# .\scripts\windows\check-native.ps1 -IncludeSite -Samples '..\AC47-samples'
# 本机另有 Codex、OpenCode、DeepSeek 三款桌面程序时可改选下一行
# .\scripts\windows\check-native.ps1 -IncludeSite -Samples '..\AC47-samples' -Desktop
```

| 覆盖 | 应核对的证据 |
| --- | --- |
| 默认[原生专项](../../app/backend/tests/test_isolation_windows.py) | 文件 ACL、路径、凭据、TLS、并发、进程回收、工作流、中文命令、文档读取和签发进程。无需四款真实程序或模型账号 |
| `-IncludeSite` 需要 Git for Windows | [个人工作台迁移](../../app/backend/tests/test_personal_upgrade.py)、[可信体验](../../app/backend/tests/test_demo.py)、[个人问答](../../app/backend/tests/test_personal_chat.py)、回答文件与分叉、[整机恢复](../../app/backend/tests/test_site_recovery.py)、[Git 与终端](../../app/backend/tests/test_development_windows.py)。文件符号链接缺权限须如实记录，不提权或关闭防护 |
| `-Samples` 及可选 `-Desktop` | WIN-09～18 分项。[真实程序](../../app/backend/tests/check_windows_native.py)和[桌面程序副本](../../app/backend/tests/check_windows_desktop.py)连接受控模拟上游。按程序、来源、授权类型分别记握手、建会、读搜、工具、取消和交付 |

**准备样本。** `..\AC47-samples` 是仓库外的示例目录，配置脚本不会生成。按[样本表](Windows原生适配验证方案.md#检查入口)和当前测试夹具准备普通文件。优先复用能核验的本机副本。需要下载时走对应官方来源，按[归档校验](../../app/backend/src/harness_versions/files.py)和[解包校验](../../app/backend/src/harness_versions/staging.py)核对大小、摘要及入口。不要复制用户配置或把二进制加入 Git。

- `codex.exe`、`codex-acp.mjs`、`opencode.exe` 按[有效清单](../../app/backend/src/prepare_harnesses.py)的 `windows-x64` 推荐组合准备。ACP 文件取匹配包内的 `dist/index.js`。不要用同名包装器、系统 Node 或最新版代替。
- `agy.exe` 和 `deepseek_harness_runtime_bin-0.3.0rc2-py3-none-win_amd64.whl` 按夹具的 `AGY`、`DSH` 固定值核对。保留整个 wheel。桌面 Antigravity 不能替代独立 agy。
- 如果只有部分样本，在独立终端用下例单跑已有的 agy 组。其他程序换成 `codex`、`opencode` 或 `dsh`。已通过的基础组无需重复。记录缺失或摘要不符的文件类别，不放宽签名或摘要检查。

```powershell
$env:CURIO_WINDOWS_SAMPLES = (Resolve-Path -LiteralPath '..\AC47-samples').Path
& .\.local\windows\uv\uv.exe run --offline --no-sync --project app/backend python -m pytest -q -rs --tb=short --show-capture=no app/backend/tests/check_windows_native.py -k agy
```

逐次记下收集、通过、失败、跳过和未选中的用例数。排查失败时用 `文件路径::用例名` 复验，保留第一次错误。上次用例数不可作为固定门槛。

## 第三步　验证站点和浏览器

**WIN-02～03、11**　先读[启动与证书说明](../../app/backend/README.md#自动管理本机证书)。默认本机 HTTP/WS 不需要证书。先在不设置 `CURIO_HTTPS` 时验证启动、认领、登录与 WS，确保没有专用入口。停服后复用同一实例切换协议，核对原账号、文件和对话。即使指定 `fake`，账号和业务数据也会落盘。启用自动 HTTPS 时会写入当前用户的 `CurrentUser\Root`。若本机尚未获得许可，先确认能否临时信任并在结束后移除本次新增证书。也可以使用用户已为本次测试备好的[手动证书](../../app/backend/README.md#手动提供本机证书)。没有条件时保留缺口，继续其余专项。

用新 PowerShell 会话。先确认无旧实例、密钥、TLS 或代理配置误指日常环境，不打印变量值。下面使用自动证书，启动前在本机记录已有证书指纹。实例路径由启动器创建。端口被占用时选择其他空闲端口，不停止已有服务。

```powershell
$before = @(Get-ChildItem Cert:\CurrentUser\Root | Select-Object -ExpandProperty Thumbprint)
$env:CURIO_DATA = Join-Path $env:LOCALAPPDATA ('Curio-AC47-' + [guid]::NewGuid().ToString('N'))
$env:CURIO_HTTPS = 'on'
$env:CURIO_TUNNEL_PORT = 'off'
$env:CURIO_PORT = '17447'
$env:CURIO_DEV_PORT = '17448'
$env:CURIO_STRICT_PORT = '1'
$env:CURIO_NO_OPEN = '1'
.\scripts\windows\dev.ps1 -Provider fake
```

1. 前台启动后用干净浏览器配置打开 `https://localhost:17447/`，核对证书和 `/api/v1/health/ready` 返回 204。按本机终端提示认领临时 Curio 管理员。不要将初始化码、密码或认证页面截图发回聊天。
2. 在独立浏览器配置中验证管理员第二台设备。核对登录、WSS、模拟首问、刷新续读、单设备退出和撤权。核对已移除的普通账号及沙箱入口。体验链接需在符合要求的授权站点另验。记录重复启动能否复用原实例，端口冲突能否安全失败。
3. 前台用 Ctrl+C 停止。保留同一 `CURIO_DATA`，用 `.\scripts\windows\dev.ps1 -Provider fake -Mode development` 切换到 `https://curio-dev.localhost:17448/`，复核重新登录、旧数据、热重载和停止。开发模式与开发项目是两个不同的检查项。
4. 认领后可在同一终端加 `-Silent` 验证后台启动。用 `.\scripts\windows\stop.ps1` 或 `.\scripts\windows\stop.ps1 -Mode development` 停止对应实例。第二个终端须显式继承本轮实例路径和端口，不能再次生成随机路径。双击入口仅在确保继承本轮环境及 `CURIO_PROVIDER=fake` 时验证。
5. 真实公网需有获准的独立域名和受保护隧道，按 [WIN-03](Windows原生适配验证方案.md#p0-环境与工作区)另验。回环、窄屏、实体手机与实际公网分别记录。不能公开映射本机管理端口。

## 第四步　补齐真实场景和剩余缺口

**WIN-09～18**　真实登录和计费只在本次设备、账号和预算的授权范围内执行。先证明四款程序与模拟上游的结果，核对发布开关、程序资格、身份与工具范围。验收数据使用合成资料，报告不含任何登录材料或原文。

验收脚本只验证临时测试环境与受控上游。正式开关关闭时，正常网页不能直接发起原生问答。真实问答需在独立的获准验收进程内按[原生夹具](../../app/backend/tests/check_windows_native.py)选择平台，保留程序、账号、连接、网络和文件检查。真实网页操作、直接 CLI 和 API 诊断分开记录，不把临时选择写回正式代码。

| 程序 | 本机需要单独核对 |
| --- | --- |
| Codex | 独立 CLI、ACP 与 Node 配对，桌面来源另记。用 `test_codex_independent_rotation_and_restart` 验合成设备授权、续签入库、新进程核对及重启首问。本机 ChatGPT 订阅、真实独立登录和 API Key 分列。不得放宽本机登录文件 ACL |
| OpenCode | 独立与桌面程序分开。记录提供商、模型、读搜、工具交付及分叉后目录隔离 |
| Antigravity | 从 Windows 本地目录核对独立 agy。已登录时用[本机原生复用](Antigravity接入验证.md#windows-独立-cli)，分别记录系统订阅、文件授权和 Gemini Key。系统订阅验收无需退出或再次登录。核对程序、身份复检、模型目录、实际推理数与受管工具范围 |
| DeepSeek Harness | wheel、npm 与桌面 Electron 分开。检查建会、工具执行、长路径、取消与收尾，不能只验握手 |

在预算允许时，每款至少验证一组真实账号的模型目录、普通流式问答、授权附件和回答文件。准备两份含不同随机标记的合成资料，只授权其中一份。要求根据获准资料生成中文名表格和图片。下载后核对内容、归属和标记，确认另一份资料未被读取。再验重启后读取、旧回答分叉和取消时无半成品。记录实际推理、辅助调用和重试次数。工具多轮可能产生多次推理，次数或费用无法控制时先停该项。回执不明先核实，禁止盲目重发。

其他高优先级缺口包括 WIN-04 的同机升级、回退与异机恢复，WIN-05～11 的第二个 Windows 账号、签发中断、撤权和程序回退，WIN-19～20 的委托账号、本机 Git 工作树和终端跨设备续读。按[场景与断言](Windows原生适配验证方案.md#场景与断言)补测。故障和恢复演练只用可丢弃数据。涉及新增系统账号、实际资源耗尽、重启或外部服务时需有对应的测试环境和许可。

## 清理与交回结果

1. 停止本轮实例、任务和临时授权页。核对监听端口、子进程、文件锁和后台任务已释放。不得按进程名批量终止。
2. 自动证书按[实例及站点](../../app/backend/src/local_https.py)分别存放在用户目录的 `.curio-local/https` 下。以本轮 `issuer.pem` 和启动前指纹清单 `$before` 双重核对，只移除本次新加的信任并复查。无法确定归属时保留并报告。不要清空证书库、整个共享目录或原有 CLI 授权。
3. 清理本轮临时数据、私钥、授权材料与浏览器配置，核对 `git status --short --branch` 和 `git worktree list`。只交回脱敏摘要。隐藏用户路径、邮箱、令牌、Cookie、原始问答和私有文件内容。

**撤销超时**　先等原进程退出。Windows 或 WSL 的启动器只读复查原始证书，不会自动替用户确认系统提示。若需人工核对，使用当前用户信任库与本轮保留的公开 `issuer.pem`，核对完整证书内容、站点及启动前清单。只处理已经停止且确认归属于此次临时实例的条目。结果不明时保留公开证据，不重复撤销。见[本机 HTTPS 处理](../../app/backend/README.md#续签与清理失败)与[专项记录](../docs-for-agents/开发日志/2026-12-27-28-本机HTTPS清理与测试端口.md)。

**报告模板**　先给用户一句结论，说明这台机器补齐了什么、还缺什么。按 WIN-01～20 各给一行，混合结果拆成子项。四款程序按来源与登录方式分行。判定仅用「通过、失败、未执行、不适用」。未执行与不适用均需原因，未收集和跳过不能计入通过。

```text
日期 / 实测提交 / 初始与最终工作区状态
Windows 原生主机与进程架构 / 普通系统账号 / WSL 状态和依据 / 问题复现所需的系统信息
PowerShell、Git、项目工具版本 / 配置源、缓存与耗时
命令和退出结果 / 收集、通过、失败、跳过和未选中数
WIN 编号及场景 | 程序、版本与来源 | 账号类型、上游、浏览器及网络 | 预期与实际 | 判定及证据
真实调用次数与费用核对情况 / 数据、证书、端口、进程清理
首次失败与最小复现 / 修复或绕行后结果 / 下一步和需要用户配合的事项
```

最终按[放行条件](Windows原生适配验证方案.md#放行条件)列出缺口。Windows x64 共用一套结果，至少一台无 WSL，四款联合满足 WIN-01～18。开发项目另验 WIN-19～20。桌面窗口另按 [AC-49](PyWebView桌面客户端验证方案.md)评估，不用 `-Desktop` 的结果代替。验收报告不授予生产资格。
