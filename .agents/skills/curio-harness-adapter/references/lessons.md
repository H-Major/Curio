# 按症状排障

以下是可重现的原因或测试边界。先用对应样本区分原因，再决定改哪一层。不要把单一版本的现象固化成公共限制。

| 现象与适用范围 | 怎样复现和辨别 | 修复位置和证据 |
| --- | --- | --- |
| Codex 订阅余量长期不显示（代理/慢网下） | 在带代理或系统 DNS 污染环境调用 `codex.report`，观察是否重复触发 `accounts/check` 被 403 拦截、6 秒 `quota/status` 超时，以及 `codex-acp 2.17.0` 的 `quota/status_update` 是否省略 `state` 字段 | [codex.report](../../../../app/backend/src/isolation/codex/__init__.py) 改为经 `egress.exchange` + `METADATA` 直接发起单次 `GET /backend-api/wham/usage`，复用 [quota.snapshot](../../../../app/backend/src/isolation/codex/quota.py) 校验裁剪；`quota.project` 兼容增量省略 `state`。见[修复日志](../../../../docs/docs-for-agents/开发日志/2026-12-26-03-修复Codex与AGY订阅余量显示.md) |
| WSL2 下多请求隔离命令（如 `agy usage --json`）频发 30 秒超时 | 在 WSL2 分别计时 `getaddrinfo` 与逐 IP 的 `policy._off_host`（`socket.bind`），确认 16 个解析地址是否因 WSL2 250 ms 绑定限频阻塞事件循环约 4 秒/次，再核对前端 `getQuota` 是否仍用 30 秒默认时限 | [policy.py](../../../../app/backend/src/identity/policy.py) 在 Linux 改用 `getifaddrs` 枚举本机地址（回退 `socket.bind`）并为 `resolve_public` 增加 30 秒有界缓存与并发去重；[antigravity.report](../../../../app/backend/src/isolation/antigravity/__init__.py) 放宽至 60 秒，前端 [quotaTimeout](../../../../app/frontend/src/api/auth.ts) 对齐后端预算 |
| 回复已结束，异步成品未出现 | 分别让后台结果早于和晚于 prompt 响应，比较关闭与保留通道。核对同任务成功、失败及后续回复 | [接入入口](runtime.md#开发项目异步交付)与[四款实测](../../../../docs/docs-for-agents/开发日志/2026-12-25-07-Harness异步交付验证.md#nh-11-实施)。核对退出码、后台回执与成品，取消回复后仍须核实作业，恢复会话不保证恢复作业 |
| 打开新聊天时 Harness 消失、变成 `fake` 或提示对话加载不完整 | 延迟建树响应，复用 [Harness 待选的空根](../../../../docs/系统设计/接口设计.md#待选空根)。先看等待页是否渲染按钮，再比对根摘要与同步的 `head.harness_id`。显式 null 表示待选，不能回填新会话默认项 | [等待页](../../../../app/frontend/src/components/workspace/SessionWriting.vue)只展示选择。[模拟同步](../../../../app/frontend/src/api/mock/branchSync.ts)保留 null，[前端校验](../../../../app/frontend/src/engine/branchSync.ts)只对无问答且没有下一轮组合的空根接受该值。见 [IN-02 与反例](../../../../docs/docs-for-agents/开发日志/2026-12-25-04-新聊天输入框按钮.md#验证) |
| 开发项目提示找不到 `codex-code-mode-host` | 对比实际启动的 CLI 副本和解析后的原安装目录。0.179.0 在 CLI 旁查找，单独把原目录放入 PATH 无效。用临时目录、合成登录和断网跟踪文件查找，真实工具验证再核对主机进程及工具回执 | [开发辅助程序](installation.md#用户选用程序)与[并发补齐、替换拒绝及实测](../../../../docs/docs-for-agents/开发日志/2026-12-24-20-Codex开发项目CodeMode.md#验证) |
| 开发项目手选 Codex 原生订阅提示重新登录 | 分清普通问答、项目原生默认、手选原生与导入副本。用合成登录对照实际 CODEX_HOME，确认原生程序能看到自己的续签材料。ACP 的 `-32000` 不能单独证明令牌过期 | [开发执行边界](isolation.md#管理员开发项目)及[换号、续签与回环验证](../../../../docs/docs-for-agents/开发日志/2026-12-24-19-Codex开发项目原生连接.md#验证) |
| Codex 声明支持 Fork 但旧回答没有可用位置 | 在临时 CODEX_HOME 用 0.180.0 和 ACP 2.14.1 回放两轮。核对客户端声明、第二问前游标与回放结果。刚结束时若仍被原程序占用，声明支持也不能接手 | [原生代理](../../../../app/backend/src/acp_proxy/native.py)在握手时声明游标，关闭本次句柄。占用时重建，不删除记录、抢锁或固定等待。[回环实测](../../../../docs/docs-for-agents/开发日志/2026-12-24-16-分支原生Fork需求.md#实施与验证) |
| OpenCode 2.6.7 原生回放正确，实际外发却拒绝历史 | 核对旧回答与第一条新问题之间的 `<fork-notice>` 及旧回答的空 `reasoning_content`，再换成非空推理或不同回答做反例 | [逐条核对](../../../../app/backend/src/isolation/opencode/transcript.py)只去掉局部通知及空字段，任何非空推理或历史不匹配都拒绝。[用例](../../../../app/backend/tests/test_acp_proxy.py) |
| 开发项目里 dsh 自定义模型可选，提交后却未请求上游 | 使用临时 DSH_HOME 和受控端点，只写凭据引用，再在启动环境补入自定义服务的 `apiKeyEnv`。比较上游是否收到模型和工具调用 | [dsh 开发适配器](../../../../app/backend/src/harness_plugins/dsh/development.py)同步生成配置和进程变量。核对实际服务商与模型二元组。[验证记录](../../../../docs/docs-for-agents/开发日志/2026-12-24-10-管理员开发项目.md#原生程序证据) |
| 后台出现 `CONNECTION_CATALOG_TIMEOUT`，原模型仍可选 | 先让原生来源检查成功，再令目录暂时不可达。查看所选行的 `catalog_state` 和 `catalog_error`。单读能力会复用失败状态，查同模型候选也不会重试原连接 | 核对[定向复检与等待时限](models.md#增量与弱网)。[Antigravity 与 Codex 复现](../../../../app/backend/tests/test_connection_timing.py)覆盖暂时失败、复检超时、Codex 用原模型发送和手动恢复，[输入框](../../../../app/frontend/tests/components/composer.test.ts)覆盖保留草稿和切换对话 |
| Antigravity 额度分组为空或切换模型后读数相同 | 让模拟上游给两组返回不同百分比。agy 1.6.0 和 1.6.2 的上游组与周期用 `displayName`，CLI 输出用 `name`。在 1.6.2 只填上游 `name` 得到空标签。再核对模型的 `pool_id` 是否按组区分 | [模拟 Google 服务](../../../../app/backend/tests/test_isolated_antigravity.py)、[分组解析](../../../../app/backend/src/harness_plugins/antigravity/quota.py)及[多池查询](authentication.md#一次查询多个额度池) |
| 旧对话提示模型不可用，另一连接却能选到同名项 | 在原连接完成问答后替换连接，让相同原生 ID 只出现在后续页。先查节点的 `next_model` 和当时的连接，再区分隐藏、原连接检查失败和提交报错 | [同一模型换连接](models.md#旧对话切换同一模型的连接)。后端 [test_catalog_paging_large_reference_and_owner_scope](../../../../app/backend/tests/test_personal_connections.py) 覆盖不透明 ID 与移除连接，前端 [AC-26](../../../../app/frontend/tests/components/composer.test.ts) 核对强度、草稿与迟到响应 |
| HP-11 新插件审核样例找不到 native 测试 | 对照[候选审核](../../../../scripts/harness/audit.py)的执行顺序。wheel 先跑实际程序往返，成功后才进入账号隔离阶段 | [发布契约](../../../../app/backend/tests/harness_contract/test_release.py)用含跳过项的结果验证拒签，避免依赖文件名或把全部阶段放在同一批执行 |
| HP-12 空目录或单插件缺少顶层 harness_id | [账号测试客户端](../../../../app/backend/tests/leased_client.py)默认带 `X-Harness-Contract: 2`，省略显式请求头仍会读取 v2 | [目录样例](../../../../app/backend/tests/harness_contract/run_directory.py)核对 `harnesses` 中的注册顺序。移除插件后再核对历史可读、禁止新提问 |
| 换平台后 CLI 能启动但登录、附件或工具失效 | 用[替代平台](../../../../app/backend/tests/test_isolation_platform.py)改变工作区、程序后缀、配置目录及工具命令。检查程序收到的路径是否仍为原系统的绝对路径 | 通过[平台执行接口](isolation.md#平台执行接口)取得隔离区路径，读取凭据和管理端仅用本次会话的受控操作。若只有真实机器失败，另查程序资格与可用组件 |
| 主程序版本正确却提示缺少目标版本 | 固定 CLI 版本，只改变配套组件的目标版本，比较两次匹配结果 | 先看[多组件版本排障](#多组件版本排障)，逐项解释差异 |
| 版本相同却要求重新验收 | 固定程序及配套文件，把时钟推进数年，再单独替换程序、Node 或改变兼容要求。旧报告仅随时间推移仍可用 | 核对[执行标识](../../../../app/backend/src/account_programs/execution.py)和[联合验收](../../../../app/backend/src/account_programs/acceptance_parts.py)。到期的操作预览可重新生成。[验证依据](../../../../docs/技术验证/Harness验收与发布验证方案.md#验收长期有效) |
| 选用可信本机程序却提示安装验收服务 | 在新实例分别走程序选择和管理员验收，检查哪一步阻止启用 | [程序探测](../../../../app/backend/src/isolation/probe.py)与[版本验收](../../../../app/backend/src/account_programs/acceptance.py)职责分开。保留停用、程序身份和沙箱校验。[WSL2 验证](../../../../docs/docs-for-agents/开发日志/2026-12-22-23-Harness自动兼容检测.md) |
| 验收页所有插件都缺环境，重新配置后仍能看到失败 | 比较当前环境状态和失败任务时间。先核对两项子进程状态与实例绑定，再查候选本身 | [版本验收与排障](version-acceptance.md#按症状定位)和[环境检查](../../../../app/backend/src/account_programs/acceptance.py)。历史失败记录不能说明当前环境仍不可用 |
| 验收清理时普通问答中断或残留检查误报 | 在同一用户总线上保留一次普通会话与另一轮验收，只清理目标任务。按用户或 `curio-*` 清理会误伤无关进程 | [作用域与 IPC](../../../../app/backend/src/isolation/platforms/linux/ipc.py)须使用同一任务前缀。参照[并行清理用例](../../../../app/backend/tests/test_isolated_process.py)和 [WSL2 验证](../../../../docs/技术验证/Harness验收与发布验证方案.md#内置运行器和实例签发) |
| CLI 升级后握手正常，命令增减却导致整款不可用 | 改变选项顺序、显示名和无害字段，再改实际默认项或目标。仅后者应影响当前绑定 | 对照[原生默认选择](../../../../app/backend/src/harness_plugins/agent.py)和[兼容性样本](../../../../app/backend/tests/harness_contract/test_compatibility.py)，从命令全集匹配改为校验必要协议与实际资源 |
| Google 登录和目录通过，选中模型却被拒绝 | 单独核对模型组、明确档位、默认档位和最终 ID。按平面 ID 求交会漏掉分组 | 在 [agy 适配器](../../../../app/backend/src/isolation/antigravity/subscription.py)映射，保留明确停用。[分组复现及实测边界](../../../../docs/docs-for-agents/开发日志/2026-12-22-22-Antigravity订阅.md#agy-分组模型与强度) |
| Google 订阅复检偶发失败，CLI 重试已成功 | 同一授权请求第一次握手失败、随后成功，再注入明确拒绝。区分未完成请求、过期回包和撤权 | [令牌请求跟踪](../../../../app/backend/src/isolation/antigravity/google.py)按尝试核对。多阶段检查按需声明 `oauth_check_seconds`，不统一拉长所有插件等待时间。[复用修复记录](../../../../docs/docs-for-agents/开发日志/2026-12-22-22-Antigravity订阅.md#本机-google-订阅复用修复) |
| OpenCode 的同名强度选项发错参数 | 对比原生选项与备用选项同名、来源缺失和明确冲突三种结果 | 保留[目录中的原生来源](../../../../app/backend/src/isolation/opencode/runtime.py)，按[同名档位用例](../../../../app/backend/tests/test_isolated_authority.py)核对启动配置 |
| Codex 工具续轮偶发资源不足 | 只延迟已完成响应的 HTTP 尾部或连接关闭，再与两条真实并发请求比较 | 查[出站交付](../../../../app/backend/src/isolation/egress.py)和[生成名额](../../../../app/backend/src/harness_plugins/activity.py)的释放时点，保留并发保护。[延迟复现](../../../../docs/docs-for-agents/开发日志/2026-12-22-21-生成续轮与连接清理.md) |
| dsh 续轮存在重复请求或误判重放风险 | 用同一问题依次发送合法的新工具结果、重复旧结果、伪造参数和失败回执，记录上游调用次数 | [分派与防重](../../../../app/backend/src/isolation/dsh/dispatch.py)按实际调用历史判定，不能只比较末条或固定保留最近几条。[续轮测试](../../../../app/backend/tests/test_isolated_dsh.py) |
| 如何排除订阅搜索成功导致的附件误判 | 模拟只返回搜索结果，不提供读取通道，再用同一模型分两轮分别成功 | 分开记录[读、搜、同轮组合](../../../../app/backend/src/isolation/turn.py)。[订阅模拟记录](../../../../docs/技术验证/Antigravity接入验证.md#账号版-google-订阅)只证明对应环境，不能推断所有账号的 MCP 能力 |

补充案例时记录最小触发条件、受影响的协议或版本、修复位置和能区分错误实现的验证。仅有推测时将线索留在任务日志。

## 多组件版本排障

**Codex 与 ACP 的案例**。在 `a8c3bf6` 的配对逻辑下，本机和目标 Codex CLI 均为 `0.179.0`，本机 ACP 为 `2.14.1`，目标 ACP 为 `2.17.0`。仅检查 CLI 会误以为检测失败。当时的「本机未找到目标版本」表示没有找到符合要求的完整组合。这里的版本号只用于复现。

1. 从[插件声明](../../../../app/backend/src/harness_plugins/codex/spec.py)和[版本来源](../../../../app/backend/src/harness_plugins/codex/releases.py)列出本次请求的组件。区分重新验收已选组合、查询新版和指定版本，核实省略 ACP 时实际选中的目标。
2. 分别记录各组件的目标版本、Curio 已选版本和本机可发现版本。检查托管副本和手工路径，不能仅凭 PATH 判断 ACP 是否存在。本例用已导入的 ACP 入口文件摘要对照[内置记录](../../../../app/backend/src/account_programs/qualification.py)确认版本。当前适配器在摘要未命中时还会检查 npm 布局、包名与版本，无法识别时保留未知状态。
3. 对照[组件规划](../../../../app/backend/src/account_programs/acceptance_parts.py)。固定 CLI 与 Node 环境，仅将目标 ACP 从本机版换到新版。若只有前者能配对，说明缺的是目标 ACP。两组都不匹配时再查可发现路径、运行时、文件变化及隔离探测结果。只需复验本机时分别检查更新，选择本机版本后点「联合验收」。

[当前实现与复用入口](version-acceptance.md#判读证据)已将版本检测和下载拆到组件级。[WSL2 实测](../../../../docs/技术验证/Harness验收与发布验证方案.md#组件联合验收实测)用本机组合通过，查询到 ACP 新版不会触发下载。单项落在区间内不能证明任意搭配都通过了实测。用「仅配套组件不同」「仅主程序不同」「全部匹配」核对提示、下载范围及最终实测组合。实际支持范围以[验收流程](../../../../docs/产品设计/Harness验收与发布PRD.md#检测与验收)和当前实现为准，证据要求见[版本验收与排障](version-acceptance.md#判读证据)。
