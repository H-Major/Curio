# Antigravity 接入验证

2026-12-18 · AC-21d · [验收条件](../产品设计/Antigravity接入与设置PRD.md#7-验收场景) · [本次实施日志](../docs-for-agents/开发日志/2026-12-18-26-Antigravity接入实施.md) · [早期调研](Antigravity接入可行性分析.md)

## 本机登录识别

2026-12-28，管理员原生复用开启后，通过 Curio 首次使用能力接口核对已有 Google 登录。Windows 的 agy 1.6.4 没有统一标记，续订请求省略了 `scope`。修正发现条件和刷新校验后，续订返回 HTTP 200，身份确认并取得 8 个模型。WSL2 Linux 的 agy 1.6.3 使用文件登录，也确认身份并取得 8 个模型。未重新登录、未发送问题。Linux 系统钥匙串和 macOS 未实机验证，macOS 原生执行仍待放行。

参考 [Orca 的 ACP 启动处理](https://github.com/stablyai/orca/blob/main/src/main/antigravity/acp/antigravity-host-acp-auth-retry.ts)。区分两类探测。一次性状态命令若仅报告尚未登录，最多再查两次，共用 30 秒期限。支持会话列表的 ACP 在原连接遇到 `-32000 Authentication required` 时，等待 150、250、400 毫秒重查只读列表。不会重放建会话或提问。撤权、身份变化与传输超时分别处理。

## Windows 独立 CLI

**v0.4.0 本机系统登录**　管理员选择已核验的本机 agy 1.6.4 后，原生来源识别 Google 登录，无需再次授权。真实目录取得 8 个模型。管理员 registered 接口以 `gemini-4-neon` 低档完成 1 次真实流式短答。测试关闭个人扩展，仅在测试出口将 CLI 附加的个人目录前缀替换为合成目录。未验证完整个人配置或真实网页。见[适配及复验记录](../docs-for-agents/开发日志/2026-12-27-30-Windows本机agy登录.md)。

### 历史独立授权与容器记录

2026-12-27 · [家庭版真实网页测试](Windows家庭版验收/四款真实账号网页验收.md#antigravity-失败边界)完成独立授权及模型目录，工具调用和最终交付未通过。受管 MCP 说明仅列本轮可用的参数结构，仍按原有审批、命令回执和授权范围执行。

Windows 11 专业版的独立 agy 1.6.4 已核对标准安装路径、签名、ACP、模拟双账号和工具交付。同摘要固定样本通过真实 Gemini Key 短问答。见 [AC-47 分项记录](Windows原生适配验证方案.md#专业版合并后验收)。

2026-12-27 · 同一安装程序从 WSL 仓库目录直接执行 `login --status` 返回未登录，切到 Windows 本地目录后成功。原生 PowerShell 下普通模式和 `--no-server` 均确认 Google OAuth。另在临时空目录由官方 CLI 使用现有 Google 登录完成一次真实短问答。

[官方登录说明](https://antigravity.google/docs/install/?tab=cli)列出 Windows 凭据管理器。该环境没有 [Curio 原生来源](../../app/backend/src/personal_connections/native_sources.py)所需的两份文件。独立 AppContainer 无法直接使用宿主登录。宿主 CLI 和 Curio 内的 Gemini Key 分开验证，均不能代替受管订阅问答。

**Windows 独立授权已实测。** 在「添加连接 → 登录 Google 账号」发起授权。Google 只显示授权码时直接粘贴这一串码，也可回填完整的官方回调链接。仅提交给发起授权的 Curio 页面。登录成功后使用该个人连接，无需更改 Windows 原有登录。仅有系统钥匙串记录时不会静默导入。

[隔离授权](../../app/backend/src/isolation/antigravity/google.py)在 agy 1.6.4 上发现非空授权文件和新版空标记 `.gemini/antigravity-unified-session`。兼容旧版同目录标记，保持凭据库原有两个字段。仅接受已生效方案或唯一的已有选项。若没有出现选单，也须依次核验正常退出、授权交换、材料完整性和新进程的同一身份。Windows 实机已用真实 Google 订阅通过模型目录和一条短问答，见 [WIN-15](Windows原生适配验证方案.md#专业版订阅复验)。

## 账号版 Google 订阅

2026-12-22 · [实施与检查](../docs-for-agents/开发日志/2026-12-22-22-Antigravity订阅.md) · WSL2 x86_64 · 真实 agy 1.5.30、1.6.0，模拟 OAuth、账号目录、生成与搜索。未使用私人凭据。

- [隔离协议](../../app/backend/tests/test_isolated_antigravity.py)覆盖官方 CLI 单方案登录、一次性回填、短期令牌续签、撤销、身份变化、目录和问答。限制项目、模型、工具与搜索，拒绝附加点数、重复请求和未授权出口。两个版本都收到正文与搜索回执。
- [双账号](../../app/backend/tests/check_isolated_accounts.py)并行使用 Google 订阅与 Gemini Key，跨用户提交回调被拒绝。验证个人连接、调度问答、断开与私密材料隔离。复现时将 `CURIO_ISOLATED_AGY` 指向受审程序，运行 `tests/test_isolated_antigravity.py` 和 `tests/check_isolated_accounts.py::test_program_to_answer_and_disconnect[antigravity]`。
- 订阅模拟环境中两个版本都未提供可用的 MCP 附件调用，未取得读取及同轮读搜证据。保留独立工具判定。真实订阅、计费与额度、浏览器、其他平台及 [AGY-10](../产品设计/Antigravity接入与设置PRD.md#7-验收场景) 待验。下方为单用户版历史证据。

**账号版兼容补验**　[自动检测记录](../docs-for-agents/开发日志/2026-12-22-23-Harness自动兼容检测.md)补充 WSL2 实际 agy 1.6.1。未部署验收服务、关闭本机凭据复用时，管理员选用程序后通过断网握手、重启复核和暂停检查。双账号使用模拟上游完成 Google 订阅与 Gemini Key 问答、搜索与断开。未接入真实私人账号。

**管理员原生复用补验**　WSL2 临时实例以 agy 1.6.1 在隔离环境核对本机 Google 账号，实际访问 Google 登录及模型目录，首次检查仅返回 2 个 Orchestrator，后续已修正下文所述的分组识别问题。再次检查复用了目录。选中模型后，调度器再次核对身份，官方 CLI 构造了生成请求。在发送前由本地模拟上游返回正文，确认任务完成。网络波动期间曾出现握手及超时失败。未向 Google 发送测试问题，真实生成、计费、浏览器和其他平台待验。[回归用例](../../app/backend/tests/test_local_connections.py)覆盖换号、退出、同一账号短时复用和普通用户隔离。

**分组模型补验**　2026-12-22 · WSL2，agy 1.6.1。Google 返回的具体模型 ID 包含思考强度后缀，ACP 以模型组和单独的 `thought_level` 表示。修复后真实 Google 目录经原生来源和能力接口返回 8 个模型，包含 4 个 Gemini、2 个 Claude 和 2 个 Orchestrator，共 23 种组合。此数量只记录本次实测。另用真实 CLI 和模拟服务核对 Gemini Neon 的 4 档、Claude Opus 的 3 档和两者的默认值，均生成预期请求并收到模拟正文。未向 Google 发送生成请求。

### 订阅双额度池

2026-12-23 · WSL2 x86_64 · [AGY-06 与 AC-29](../docs-for-agents/开发日志/2026-12-23-19-Antigravity订阅双额度池.md)。以下 Google 服务、登录和额度均为模拟数据。

- [隔离 CLI](../../app/backend/tests/test_isolated_antigravity.py) 使用受审 agy 1.6.0。错号被拒，分组剩余比例、0% 和 UTC 重置时间来自 `usage --json`，查询期间无生成。[双账号](../../app/backend/tests/check_isolated_accounts.py)使用本机 agy 1.6.2 通过工作区接口核对 Google 订阅读数与 Gemini Key 跳过。两版一次命令都可能在内部重复读取 Google 摘要，按 Curio 启动的查询命令数核对合并。
- [本机来源](../../app/backend/tests/test_local_connections.py)用模拟宿主文件和驱动核对并发合并、另一组的分支推送、同组共享、未知模型跳过和换号清理。[额度缓存](../../app/backend/tests/test_isolated_authority.py)核对独立重置与过期，[菜单组件](../../app/frontend/tests/components/usage.test.ts)核对切组后迟到的更新及最低周期。实账额度、浏览器、其他平台待验。

## 单用户版记录

**已验证的使用路径**　WSL2、Linux glibc x64、Bubblewrap。选择本机 agy 1.5.30 或安装 Curio 推荐的 1.6.0。两版均以同一个真实个人 Google 账号完成同轮附件读取、联网搜索和出处核对。正式签名的推荐清单只包含 Linux x64。Windows、macOS、其他架构和 musl 暂无推荐包。它们保留本机检测、指定路径和官方安装指引，未完成原生验收。

## 实际账号与公开资料

- 用户主动确认已登录的个人 Google 身份后再检测，返回 7 个模型。共发起三轮公开测试，未输入真实 API Key、未开启额外付费。测试数据和授权均置于临时环境，仓库不保存真实账号、令牌和问答原文。
- 前两轮分别使用已有 CLI 和通过临时测试清单安装的官方 CLI。工作台生成文本附件，包含每次变化的资料编号、[Python 3.12.0](https://www.python.org/downloads/release/python-3120/) 发布日。只在文件中给出编号。记录到同轮完成的 `call_mcp_tool` 和 `search_web`。回答给出编号、文件行引用及 [Python 3.13.0](https://www.python.org/downloads/release/python-3130/) 发布页，日期与官网一致。
- 第三轮使用 1.6.0，走普通分支上传和提问接口。附件记录 3.13.0，问题要求查截至 2025-01-01 最新的 3.13 正式版并比较。任务完成，同轮读取一次、联网搜索两次。手工核对已入库回答中的文件行引用、官网链接和日期。[3.13.1](https://www.python.org/downloads/release/python-3131/) 于 2024-12-03 发布，距 3.13.0 的 2024-10-07 相隔 57 天。
- **范围**　真实验证只对上述环境和账号成立。新连接、新模型或更换程序后需要在模型页确认发送一次公开样例。检查不读取工作区文件，不自动重试。单独成功的读、搜结果不拼成同轮认证。复验完整作答却缺少证据时撤销旧结果，检测不到可靠用量时显示暂不可用。

## 逐项记录

| 编号 | 已完成验证 | 限制与后续 |
| --- | --- | --- |
| AGY-01 | Chromium 通过真实前后端访问。模拟主服务离线、无可用 OpenCode，选择 Antigravity 后从空白会话发送中文首问和续问。首次配置未触发试问，未改动环境配置脚本 | 未在三种系统全新安装操作系统依赖 |
| AGY-02 | 真实 CLI 做原生身份、版本与 ACP 握手。模拟中文空格路径、相对路径、失效路径、文件替换、恢复检测及候选不自动授权。[Windows App 2.43.1 实装复核](../docs-for-agents/开发日志/2026-12-26-10-Windows桌面内置CLI复核.md)未发现独立 agy，WSL2 独立 agy 1.6.3 通过断网握手 | 桌面程序本身不作为 CLI。Windows 与 macOS 账号版执行未验 |
| AGY-03 | Chromium 测试[正式签名清单](../../app/backend/src/harness_versions/antigravity.json)。两个窗口共用任务，10 MiB 处取消、刷新并从相同位置续传。关闭页面后任务仍完成，下载 129,748,436 字节。独立进程读取保存的选择、重新验签、校验入口与握手通过。安装后无需重启即可添加连接 | 使用官方源分段下载，无已核验的国内镜像。未模拟操作系统断电 |
| AGY-04 | 维护工具先审核候选，获批后重新取包并生成独立格式 2 清单，核对签名和草稿完全相同。格式 1 清单和根公钥未变。测试覆盖两份清单不可互用、错误来源、路径穿越、异常归档、更新、换回和停用后重启恢复。签发后再次核对上游为相同版本 | 仅本地签发。合入公开分支前，远端检查可能暂时不可用，仍可使用有效内置清单。完整性校验不通过不执行 |
| AGY-05 | 真实个人登录复用与身份复核，另外使用真实 CLI 在空白目录取得独立授权入口并取消。模拟取消、拒绝、迟到回调、已有账号变化、无效 Key、重复确认和写入失败 | 完成独立登录用模拟授权码。独立登录暂限 Linux / WSL2，不能确认原生凭据隔离的平台禁止新建独立登录 |
| AGY-06 | 使用两个模拟 Google 身份与一个模拟 Key，验证并发分支、启停、恢复、连接替换、同名模型、用量池、过期读数及写入失败不覆盖原设置 | 未使用第二个真实 Google 账号或付费 Key，未验证真实账单 |
| AGY-07 | 验证 8 个模型隐藏 2 个后新增 1 个，仍展示 7 个。验证默认、隐藏冲突、固定与可选档位，双连接的同名模型可独立选择。Chromium 检查了桌面和 387 像素窄屏 | 模型和强度来自所选 CLI、连接的会话选项，不固定为测试目录 |
| AGY-08 | 真实 CLI 通过本地模拟服务验证续问。调度测试覆盖流式中间状态、并发、取消后重建排除残文、原样重试、临时重生成、重启与跨 Harness 子分支 | 未以三个真实外部服务同时在线互相派生分支 |
| AGY-09 | 两个模拟连接分别保存标题和分支摘要、切换思考档位、独立清空。验证原文装得下时跳过摘要，超限才调用指定组合，辅助会话不带附件和搜索。复用已有会话重建压缩测试 | CLI 自身的命名请求可能产生额外用量，未分拆账单 |
| AGY-10 | 已通过上方真实同轮验证。另用真实 CLI 与回环服务覆盖四种读搜组合、继承附件、关闭搜索后继续读取、授权回收和验证失效。模拟搜索失败后手动重试 | 仅开放实际核验的模型能力。附件走现有隔离读取器，不声明原生图片直传 |
| AGY-11 | 真实 CLI 在 Bubblewrap 和本机直接运行下均拒绝内部任务工具。移除受限配置后在发送前阻断。检查模型可见的工具、项目外读取限制、进程和临时授权回收 | 尚需异平台进程、扩展与系统凭据存储的实机验证 |
| AGY-12 | 模拟远端来源，开启访问且沙箱可用时允许所有已启用和新增连接，停用一条不影响其他连接。[远端管理回归](../docs-for-agents/开发日志/2026-12-20-06-远端管理agy和dsh.md)覆盖程序选用、登录复用、添加密钥和模型设置。关闭隔离后远端仍能编辑默认组合，问答模型不可用。关联回归包括 OpenCode 的逐条授权 | 未使用第二台实体设备，未进行付费远端请求 |

## 复查入口

- [后端 HTTP、调度与连接测试](../../app/backend/tests/test_antigravity.py) · [真实 CLI 回环测试](../../app/backend/tests/test_antigravity_native.py) · [安装与版本测试](../../app/backend/tests/test_antigravity_versions.py) · [前端组件测试](../../app/frontend/tests/components/personalConnections.test.ts)。
- 从仓库根目录执行以下命令。真实 CLI 测试须已安装可信的 `agy`，只访问本机模拟模型服务。没有对应程序或隔离读取器时记录跳过。禁止将实际账号、项目资料和私钥带入候选版测试环境。

```bash
(cd app/backend && uv run --frozen pytest -q tests/test_antigravity.py tests/test_antigravity_versions.py)
(cd app/backend && CURIO_TEST_AGY="$(command -v agy)" uv run --frozen pytest -q tests/test_antigravity_native.py)
(cd app/frontend && pnpm test tests/components/personalConnections.test.ts tests/components/settingsPage.test.ts)
uv run --frozen --project app/backend python -m scripts.harness list --antigravity
```

后续推荐版按[维护者审核流程](../../scripts/harness/README.md)逐平台重新审核。真实账号测试只在得到相应授权后进行。
