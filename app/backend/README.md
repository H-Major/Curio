# CurioTree 后端

> 这里的启动和权限说明对应现行单用户实现。[账号版设计](../../docs/系统设计/专题设计/多用户管理与身份认证系统.md)尚未实施，开发时按其入口与授权约束替换旧流程。

## 一键配置环境

在仓库根目录执行，按操作系统分别位于 `scripts/linux/`、`scripts/macos/`、`scripts/windows/`，中国大陆网络可使用对应 `-cn` 镜像加速脚本（如 `./scripts/linux/setup-cn.sh`）。以 Linux / WSL2 为例，需 Bash 4.3+、curl、tar、gzip、sha256sum、setsid 及联网下载权限：

```bash
./scripts/linux/setup.sh
```

脚本优先使用已有工具，缺少 uv、符合要求的 Node.js 和 npm、或前端指定版本的 pnpm 时，在仓库的 `.local/` 目录补齐（macOS 位于 `.local/macos/`，Windows 位于 `.local/windows/`）。下载的 uv 和 Node.js 压缩包会校验 SHA-256。脚本按锁文件准备 Python 3.12 虚拟环境和前端依赖，检查 SQLite，最后执行 [prepare_codex.py](src/prepare_codex.py)。仅复用或下载独立 ACP 连接组件，普通及 `-cn` 配置均不安装 Codex CLI 或 OpenCode CLI。连接组件准备失败可先启动，稍后在连接页重试。

## 一行命令启动前后端

在仓库根目录运行，启动器自动使用上述工具（macOS 为 `./scripts/macos/dev.sh`，Windows 为 `.\scripts\windows\dev.ps1`）：

```bash
./scripts/linux/dev.sh
```

支持传入 `--silent`（或 `CURIOTREE_SILENT=1`，Windows 为 `-Silent`）以后台静默模式启动，不占用或弹出终端窗口，并可通过 `./scripts/linux/stop.sh`（macOS 为 `./scripts/macos/stop.sh`，Windows 为 `.\scripts\windows\stop.ps1`）一键停止；另提供双击直达浏览器入口 `scripts/linux/open-curiotree.sh`、`scripts/macos/open-curiotree.command` 与 `scripts/windows/open-curiotree.vbs`。

默认打开 http://127.0.0.1:5173 。若 `8000` 或 `5173` 已被占用，启动器会通过 `app/frontend/dev-server.mjs --pick-ports` 自动顺延至空闲端口并输出实际地址（如需禁止自动顺延可设置 `CURIOTREE_STRICT_PORT=1`）。实际端口和 URL 会写入运行态文件，供重复启动检查、`open-curiotree.*` 与 `stop.*` 复用。启动器先等待 FastAPI 完成迁移与初始化，再启动 Vite，强制关闭前端 Mock，通过 Vite 代理访问后端端口的 HTTP 和 WebSocket。前台模式下按 Ctrl+C 同时停止两个服务；任一服务退出时自动停止另一服务。

一键启动器检测本机非回环 IPv4，将对应的前端端口来源（默认 5173，跟随 `CURIOTREE_FRONTEND_PORT`）加入后端允许列表，并在 Local 下一行打印 Network 地址。局域网设备通过 Vite 同源代理访问，FastAPI 监听 `127.0.0.1:<CURIOTREE_PORT>`。网络地址变化后重新启动以刷新列表。

使用[公网域名](../../docs/系统设计/接口设计.md#公网域名)时，后端在当前数据目录原子保存 `public-domains.json`，只允许本机会话管理。Vite 和 FastAPI 共用这份名单。通过设置修改即可，无需手动改文件、开启 CORS 或暴露后端。应用实时连接按域名撤销，关闭局域网访问仍会停止全部远端 API 和实时同步。运行 `uv run pytest tests/test_public_domains.py` 验证。

端口映射只转发前端端口。FastAPI 可以在返回响应后关闭与 Vite 的连接，浏览器与 Vite 的 HTTP 连接由前端单独管理。无需更改后端监听地址、超时或允许来源。见[前端验证方法](../frontend/README.md#端口映射与连接复用)。

启动脚本默认接入 Codex；仅在需要离线模拟服务时，可传入 `CURIOTREE_PROVIDER=fake ./scripts/linux/dev.sh`（或 `.\scripts\windows\dev.ps1 -Provider fake`）。单独在 `app/backend/` 执行 `python src/main.py` 时默认仍为 Fake，可通过 `CURIOTREE_PROVIDER=codex` 切换。

`scripts/linux/dev.sh`、`scripts/macos/dev.sh` 和 `scripts/windows/dev.ps1` 均启用 Uvicorn 自动重载。修改 `app/backend/src/` 下的 Python 文件后，监控进程替换后端工作进程，Vite 继续运行。同一次启动的本地会话凭据在重载间保持有效，浏览器可重新连接 WebSocket。进行中的任务可能中断。修改依赖或启动参数后需要重新运行脚本。

## 单独启动后端

以下命令在 `app/backend/` 执行。默认主服务为 Fake，模拟回答在本地完成。已启用的 OpenCode 仍可联网。数据保存在 platformdirs 的 CurioTree 用户数据目录，可用 `CURIOTREE_DATA` 指定独立本地目录。切勿让多个进程共享同一个数据目录。

```bash
uv sync --python 3.12
uv run python src/main.py
# 如需自动重载，用下面的命令替代上一行
# uv run python src/main.py --reload
```

单 Worker 监听 `http://127.0.0.1:8000`，启动时自动迁移。SQLite 需为 3.51.3 以上或已验证的 3.44.6、3.50.7。若存在 `../frontend/dist/` 会同源托管。正式构建需用 `VITE_USE_MOCK=false pnpm build`。

## 接入 Codex

[配置与使用](../../README.md#使用-codex)均在运行服务的电脑上完成。配置及启动不处理 OAuth 端口。仅点击登录时尝试网页授权，回调端口被占用时回退设备码。局域网设备只读取脱敏的能力状态。

- [检测](src/codex_programs/discovery.py)优先使用已确认的手动路径。自动查找顺序为本机 CLI、应用专用 CLI、桌面端内置程序、旧项目副本。WSL 仅接受当前发行版内的 Linux 程序。路径失效后需要确认候选或恢复自动检测。
- ACP 组件按手动绝对路径、系统 PATH、CurioTree 本地安装（专用目录及旧后端依赖）、`experiments/acp-verify` 验证目录的顺序查找。连接页的高级设置可以指定路径。独立准备命令为 `uv run --no-sync python src/prepare_codex.py`，需 Node.js 在 PATH 内。直接通过 npm 安装适配器会连带下载 CLI。
- 在 `CURIOTREE_DATA/codex-programs/` 下按系统、架构及 WSL 发行版隔离 [偏好](src/codex_programs/manager.py)、缓存和安装文件。按[签名清单](src/harness_versions/catalog.json)选择当前平台的 CLI 与 ACP。校验归档和[实际入口](src/codex_programs/probe.py)，两者通过配对检查后再整组切换。
- 登录、凭据刷新、问答和后台任务共用同一套已验证程序。独立登录目录为 `codex-login/`。仅在主动登录且本机凭据可用时询问是否复用。退出只影响应用。切换程序后旧会话和授权失效，保留历史与节点归属。详见[本机接口](../../docs/系统设计/接口设计.md#codex-程序管理)。

## 程序安装与更新

[版本管理](src/harness_versions/)在 `CURIOTREE_DATA/harness-versions/` 保存签名清单和检查时间。Codex、OpenCode 共用一份清单，Antigravity 单独使用[格式 2 清单](src/harness_versions/antigravity.json)。每份清单各自保留 24 小时自动检查间隔，用户可手动重查。安装、更新和恢复使用后台任务，更新只处理能核实归属的文件。清单不随项目迁移。升级代码时用 `uv sync --frozen` 安装新增的验签依赖。见[维护与签发](../../scripts/harness/README.md)和[平台测试](../../docs/技术验证/Harness版本管理验证.md)。

## 接入 OpenCode

作为附加 Harness 注册，保持 `CURIOTREE_PROVIDER` 的 `codex` / `fake` 语义。按[快速开始](../../README.md#使用-opencode)从设置页启用。服务端优先使用已有的 OpenCode 2.x CLI。没有可用 CLI 时，本机用户可确认使用[桌面端内置程序](src/opencode/desktop.py)，或按需安装清单内适配当前系统的版本。WSL 只检查当前发行版。桌面端程序通过独立的管理认证和 ACP 握手后才可使用。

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

- `src/api.py` 和 `contracts.py` 定义 REST、WS、本机会话和静态资源。API 前缀为 `/api/v1`。首次 GET 首页、settings、projects、trees 或 capabilities 获取 HttpOnly SameSite=Strict Cookie。写入、详情与 WS 均需同一 Cookie。WS 必须携带本地 Origin。首次发送前通过 PATCH settings 确认模型和强度。
- `db.py`、`migrations/` 管理 SQLite。手动迁移用 `uv run alembic upgrade head`。`records.py` 管理树、锚点和版本，`context.py` 负责规范化和输入预算。
- `commands.py` 定义事务，`scheduler.py` 调度准备、生成和推送，`sessions.py` 管理会话与用量。`providers.py` 定义接口和 Fake，`codex.py` 封装 SDK 1.1.0、专用搜索与额度协议。
- `maintenance.py` 管理设置、在线备份和恢复。备份包含私人对话，排除本机程序路径、安装文件及账号复用授权。仅恢复受管备份。恢复前需结束运行和准备中的任务，恢复成功需重新订阅并获取快照。
- 配置项见 `.env.example`，变量需导出到终端。输入预算按 UTF-8 字节保守估算，取配置上限与已知窗口 80% 的较小值。新建子节点时优先带入来源轮及其之前的问答原文，超预算才用分支摘要服务压缩最早的若干轮，完整保留来源轮。会话失效且合法历史超限时由本轮问答模型压缩。两种流程均取消摘要内容比对，保留非空和最终预算检查。每次最多 12 次调用、累计 300 秒。

## 项目与升级

- 从 `GET /api/v1/projects` 获取库身份和目录版本，再用 `GET /api/v1/trees?project_id=…` 列根。工作区写入携带 `X-Library-Id`，目录命令还需幂等键及[对应条件头](../../docs/系统设计/接口设计.md#73-命令)。旧页面需刷新。
- [catalog.py](src/catalog.py) 处理归属、排序和移动。[lifecycle.py](src/lifecycle.py) 管理范围确认、归档、5 秒撤销和到期清理。待删内容清完或撤销前暂缓整库备份与恢复。[project_export.py](src/project_export.py) 从一致快照生成项目 JSON v4，替代单树导出。恢复使用整库备份。
- 升级前先在旧版备份并停止其他进程。首次启动自动升级到 [0012](migrations/versions/recent_trees.py)，按创建、已受理请求及有效草稿的时间初始化每个项目的会话顺序，此后提问和编辑草稿时置顶。[0011](migrations/versions/branch_history.py) 为新节点记录摘要覆盖轮数，旧节点的原有背景保持不变。沿用 [0010](migrations/versions/answer_anchors.py) 的回答锚点，保留原选区和草稿的关联。请同时更新前端并刷新打开的页面。[0009](migrations/versions/first_question.py)，仅允许空白根节点在首问前切换 Harness。[0008](migrations/versions/projects.py) 负责旧库项目迁移。兼容 0001～0003 单库和 0004～0012 附件包。迁移失败时停止服务，保留数据库、WAL、SHM 与附件目录，按[回退流程](../../docs/系统设计/数据库设计.md#63-升级步骤与回退)核对 `.pre-migration`。它只含升级前数据库，不能单独恢复附件。
- 使用临时目录运行 [test_catalog.py](tests/test_catalog.py) 与 [test_backup_v2.py](tests/test_backup_v2.py)。已有库不要直接降级或用作测试夹具。

## 验证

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

真实问答验收请在隔离的应用数据目录中主动登录并提问，会消耗模型额度。`src/smoke.py` 使用临时库，无法自动继承当前工作台的程序选择和登录授权。

## 流式回答验收

普通提问、重生成和重试收到首个正文分片后即在对应问题下显示，后续分片按序追加，允许前端节流渲染。用多分片回答验证生成中至少两次可见的正文增长，结束后核对完整正文无重复、无缺字。模型尚未返回正文时显示等待提示。

`GET /runs/{id}` 与分支的 `active_run` 使用相同的 UI 关联规则。快照的 `message_id` 对应 `turn.question_message_id`，数据库 `runs.message_id` 仍指向回答消息。生成期间 `turn.active_answer_version_id` 临时指向任务的 `answer_version_id`，重生成成功后才切换持久化路径。断线后先订阅并取快照，只追加更高序号的 `run.delta`。

## 划词与旧数据

右键创建子分支时，草稿和提交均传 `{"kind":"answer","message_version_id":"…"}`，省略全部选区字段。旧划词请求仍可省略 `kind`。参见[接口契约](../../docs/系统设计/接口设计.md#子分支请求示例)和[回归测试](tests/test_answer_anchors.py)。

划词位置以浏览器渲染后的可选文本为准。后端 `src/selectable.py` 对照前端 `markdown.ts` 与 `textModel.ts`，使用 Markdown 解析器处理表格、列表、实体和行内样式，按 Unicode 码点校验左闭右开区间。公式、代码块和 Mermaid 图表支持区内划词，定位文本按[接口约定](../../docs/系统设计/接口设计.md#子分支请求示例)追加各自源码。图片仍不可选，禁止跨区域划词。首次启动自动执行 0006 刷新旧回答定位缓存。

[0007](migrations/versions/harness.py) 将原无归属节点补为 Codex，保存每个节点独立的模型与强度。服务默认加载一个主适配器和可选的 OpenCode，`build(provider=primary, adapters=(other,))` 可注册其他独立适配器。每个执行方默认使用 `CURIOTREE_CONCURRENCY` 个名额。可导出 `CURIOTREE_HARNESS_CONCURRENCY='{"codex":2}'` 单独覆盖。隔离测试见 [test_harness.py](tests/test_harness.py)。

启动时 Alembic 0002 自动备份旧库并重建规范化文本，保留消息原文、版本 ID 和已有锚点。恢复 0001 备份时先升级临时副本，再替换当前库。无需重新生成旧回答。

### 节点标题

在「设置 → 模型与搜索」选择辅助模型和思考强度。「新建会话」首问受理后用首问开头暂命名，已配置的标题辅助模型在后台生成标题并同步树名与根标题。手动命名优先。非根节点首问会在后台生成标题，创建时填写自定义标题可跳过。可通过侧栏或全景图中的节点菜单改名。

如需批量覆盖所有已有首问的非根节点标题（包括手动标题），停止服务，在本目录执行 `uv run python src/backfill_titles.py --replace-all`。该操作会调用真实 Codex 并消耗额度，逐个处理首问和来源选文。全部生成成功后先在线备份，再以单个事务更新。日常启动无需执行。
