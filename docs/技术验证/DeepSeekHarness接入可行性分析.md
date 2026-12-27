# DeepSeek Harness 接入可行性分析

2026-12-18 · Curio v0.2.8 · [产品方案](../产品设计/DeepSeekHarness接入与设置PRD.md) · [验收场景](../产品设计/DeepSeekHarness接入与设置PRD.md#7-验收场景) · [定稿后的实施设计](../系统设计/专题设计/DeepSeekHarness接入与设置.md)

本文保留接入前的调研结论。开发版的实际实现、模拟测试与尚未通过的发布条件见[接入验证](DeepSeekHarness接入验证.md)。

**本机 CLI 和 Windows 桌面端都能复用。** 两者都可以用 `dsh --profile acp` 在后台收发消息。桌面端即使没把命令注册到 PATH，也有可用入口。建议以 ACP 管会话，再用一个随 Curio 提供的小扩展处理实时正文和工具审批。官方另有自带运行时的安装包，适合作为一键下载的首选候选。

当前 [DeepSeek Harness 仍处于开发者预览阶段](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/SAFETY.zh.md)。以下结论按程序来源、版本、操作系统和测试方式区分，版本变化后需要复检。

## 1. 实测范围

| 环境与来源 | 已完成 | 尚未证明 |
| --- | --- | --- |
| WSL2 x64，npm 独立 CLI `0.3.0-rc.3`，Node.js `24.24.0` | Bubblewrap 隔离，独立空目录，只有回环网络。通过 ACP 初始化、创建、改档、关闭和恢复。模拟服务完成首问、续问、实时正文、取消、用量、同轮读搜和拒绝审批 | 真实登录、费用、在线搜索质量、实际项目附件全链路、原生 Linux |
| Windows x64，桌面端 `0.3.0-rc.4` | 原生 Windows 进程，应用签名有效。未找到系统 `dsh` 命令，直接调用内置入口。临时用户目录，子进程 PATH 仅保留系统目录。创建、关闭和恢复成功。回环模拟首问、续问、调档、实时分片、取消后正常退出 | AppContainer、账号复用、同轮工具、桌面端运行中升级及卸载 |
| WSL2 自定义连接 | 官方 Messages 适配器指向模拟服务。另用内置 pi-ai 连接模拟 `/v1/chat/completions`，验证自定义模型、两档思考强度、连续两问和 32,768 的测试窗口 | 真实自部署服务、免密钥服务、各种网关的工具及搜索能力 |
| Linux x64 官方运行包 `0.3.0rc2` | 实际下载整包，核对官方元数据、内容及两个镜像 | 尚未执行归档内的程序，未签发推荐清单。其它平台仅查发行信息 |
| macOS、Linux 桌面端 | 有[官方终端命令说明](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/apps/desktop/README.zh.md#terminal-command) | 未在对应桌面系统上运行，不能承诺直接发现所有安装方式 |

只用临时 `HOME`、`DSH_HOME`、空工作目录和测试凭据，未使用个人登录或真实模型服务。Windows 和 WSL2 分别启动原生程序，未把跨系统调用引入 Curio。下文涉及插件的测试均在临时目录完成，仓库未安装扩展。

## 2. 怎样找到能用的程序

| 来源 | 探测与复用办法 |
| --- | --- |
| 独立 CLI | 先查当前系统 PATH、常见用户安装目录、版本管理器和明确指定的路径。识别 `@deepseek-ai/dsh` 的启动文件及其配套 Node.js，另识别官方独立运行包。排除同名命令，避免只认扩展名或把应用图标当 CLI |
| Windows 桌面端 | 从当前用户或系统已安装应用记录、用户指定目录定位安装根。实测相对入口为 `resources/runtime/cli/bin/dsh.cmd`，会用桌面应用自带的 Electron 运行普通 CLI。核对启动器、签名主体、运行时清单、应用资源及真实入口，限制路径和参数，防止只信任可被替换的脚本 |
| macOS 桌面端 | 查应用包和由「管理 dsh 命令…」创建的 `/usr/local/bin/dsh`，核实实际指向的应用和签名。不要求工作台自行提权或修改系统链接 |
| Linux 桌面端 | 优先识别桌面应用管理的 `~/.local/bin/dsh`。AppImage 入口依赖挂载、启动链接和系统工具。移动后可能需从新位置启动一次桌面应用。只有文件、没有可验证入口时引导注册或安装独立 CLI |
| WSL2 | 只使用当前发行版的 Linux 程序与身份。排除 Windows 路径继承、`.exe`、`.cmd` 及跨系统代理。使用 Windows 的浏览器不改变后端所属系统 |

**本机遇到的坑。** WSL2 的首个 `dsh` 是用户启动脚本，无参数时会打开 Web 服务，通过 `HOME` 定位另一套 Node.js。默认终端是 Node.js 22，实际 CLI 使用 24。该版本[官方包声明](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/apps/cli/package.json)要求 `^24.22.3 || >=26.13.1`。替换 HOME 后再执行原脚本可能失败。应先定位受支持的真实启动组合，再在隔离环境下验证。不要执行未知脚本猜测用途，也不要要求用户替换前端的 Node.js。

**最小检测顺序。** 校验来源与路径 → 隔离执行 `--version` → 检查受控配置 → 启动 [ACP 模式](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/apps/cli/README.zh.md) → `initialize` → `session/new` → `session/close` → 关闭输入并限时回收子进程。后续要验证自带扩展已经启动。不要无参数启动或用个人 Web 会话做探针。实测两个版本都报告 `agentInfo.version = 0.0.1`，只能用实际程序版本和指纹区分。

「使用桌面端」只启动[内置命令](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/apps/desktop/README.zh.md#terminal-command)。不连接桌面私有服务，不复制 Cookie，不占用 `desktop` 配置，不要求登录或保持图形窗口运行。桌面更新可能同时替换 CLI，必须复核整套入口。

## 3. 一键下载的候选方案

**先验证 [DeepSeek 官方运行包](https://pypi.org/project/deepseek-harness-runtime-bin/0.3.0rc2/)。** `deepseek-harness-runtime-bin` 的平台 wheel 包含普通 dsh、Node 运行时及配套文件，提供 `dsh` 命令。相比在用户电脑上临时解析 npm 依赖，这条路径能按平台审核完整文件。须显式设置独立 `DSH_HOME`。可在应用专属目录安全展开并保留原布局，按官方启动逻辑调用原生程序。无需全局 pip、npm 安装或附加下载 Office 和创作工具。

| 发行包平台 | 该版本体积 | 要点 |
| --- | ---: | --- |
| Linux x64 / arm64 | 96.9 / 98.7 MiB | manylinux 2.28，核对 glibc、架构与系统限制。WSL2 使用 Linux 规则 |
| Windows x64 | 87.0 MiB | 该版未提供 Windows arm64 安装包 |
| macOS arm64 / x64 | 91.4 / 94.6 MiB | 包标签为 macOS 14.0，需核对原生签名、架构和随附启动助手 |

**下载复核。** 以 [PyPI 版本元数据](https://pypi.org/pypi/deepseek-harness-runtime-bin/0.3.0rc2/json) 的 Linux x64 文件为准，官方、阿里云、华为云三份文件长度均为 101,623,730 字节，逐字节一致，SHA-256 为 `3f51e90feff92d57b19ddc9a4efbd353c03fef077c4541cc7a6f51ae2c9d44a6`。请求前 64 字节时阿里云返回 206，华为云本次返回 200，清华镜像返回 403。恢复下载必须核对 206 和 Content-Range，返回整包就从头校验，不能接在旧片段后。结果仅覆盖这次取样，不能据此保证某条线路更快或长期有效。

**版本处理要单独设计。** [现有清单](../../app/backend/src/harness_versions/metadata.py)只接受三段数字以及 npm、GitHub、Google 来源。PyPI 的 `0.3.0rc2` 和 CLI 的 `0.3.0-rc.3` 等标识不能截成 `0.3.0`。本次包内发行元数据标为 `0.3.0rc2`，另一个运行时标记文件写的是 `0.0.0-dev`。不能用单个标记推断实际程序版本。

1. 按[版本规则](../产品设计/Harness版本管理PRD.md#dsh-包和版本识别)独立维护 dsh 签名清单，分别记录包版本、实测程序版本、目标平台与系统下限、应用兼容范围、核准来源、字节数、整包及入口与助手摘要、已验证扩展版本。按发行规则处理预发布顺序，兼容范围与停用精确匹配。原有两种清单及旧客户端继续独立工作。
2. 按[维护者流程](../../scripts/harness/README.md)在无账号、无签名密钥的独立环境验证安装、受限 ACP、扩展加载、工具、取消、更新和回退。拒绝危险解压路径、链接和意外可执行文件。维护者逐次审核后才推荐。拥有本机 CLI 的用户无需等待托管版本发布。
3. 若平台包无法运行所需模式，转评估固定 Node 与锁定依赖的官方 npm 方案，单独核算平台可选依赖、包完整性和安装脚本风险。直接运行 `npx …@latest` 不能满足[既有版本管理规则](../产品设计/Harness版本管理PRD.md#3-哪些版本能装)。在验证通过前保留本机复用与官方指引。

## 4. 会话和实时输出

**ACP 负责会话。** 使用[官方 ACP v1](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/acp/acp/README.zh.md>) 的标准输入输出协议。每个活动节点独立进程，启动参数形如 `dsh --profile acp --patch <受控配置>`。每次调用核对当前连接、程序指纹、模型、工具范围、沙箱、会话代次和本地路径。禁止前端提供任意补丁或启动命令。

- 从 `session/new` 返回的 `configOptions` 获取模型选项和 `reasoning_effort`，以 `session/set_config_option` 写入并复核。保留完整的原生选项值，不能只看名称。实测默认路由出现 `off / low / high / max`，自定义路由可只提供部分档位。窗口用量取 `usage_update`。
- **握手成功不证明登录成功。** 两端在无凭据时都返回了模型和档位，`authMethods` 均为空，图片能力均为 false。只有另行核实连接与目标路由后才可标为可用。原生图像需对实际模型单独探测。
- 用 `session/prompt` 交付，`session/cancel` 取消，`session/close` 释放。关闭后仍可恢复会话，协议不负责删除。取消、超时、异常断连、请求是否已受理不明时废弃该会话和授权，按本地合法路径重建。不得唤醒可能仍含旧输入的队列。[内置重试](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-retry/README.zh.md>)须显式核查，模拟中关闭了该插件，发布前另测断网、限流及中断是否重投。

**仅监听 ACP 正文无法满足 Curio 的流式要求。** 模拟服务先发两段正文，间隔约 500 毫秒，再等待约 260 毫秒才结束。两个程序的 `agent_message_chunk` 都在结束后一次返回拼接结果。响应途中取消时，仍可能收到残文，随后才得到 `cancelled`。

**已验证的改进办法。** 通过[启动补丁](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/boot/app-boot/README.zh.md>)加载临时扩展，只监听 [`agent/assistant-stream`](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/core/agent/README.zh.md>) 的正文 `text-delta`。在两端均提前收到了两段正文。实施时建议按以下规则接入[现有调度器](../../app/backend/src/scheduler.py)。

1. 用本进程专用管道传送扩展事件，启动先核验扩展身份和就绪信号。标准输出保留给 ACP，测试用的标准错误输出不可作为正式正文或日志通道。禁止传送思考内容、凭据或未过滤的工具参数。
2. 按任务、会话代次、模型尝试、步骤和序号去重。实时片段供界面预览。以该步骤正式提交的 ACP 正文校对，只追加尚未显示的部分。完整结果再到达一次时不得重复写入。
3. 临时输出可能被撤销。丢弃、重试、断流或校对不一致时，要能用权威快照纠正已展示片段。现有 `run.delta` 只能追加，实施时增加 [run.replace](../系统设计/接口设计.md#4-实时协议)和重连测试。仅最终成功内容进入有效历史。不能靠拆分整段文本假装实时输出。

## 5. 登录、工具与隔离

### 程序和账号分开

[DeepSeek 账号](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-deepseek-account/README.zh.md>)与 [API Key](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-deepseek-api-key/README.zh.md>) 是两条独立路由。官方[账号服务](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/account/deepseek-account/README.zh.md>)提供浏览器授权、身份及余额查询，依赖回调环境。ACP 本身没有给出登录入口。下一步需验证隔离的官方登录流程、回调来源、取消、换号和失效，不推断 CLI 能自动沿用桌面授权。

[本地凭据](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/credentials/credentials-local/README.zh.md>)可能优先于环境变量，工作目录和用户目录的环境文件也会参与查找。每个连接使用独立凭据范围，每个会话使用独立的配置、缓存和空工作目录。只注入本次授权信息及必要系统、网络配置，隔离用户插件、技能、项目指令、其它密钥和历史。仅更换 `DEEPSEEK_API_KEY` 不足以切换身份。

[Messages 适配器](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-deepseek/README.zh.md>)和 [pi-ai](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/llm/llm-pi-ai/README.zh.md>) 都能指定目标服务。在独立连接里按允许字段生成配置，精确限定目标服务、协议和模型，禁止随重定向转发凭据。未匹配的自部署服务不复用官方搜索或账号。首版已确定两类协议均可手填或从本机导入，见[连接设计](../系统设计/专题设计/DeepSeekHarness接入与设置.md#2-添加连接和本机导入)。

### 工具必须在执行前受控

本次 WSL2 的默认模拟请求向模型提供了 24 个工具，包含命令、通用读写、子任务和任意网址抓取。仅挂载附件 MCP 还会带出三项通用资源操作。只靠工作台拒绝弹出的审批，无法阻止所有工具，因为部分默认调用根本不发出审批请求。

**验证方法。** 在隔离配置中选择只读策略，停用不需要的工具、通用 MCP 资源及任意网址抓取。只从 [ReaderBroker](../../app/backend/src/reader_broker.py) 生成可信的 MCP 描述。用 [`tools/pre-execute` 与 `ctx.tools.guard`](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/core/tools/README.zh.md>) 限制实际执行，并以需要确认的调用验证 ACP 审批。通过 [Search API 配置](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/web/web-deepseek-api/README.zh.md>)明确选择搜索来源，关闭附带原问题的 `sendOriginalQuestion`。[`web_fetch`](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/web/tool-web/README.zh.md>) 另行禁用。

| 用例 | 模型收到的工具 | 实际观测 |
| --- | --- | --- |
| 无文件、关闭搜索 | 0 项 | 文字问答成功 |
| 仅开搜索 | 仅 `web_search` | 工具列表符合预期 |
| 仅授权文件 | 仅专用 `read_attachment` | 读取成功，模拟模型再请求搜索时被拒绝 |
| 两者都开并允许 | 仅上述两项 | 同一个 `session/prompt` 内先读再搜。第三次模型调用同时含文件标记和搜索标记，模拟搜索请求未包含原问题字段 |
| 两者都开并拒绝 | 仍显示上述两项 | 两次审批返回拒绝，读取代理和搜索端点均未收到实际调用 |

使用真实 [`reader_mcp.py`](../../app/backend/src/reader_mcp.py)，读取授权服务、搜索服务及模型响应均为模拟。未执行真实文件解析、OCR、外网检索或真实引用核实。

**审批要关联两条事件。** 实测 `session/request_permission` 带有会话 ID、`toolCallId` 和选项，工具名称和参数在此前的 `tool_call` 中。按同一会话和调用 ID 匹配，读取工具完整名称为 `mcp__curio-attachments__read_attachment`。来源、授权或调用上下文不匹配时拒绝，取消和断线撤权。

**沙箱判断。** [dsh 本地沙箱](<https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/sandbox/sandbox-local/README.zh.md>)对命令和派生进程提供限制。它无法单独证明主进程、配置插件与附件解析均被隔离。按[现有安全策略](../产品设计/Harness沙箱与安全设置PRD.md#3-设置与生效方式)验证问答进程，附件解析继续独立执行 S01。权限配置缺失、守卫未加载或工具范围不明时，交付正文前停止。

## 6. 实施入口和待验证项

下表对应[实施顺序](../系统设计/专题设计/DeepSeekHarness接入与设置.md#6-实施与验收顺序)。已定稿的是设计，应用代码和实际接口尚未接入。

| 位置 | 后续工作 |
| --- | --- |
| [AgentProvider](../../app/backend/src/providers.py)、[应用注册](../../app/backend/src/api.py)、[相邻适配器](../../app/backend/src/antigravity_cli/) | 新增 `dsh` 适配器，拆分程序探测、连接、受控启动、ACP、扩展和版本管理。按现有调度规则接入能力、用量、审批和独立队列。未启用时不启动问答进程 |
| [设置接口](../系统设计/接口设计.md#deepseek-harness-扩展)、[存储](../系统设计/数据库设计.md#deepseek-harness-连接与模型) | 在 `/api/v1/connection/dsh` 下按[工作台权限](../系统设计/接口设计.md#antigravity-与-deepseek-harness-管理权限)提供状态、探测、选用、连接、验证、安装进度及取消操作。持久化稳定连接 ID 和模型偏好。凭据与程序路径留在本机私有目录，排除在备份、导出、诊断及 Git 之外 |
| [命令](../../app/backend/src/commands.py)、[模型规则](../../app/backend/src/model_settings.py)、[会话](../系统设计/专题设计/Harness接入与会话管理.md#复用与失效) | 核对执行方硬编码分支、模型标识长度、凭据轮换、重生成与按需压缩。账号、权限、版本或沙箱变化后使旧会话和能力验证失效。检查数据库与前端枚举后再决定是否迁移 |
| [设置弹窗](../../app/frontend/src/components/modals/SettingsModal.vue)、[设置状态](../../app/frontend/src/stores/settings.ts)、[输入框](../../app/frontend/src/components/workspace/Composer.vue) | 新增连接及模型页、配置入口、费用与工具状态、错误修复路径。同步请求类型、模拟服务、标题、摘要、用量和安全页 |
| [下载与审核](../../app/backend/src/harness_versions/)、[平台策略](https://github.com/H-Major/Curio/blob/6eb3d2aac954d2565a6ed60b8f9d983d8768994a/app/backend/src/sandbox/policy.py) | 分别验证已安装程序、桌面内置命令、托管包与扩展。增加镜像一致性、版本排序、回退与原有清单兼容测试。平台、程序和工具证据不得互相代替 |

**下一步先验三件事。** 在独立测试环境运行官方 wheel 内的 dsh 并验证受限扩展。实测官方登录、Key、本机导入与自定义服务，检查连接间的隔离。最后经授权用公开资料验证真实同轮读搜、费用和出处。上述条件分别记录，不能用本次模拟结果关闭正式验收。
