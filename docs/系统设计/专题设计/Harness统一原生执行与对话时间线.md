# Harness 统一原生执行与对话时间线重构设计

AC-58 · 2026-12-31 · **首版实现与后续验收** · Curio 基线 `a4617cf0` · [产品决定与界面示例](../../产品设计/Harness统一原生执行与对话时间线PRD.md) · [复现与验收](../../技术验证/Harness统一原生执行与对话时间线验证方案.md) · [接续记录](../../docs-for-agents/开发日志/2026-12-31-77-统一原生执行与对话时间线.md)

**目标**　实例所有者点击「新聊天」就能用完整原生工具，阅读文字时看见期间发生的命令、编辑和图片。主回答完成即可继续发送。后台服务有自己的状态和停止入口，不能把回答一直挂在「执行中」。

**决策边界**　[已确认的范围](../../产品设计/Harness统一原生执行与对话时间线PRD.md#已确认的范围)包括全部五款适配、一键新聊独立目录、取消普通聊天与受管问答分流，以及标题和摘要同权。本文的模块名、协议草案、存储布局、保留策略和实施顺序为工程建议。以[实施顺序](#实施顺序)逐步替换，未切换的路径沿用现行契约。

## 四份实施文档

以下文档把概要细化到可独立提交的任务。以 `eac43ede` 为补充设计基线，实施进度与保留限制见下节。字段名、端点、时限和存储参数以相应分册为准。

| 从哪里开始 | 解决的问题 | 关键入口 |
| --- | --- | --- |
| [公共事件协议](Harness公共事件协议.md) | 传什么数据，按什么顺序归并，断线后从哪继续 | [字段类型](Harness公共事件协议.md#批次与类型) · [连续 JSON 示例](Harness公共事件协议.md#连续批次示例) · [乱序与去重](Harness公共事件协议.md#客户端合并算法) |
| [生命周期状态机](Harness执行生命周期状态机.md) | 什么时候结束，哪些任务还要等，谁来回收进程 | [结束裁决](Harness执行生命周期状态机.md#结束裁决) · [期限](Harness执行生命周期状态机.md#等待期限) · [异常恢复](Harness执行生命周期状态机.md#会话回收与异常恢复) |
| [数据库与迁移](Harness时间线数据库与迁移.md) | 如何持久化、读旧回答、还原备份和回收图片 | [八表与索引](Harness时间线数据库与迁移.md#表结构) · [图片存取](Harness时间线数据库与迁移.md#图片存取) · [回退](Harness时间线数据库与迁移.md#迁移备份与回退) |
| [P0～P5 开发清单](../../docs-for-agents/Harness统一原生执行开发清单.md) | 每次提交改哪里、先做什么、怎样算完成 | [公共层](../../docs-for-agents/Harness统一原生执行开发清单.md#p1-状态与事件) · [五款插件](../../docs-for-agents/Harness统一原生执行开发清单.md#p2-五款插件) · [逐项验收](../../docs-for-agents/Harness统一原生执行开发清单.md#p5-分项验收) |

## 实施状态

当前分支要求客户端、后端及中转协议清单一起更新。所有者主回答只发送一份正文流，取消时间线能力协商、双路正文和原末尾详情轮询。历史库、原生 ACP 版本和旧客户端是不同的兼容边界。原有对话、成品和摘要保留。

| 环节 | 代码与边界 |
| --- | --- |
| 受理与分派 | [任务票据](../../../app/backend/src/workspaces/tasks.py)固定身份和连接，[执行上下文](../../../app/backend/src/timeline/runtime.py)分配目录、执行及用途。新回答以 Run ID 为执行 ID。辅助调用有独立 ID 和计时，压缩沿用已占用的槽。原生指定模型、委托账号和连接诊断保留各自启动与校验逻辑 |
| 程序 | [连接分派](../../../app/backend/src/workspaces/provider.py)选择插件的原生 ACP 或 SDK。Codex 已核对的 0.180.0 账号通道使用 [App Server](../../../app/backend/src/harness_plugins/codex/server.py)。其他组合保留配对 ACP，绝不在已投递后换路。WorkBuddy 按实际 SDK 事件接入 |
| 时序 | [归并器](../../../app/backend/src/timeline/reducer.py)固定位置，[写入器](../../../app/backend/src/timeline/store.py)提交正文区间和修订。[接口](../../../app/backend/src/timeline/routes.py)处理补读、应答、原图、停止和取消。仅由 Curio 接管的终端可跨轮独立控制，其他原生进程仍按次回收。未知退出不标为成功。活动工具保留开始状态与首次位置，完成后可以随历史分页 |
| 目录 | 自动工作目录为实例数据根的 `workdirs/<owner_id>/<library_id>/<workspace_id>`，单独放置以允许工程内出现链接和套接字。每次请求的输入副本、交付目录另行分配。恢复从可用的回答版本重建，未经核实的外部工程不随库迁移或清理。退役的自动目录暂保留在原机 |
| 客户端 | [订阅与补读](../../../app/frontend/src/stores/timeline.ts)和[归并](../../../app/frontend/src/engine/timeline.ts)供各端复用。[过程缩略图](../../../app/frontend/src/components/development/TimelineImage.vue)在读请求短时中断后补取当前预览。按 Markdown 安全边界插入[行内块](../../../app/frontend/src/components/development/TimelineBlock.vue)。[辅助操作](../../../app/frontend/src/components/development/AuxiliaryTasks.vue)单独显示 |
| 证据 | [补验](../../技术验证/Harness统一原生执行与对话时间线验证方案.md#真实模型与断线补验)覆盖四款真实模型的工具调用、Codex 原生读图和独立终端、断线恢复及本地中转。后文的未实测场景按验收矩阵追踪 |

## 执行与显示流程

```mermaid
flowchart TD
    Input["一键新聊 · 指定项目 · 引导 · 标题 · 摘要"] --> Schedule["调度器固定身份、目录、用途和调用目标"]
    Schedule --> Runtime["原生会话管理与权限协商"]
    Runtime --> Codex["Codex App Server 或兼容 ACP"]
    Runtime --> ACP["OpenCode · Antigravity · DeepSeek Harness"]
    Runtime --> SDK["WorkBuddy Code CN 桌面 SDK"]
    Codex --> Events["插件输出有归属的统一事件"]
    ACP --> Events
    SDK --> Events
    Events --> Journal["按序写入并更新内容块"]
    Events --> Life["判断前台、交互、交付和后台状态"]
    Life --> Commit["调度器提交一次整轮终态"]
    Commit --> Journal
    Life --> Jobs["继续跟踪独立后台任务"]
    Jobs --> Journal
    Journal --> View["实时增量 · 历史快照 · 按需详情"]
    View --> UI["桌面、平板、手机共用时间线"]
```

**三条不变量**

1. 一次用户提问只产生一份逻辑回答。工具和图片拥有各自位置，不能混入可复制正文、选区偏移或下一轮的纯文本历史。
2. 工具的执行结果、主回答的终态和后台进程的存活各自有证据。只有调度器能提交 Curio 回答。重放、查询、渲染和进程退出都不能单独判定成功。
3. 同一原生事件先在插件中解释一次。交付管理、活动计时和界面使用同一解释。前端、调度器与数据库均无需按品牌枚举分支。

## 当前问题与切入点

以下为改造前的基线。历史实现详见 `251b7643`，现行入口见[实施状态](#实施状态)。

| 基线行为 | 造成的现象 | 需要替换的职责 |
| --- | --- | --- |
| [调度器](../../../app/backend/src/scheduler.py) 用 `run.delta/replace/status` 传正文和状态，[Trace](../../../app/backend/src/development/sessions.py) 另走 HTTP 长轮询 | 两条流无共同展示顺序。`done` 表示记录关闭且本页读到末尾，文件收集和回答事务仍可能未完成 | 正文与操作共用一份有序记录，大输出单独读取 |
| [TraceCollector](../../../app/backend/src/development/trace.py) 按调用更新，`step.seq` 会变化，思考和计划各自汇总，只保留最近 200 步 | 无法从最后一次更新时间恢复首次出现位置，长轮次早期统计也会丢失 | 分离首次位置、内容修订与全轮统计 |
| [MessageBubble](../../../app/frontend/src/components/workspace/MessageBubble.vue) 固定在正文后挂载 [RunDetails](../../../app/frontend/src/components/development/TimelineBlock.vue) | 即使有实时更新也集中在底部。耗时取自后端 `duration_ms`，步骤动画另看 `step.status` | 由同一状态生成时间线、汇总与输入状态 |
| [Conversation.update / receive / deliver](../../../app/backend/src/development/acp.py) 分别维护 `active`、`delivery.pending` 和 trace | 有命令漏报结束时，可能暂停空闲计时或在 `end_turn` 后继续等。记录关闭也可能残留旋转步骤 | 插件报告事实，公共层按依赖决定等待和收尾 |
| [个人聊天](../../../app/backend/src/development/personal.py) 不传项目 trace，[受管转发](../../../app/backend/src/acp_proxy/managed.py) 只转发部分事件，[SDK 桥](../../../app/backend/src/harness_plugins/workbuddy_code_cn/bridge.mjs) 主动限制工具 | 同一 Harness 在不同入口显示和权限不同 | 所有生成任务走同一原生执行入口，保留独立身份验证与管理操作 |
| [工具内容解析](../../../app/backend/src/development/trace.py) 提取文本和 Diff，[回答文件](../../../app/backend/src/answer_files.py) 主要在结束时收集 | 工具看过的图、截图和中途生成图没有可用的过程引用 | 收到可信图片事件时即保存或引用，交付清单仍在最终核验后发布 |

这些是源码和[合成回放](../../技术验证/Harness统一原生执行与对话时间线验证方案.md#基线回放)揭示的故障路径。缺少用户现场事件序列，不能将某一个样本认定为该次卡顿的唯一原因。

## ORCA 方案取舍

对照 [stablyai/orca 固定提交](https://github.com/stablyai/orca/tree/77e0b32125d0b4b7bcf8f26bc143f91ed29987da)。以下链接均固定到该次调查的源码。沿用 Curio 的 Python、Vue、个人库和授权体系，按行为复用设计。

| ORCA 实现 | Curio 采用方式 |
| --- | --- |
| [启动权限与握手](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/launch/acp-launch-permission-modes.ts)、[ACP 方言](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/acp-dialects/acp-dialect.ts) | 将设置、映射、原生证据分开。统一约定权限、文本更新、任务回执和交互能力，允许专用传输 |
| [公共事件](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/native-chat/agent-session-timeline/provider-timeline-event.ts)、[Journal 条目](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/shared/agent-session/journal/agent-session-journal-types.ts#L339-L400) | 有序写入，按稳定 ID 修订。保留所属轮次、生产者和父调用。Curio 另外维护回答版本、正文位置和分支锚点 |
| [前台与后台状态](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/shared/agent-status/lifecycle/agent-lead-status-fold.ts#L44-L100)、[回收前核实](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/session/acp-child-relay-open-work.ts) | 仅后台监控时停止累计回答时间，允许新输入。进程能否回收另判。Curio 额外等待确属本轮的成品和续答 |
| [自动唤醒](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/timeline/acp-agent-turns.ts)、[静默结束推断](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/journal/acp-agent-turn-quiet.ts) | 记录后续工作的来源。ORCA 的静默规则用于 Agent 自发轮次，不能移植为用户提问成功条件 |
| [相邻步骤分组](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/shared/native-chat/transcript/folding/native-chat-work-run.ts)、[折叠时保留图片](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/renderer/src/components/native-chat/tools/runs/NativeChatToolRun.tsx#L294-L302) | 分组只改变展示，保留原位置。工具收起后仍显示图片。Curio 默认保留各段正文之间的摘要 |
| [命名路径](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/shared/source-control/ai/generation/chat-agent-naming-path.ts)、[无工具调用](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/session/acp-tool-free-run.ts) | ORCA 会跳过部分命名或限制特定文本任务。Curio 按已确认需求给标题和摘要同等原生工具权限，另行追踪其操作和输出 |

## 统一执行入口

### 调度与原生会话

沿用 [ACP 代理的上下层边界](ACP协议代理.md#统一入口)。上层保留统一客户端和受约束的调用契约。下层可选 ACP、App Server 或 SDK。一次请求选定一个写入通道。运行中只能对原目标做核实，禁止在结果不明时切换通道、连接或重新发送。

| 迁移入口 | 建议职责 |
| --- | --- |
| [TaskAuthority](../../../app/backend/src/workspaces/tasks.py)、[Provider](../../../app/backend/src/workspaces/provider.py) | 将用途、执行权限、目录来源拆开。冻结设备、库代次、执行身份、目录身份、连接与计费目标、程序、模型、强度、联网选择和实际允许的资源。保留撤权、程序核验、容量与排队 |
| [Developer](../../../app/backend/src/development/provider.py)、[PersonalConversation](../../../app/backend/src/development/personal.py)、[Driver.generate](../../../app/backend/src/isolation/driver.py) | 提取共用启动、工作文件、原生会话和事件接收逻辑。移除所有者生成路径的 `personal/managed/development` 权限分派。未完成迁移的插件保留原入口到该插件切换为止 |
| [插件注册](../../../app/backend/src/harness_plugins/contracts.py)、[Launch](../../../app/backend/src/development/provider.py)、[Delivery](../../../app/backend/src/harness_plugins/delivery.py) | 每次调用创建独立适配状态，提供启动计划、事件归一化、查询未决任务、响应交互、取消与关闭。能力来自已核对的实现和握手，无需发送前逐项试探 |
| [管理调用](../../../app/backend/src/acp_proxy/managed.py)、[原生代理](../../../app/backend/src/acp_proxy/native.py) | 账号检查、登录、模型目录、续签、用量、程序验证仍使用专用操作。保留已有环境清理、连接路由与身份核对。这些服务独立于问答权限 |

权限在启动时请求，在握手、会话配置和恢复时核对。区分原生完全访问、逐次批准和实际受限。不能把自动批准等同于工具已执行，不能仅凭无弹窗宣称完整权限。普通许可在归属有效且语义明确时自动处理，优先本次允许。表单、追问、登录和持久授权保持各自语义。核实失败只影响相关能力，明确的身份、目标或授权冲突停止对应调用。保留[当前模型和资源契约](Harness兼容性与运行限制.md#公共契约)。

会话复用键至少覆盖设备、库代次、原生身份、程序与适配器、连接、工作目录身份、权限与历史位置。复用前核对当前身份和版本边界。工具权限、临时输入、模型与目标仍逐次绑定。只在原请求确定未发送时允许按既有规则重建。旧会话残留权限或配置不可核实时，不能默默接管。模型目录继续缓存优先，权限与终态核实不增加首问模型探测。

### 目录与分支

1. 用稳定的工作区 ID 绑定实际目录。在目标设备首次使用时为没有指定目录的新聊创建独立持久目录。独立聊天可能共用隐式项目，不能仅按 `project_id` 分配目录。新建失败保留输入，禁止改用进程当前目录。明确绑定的项目继续使用已核实的真实路径。
2. 自动目录按分支维护活动副本，续问复用。成功提交时将属于该工作区的可版本化文件保存为回答版本清单，沿用[回答文件](../../../app/backend/src/answer_files.py)的文件校验、内容复用、限额和缺件提示。排除临时登录、运行时目录、外部链接目标和无关缓存。后台任务继续改动磁盘时不得覆盖既有快照。
3. 从 A2 派生时用 A2 的快照创建新副本，不能挪用 A3 或静默复制当前磁盘。缺失时保留历史并标明缺件。明确绑定的项目继续共享当前磁盘。两类目录均按[原生位置](ACP协议代理.md#精确-fork-契约)另行核对会话历史。收不到可验证的原生位置时，由 Curio 组装来源及已准备的历史。子会话预开连接后仍须交付完整首问。
4. 将[目录绑定](../../../app/backend/src/development/bindings.py)、[文件与终端路由](../../../app/backend/src/development/routes.py)和[右侧栏](../../../app/frontend/src/composables/useRightSidebar.ts)从「当前项目有 development 字段」迁到「本会话可访问的工作区」。目录变动不重定向已受理任务。非 Git 目录仍可用文件、运行与终端，无需初始化仓库。

### 同权的标题和摘要

[标题生成](../../../app/backend/src/titles.py)、[摘要提示与分批压缩](../../../app/backend/src/context.py)和 [private_prompt](../../../app/backend/src/workspaces/provider.py)继续区分引用与当前指令。所有者辅助调用可使用获准的原生工具。标题校验只取标题，摘要按实际剩余字节预算要求简化正文，最终校验字节数和授权。[分批与合并](上下文管理.md#按需分批压缩与合并)

- 同权按各任务选定的身份和目标落实。使用关联工作目录，每次有独立调用 ID 和原生会话上下文。命名可与主回答并行，分支摘要可能早于 `run_id`，按 `request_id + purpose + attempt` 关联。分批压缩记录批次。禁止标题再触发标题、摘要再次递归触发原有压缩流程。
- 自动任务的工具行为可能写盘、联网、启动进程并产生费用。按来源显示、可停止，等待输入时呈现独立请求。工具改动按调用归属统计，不把同目录全部 Git 差异算给主回答。取消不会回滚已执行的操作。
- 命名失败保留现有标题，迟到结果不得覆盖用户改名。命名单独排队，主回答不等待命名释放资源。必要摘要失败只终止依赖该摘要的准备步骤，保留原问题、附件和分支位置。轮内压缩复用当前并发预算，避免父任务占槽再等同槽子调用。自动任务不得合并进主回答正文、占用其未读标记或延长其耗时。

## 五款适配方案

**统一接入标准**　每款都验证启动权限、正文顺序、工具结果、图片、交互、取消、续答、收尾和恢复。插件可以组合已有入口。若某一版本只在工具结束时交付输出，先展示状态，收到结果后补全。准确标出上游未提供、Curio 未接入和未实测三种情况。

| Harness 与 Curio 入口 | ORCA 方案与上游证据 | 落地要点 |
| --- | --- | --- |
| [Codex](../../../app/backend/src/harness_plugins/codex/development.py) | [原生权限](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/shared/agent-launch/permissions/codex-permission-policy.ts)、[轮次结束](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/codex/structured/journal/codex-structured-journal-translation-turn-boundaries.ts#L208-L264)、[终端核对](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/codex/structured/background-work/codex-background-terminals.ts#L232-L291) | 优先验证在插件内接 App Server，映射 `item/started`、增量、`item/completed` 和 `turn/completed`。同时核对执行范围与审批，区分 `imageView`、`imageGeneration`、MCP 结果。兼容路径保留 ACP 的 `terminal_output_delta`、`terminal_exit` 和明确状态。有效退出码与冲突信号按同一规则更新步骤、依赖和计时 |
| [OpenCode](../../../app/backend/src/harness_plugins/opencode/development.py) | [启动与逐次许可](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/agent-acp/acp-launch-registry.ts#L116-L145)、[后台命令](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/acp-dialects/opencode-background-shells.ts#L91-L141)、[子会话](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/acp-dialects/opencode-child-sessions.ts) | 保留 ACP 配置及实际 Agent 选择，`build/plan` 属于工作模式。完整权限下处理明确的一次性许可。工具外层 `completed` 可仅表示作业已提交。按 `toolCallId` 连接 `jobID/shellID`，合并同一作业的查询和结束通知。对必需结果复用[限定会话查询](../../../app/backend/src/harness_plugins/opencode/delivery.py)，核对 synthetic、对应续答和后续 idle |
| [Antigravity](../../../app/backend/src/harness_plugins/antigravity/development.py) | [启动和剩余许可](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/antigravity/acp/antigravity-acp-launch-spec.ts#L193-L204)、[后台与引导](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/acp-dialects/antigravity-dialect.ts#L230-L254) | 版本支持时组合启动选项和许可响应。处理 `in_progress → pending → 许可 → in_progress`，相同 args 与 rawInput 只记一次。映射 `update_steps`、表单和子任务。`IsDaemon=true` 不进入前台依赖。普通异步命令保持接收后续事件。并发 prompt 引导时，旧请求提前结束不能截断新回应 |
| [DeepSeek Harness](../../../app/backend/src/harness_plugins/dsh/development.py) | [启动权限和旧会话](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/dsh/dsh-acp-launch-spec.ts#L132-L216)、[完整消息与唤醒](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/acp-dialects/dsh-dialect.ts#L126-L151) | 按本次进程装配权限并核对历史覆盖值，避免改写用户永久设置。保留 [Cordis 作业通知](../../../app/backend/src/harness_plugins/dsh/delivery.mjs)和同轮引导，作业成功、失败、取消均结清相应等待。区分已提交消息与可撤回预览。按实际工具映射 `todo_write`、`apply_patch`、图片及退出结果，解析出的文本提示不能单独证明交付 |
| [WorkBuddy Code CN](../../../app/backend/src/harness_plugins/workbuddy_code_cn/bridge.mjs) | [ORCA CodeBuddy CLI](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/codebuddy/codebuddy-acp-launch-spec.ts#L62-L95) 与 [腾讯 Agent Harness 协议参考](https://cdn.jsdelivr.net/npm/@tencent-ai/agent-harness@0.1.6/docs/acp-v2.md) 的产品入口不同 | 复用 CN 桌面 SDK、产品校验和本机登录。扩展插件声明、启动工厂与桥接，替换只放行附件的工具钩子和一律取消的交互。读取实际 SDK 权限选项，不套用 CLI 的 `fullAccess` 常量。先订阅后提交，按根请求、子请求和会话归属合并分片与整条消息，处理工具、终端、计划和表单。受理不结束回答，核对对应 `idle + stopReason`、业务错误及结果 |

### 最容易误判的边界

- **Codex**　[上游漏报案例](https://github.com/openai/codex/issues/53488)与 [ORCA 修复](https://github.com/stablyai/orca/pull/63639)给出一种复现路径。在同一已授权原生实例读完整后台清单，只核对发起查询时的候选命令。排除仍在等待许可的操作，按线程、调用和进程匹配。缺页、超时、无此能力不等于清单为空。确认进程已消失但缺少退出码时标记结果未确认。Curio 当前[客户端](../../../app/backend/src/acp_proxy/client.py)使用 ACP v1，不能直接发 App Server 方法。若评估 [ACP v2 后台快照](https://github.com/agentclientprotocol/codex-acp/blob/558cc0e297894c536bd3fac80122b25a6bcb5d6e/docs/background-work.md)，区分 `null` 和 `[]`，同时适配受理、前台结束、取消和恢复。保留 macOS 本机订阅的身份路由核对。
- **OpenCode**　[2.6.7](https://github.com/anomalyco/opencode/blob/v2.6.7/packages/cli/src/acp/translate.ts#L323-L338) 与 [2.7.0](https://github.com/anomalyco/opencode/blob/v2.7.0/packages/cli/src/acp/translate.ts#L218-L248) 文本分段 ID 不同。显示保留段 ID，交付核对用原生消息与所属分段映射，按顺序比对各段及完整性。仅在该版本格式与原生记录相符时归并，不能全局截去 ID 后缀。现有引导确认也须按逻辑消息去重。后台命令未获明确结果时参考 [ORCA 的保留与过期](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/timeline/acp-background-task-timeline.ts#L87-L135)，仅在执行主机及对应进程空间内核实已观察到的进程。过期只能得到未确认。
- **Antigravity 与 OpenCode**　支持时协商子会话通知。用根会话、父子关系和发起调用建立映射，不能放宽现有接收条件去接收所有会话。子任务的正文和结束只更新所属卡片。补充信息按[原生表单](https://antigravity.google/docs/ide/extensions/acp/)或原生问题处理。
- **DSH**　[已提交的消息与工具结果](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.3/packages/acp/acp/src/updates.ts#L16-L85)可含图片，思考与正文可共用 `messageId`。消息键必须含内容通道。复用[流式修正](../../../app/backend/src/dsh_cli/client.py)的撤回语义，按尝试和片段序号去重。只移除未提交尝试的文本，保留已发生的操作。
- **WorkBuddy Code CN**　[现有证据](../../技术验证/WorkBuddy桌面接入验证.md#code-cn-接入结果)仅覆盖部分普通问答与模拟场景。SDK 的账号管理方式与 Curio 的受管问答是两个概念。继续让 SDK 使用本人已登录的账号，验证内置版本是否能提供各类原生事件。禁止为取得权限改用同系列其他产品。终端显示流未声明交互能力时只读。

## 轮次、后台任务与进程

### 哪些工作阻塞回答

| 对象 | 谁负责确认 | 结束条件和影响 |
| --- | --- | --- |
| 原生前台请求 | 插件 | 核验当前会话、请求和停止原因。区分已受理、单次模型结束、整轮结束。多次引导可能合成一次用户回答 |
| 本轮必需依赖 | 调度器按插件提供的事实登记 | 例如待续答的作业、必须交付的图片、等待结果的子任务。保留同轮通道，待相关结果与必要续答齐全后收集成品 |
| 独立后台任务 | 执行主机 | 明确守护进程、已交接终端或无续答义务的常驻服务。保存任务 ID 和来源，可单独查看或停止，不占主回答槽 |
| 归属或结果不明 | 插件只读核实，调度器作结 | 查询只覆盖该次候选。不可核实则标明未确认。非必要工作移出前台，必需工作无法确认时保留部分结果，按失败或中断处理 |
| 原生会话及进程 | 会话管理器 | 仍有交互、必要续答或依赖本会话的后台工作时保留。空闲、无剩余工作后才释放。明确停止、撤权、退出时按归属回收 |

### 收尾算法

1. 按原生来源和 ID 接收事件，先排除重复、历史回放与旧代次。新内容、真实进度或状态变化才能刷新对应操作期限。心跳、轮询、重复输出快照与用量更新不续时。按[已有活动规则](Harness兼容性与运行限制.md#按活动判断超时)，仅在所等依赖有独立到期点时暂停父级空闲期限。
2. 收到主请求结束信号后先确认是否还有已接受的引导和必需续答。将每项未决调用分为上表类别。只对未决项发起有限的只读核对。对已有真实进展的长任务继续跟踪，不按固定总时长判成功或强制停止。
3. 收齐必需结果后核验正文和成品。仅有文件时至少一件合格成品才可成功。部分交付沿用 [NH-11](全会话原生执行.md#异步交付) 的成品及警告规则。保留执行失败、用户停止、撤权、截断和结果不明的区别。工具失败若已由模型处理，不直接判整轮失败。
4. 在 [Scheduler._execute](../../../app/backend/src/scheduler.py) 和 [commands.finish](../../../app/backend/src/commands.py) 的终态事务内复核取消和授权，固定回答耗时，关闭残留前台步骤和未答交互，保存摘要与版本，提交唯一终态。已确认的独立任务保留单独记录。未收到结果的步骤不能补绿勾。事务成功后推送终态、释放输入和推进队列。
5. 终态后迟到的退出码只修订对应后台任务或未确认步骤，不追加正文、不改变已提交的回答、不复活旧轮。确需新的自动回应时，依据原生归属及已授权的续答机制单独登记来源。禁止靠新 prompt 补救结果未知的请求。跨会话来信沿用[原有投递与去重](跨会话交流.md#唤醒和引导)。

**计时**　服务端用单调时钟累积前台工作区间。并行步骤按区间并集计算，不相加。排队、所有前台工作都在等用户、仅监控后台时不累计。终态固定 `duration_ms`。客户端可在前台活动期间插值，恢复后按主机快照校正，断连不能无限外推。没有可信结束时间的历史记录不伪造耗时。

**异常等待**　收到可信前台结束信号时立即对账，不等整轮空闲超时。每个未决依赖记录最后有效进度、下次核对时间、截止时间和等待原因。核对不延后截止时间。缺少独立期限就沿用仍在计时的父级期限。到期后若必需结果仍无法确认，用现有 `UNCONFIRMED_COMPLETION` 保留正文并结束本轮。未收到可信前台终态且持续无进度，沿用 `RUN_IDLE_TIMEOUT`。终态后收到旧快照时拒绝状态倒退。

**进程所有权**　将 [Conversation.connected](../../../app/backend/src/development/acp.py) 每轮退出时的无条件回收拆为释放本次请求和关闭原生会话。复用[后台桥](../../../app/backend/src/development/background.py)返回的真实任务 ID。只有明确接管后才作独立任务。若工作依赖原生进程，保留必要的会话与工作目录，绑定关闭和撤权处理，不能为了保活沿用已到期的读取许可、临时密钥或打开新调用权限。失联只核实原记录，无法接回时显示未确认。

## 时间线契约

### 位置与内容

下表为建议的内部事件语义，外部协议只发布经过校验的展示字段。参考 [ACP 的部分更新](https://agentclientprotocol.com/protocol/v1/tool-calls)和 [ORCA 的消息归属](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/timeline/acp-turn-messages.ts#L136-L209)。

| 事件 | 归并规则 |
| --- | --- |
| `turn.started / turn.finished` | 固定调用归属、时间和结论。原生前台结束先进入收尾算法。只有 Curio 已落库的结论才发布 `turn.finished` |
| `text.delta / text.replace / text.closed` | 区分消息、通道、分段与尝试。追加增量，同消息整包校正原段。无 ID 时按本轮生产者、通道和连续区段编号，遇到新工具、交互、引导等显式边界才分段 |
| `tool.started / tool.updated / tool.finished` | 首帧确定位置，同一调用原位修订。缺省字段保留原值，明确替换、清空或增量按对应协议解释。晚到开始帧不能让已结束步骤复活 |
| `plan.updated / agent.updated / background.updated` | 清单按版本替换，子任务按父调用归属。后台任务可跨越轮次，后续通知修订任务自身 |
| `image.available / image.unavailable` | 关联所属正文块或工具及图片序号。异步缩略图回到原槽位，失败可单独降级 |
| `interaction.requested / interaction.resolved / guidance.accepted` | 审批与补充输入按请求 ID 处理，重复回复仅一次生效。引导记录实际接收位置，排队中的草稿不占位 |

建议每个任务使用 `execution_id`，区分 `answer/title/summary/compression`。正文绑定 `run_id` 和计划回答版本，其他执行通过父调用或准备请求关联。原生定位键包含执行代次、会话、轮次、生产者、通道、原生 ID 和必要的分段序号。映射为 Curio 的 `item_id`，仅在执行端保存原生句柄。

- `position` 在首次写入时分配，决定展示位置。`revision` 在该内容块更新时递增。`cursor` 标识本次写入批次，供增量恢复。同批次用索引保序。时间戳仅用于显示和诊断。
- 文字在一份正文中保留原始 Markdown 和 Unicode 码点范围。以稳定段 ID 维护边界，修正前文时重算后续范围。不能仅靠最初字符偏移、文本匹配、最后更新时间或前端到达顺序排列。
- 例子中两个工具并发，B 先完成，A 的图片随后才到。最终顺序仍为「文字甲 → A 及图片 → B → 文字乙」。

| 写入游标 | 事件 | 位置与结果 |
| --- | --- | --- |
| 1 | 文字甲 | 位置 1 |
| 2、3 | A 开始、B 开始 | 位置 2、3 |
| 4 | 文字乙 | 位置 4 |
| 5 | B 完成 | 位置 3，修订 2 |
| 6 | A 返回图片并完成 | 位置 2，修订 2。图片可在原处继续加载 |
| 7 | 回答提交 | 固定本轮耗时，不移动前四项 |

### 实时与恢复

**同一个 WebSocket 订阅。** [身份校验与订阅](../接口设计.md#4-实时协议)沿用现有分支范围，不需要额外协商字段。

1. 支持的客户端接收同一执行的有序变更批次，包含 `execution_id, epoch, from_cursor, to_cursor, changes`。正文、工具、引导、审批和终态都在该投影里。正文相关变更保留原有 `run.seq` 供停止、快照与已显示位置核对。每次只消费一种投影，禁止再拼一次旧正文。
2. 所有者正文只从批次和快照还原。保留 `run.status`、引导和分支事件承担状态和元数据同步。仅工具变化不递增 `run.seq`。
3. 首次加载随当前展示版本携带轻量内容块和一致的正文检查点。重连按 `epoch + cursor` 接续。已应用批次丢弃，缺片先缓冲并只读补齐。记录压缩、代次变化或游标超前时换用同一身份的一致快照。先恢复正文和可操作状态，长详情按需补读。旧分支、旧设备与旧身份的回包不得覆盖当前视图。
4. [运行快照](../../../app/backend/src/scheduler.py)与时间线在同一检查点持久化，不能用旧正文配新游标。崩溃恢复时仅重建已确认内容。终态缺失按原任务核实，无法核实时保留中断结果，禁发第二次问题。终态到达时前端立即停止前台动画，无需等详情读完。
5. 活动对话仅推送变更项，合并短文本增量。命令长输出、Diff、原图和旧版详情通过授权接口按需读取。屏幕外的会话仅更新必要状态。沿用[对话按需读取](对话流量优化.md)与现有弱网恢复，不把业务响应持久缓存到浏览器。

### 持久化与图片

建议在个人库增量迁移中保存以下逻辑记录，表名和索引以实施时迁移链为准。

| 记录 | 关联与恢复 |
| --- | --- |
| 工作区 | 工作区 ID、设备、自动或指定来源、目录身份、分支和文件快照引用。目录绑定的历史版本独立保存 |
| 执行与内容块 | 执行 ID、所属请求或回答、父调用、用途、状态、原生结束依据、已用时和检查点。内容块按 `execution_id + item_id` 唯一，按 `execution_id + position` 分页 |
| 增量批次 | 按执行、代次和游标有序读取。短期保留重连所需变更，合并到快照后可回收，避免逐 token 永久写库 |
| 过程资源 | 关联内容块、图片或详情引用、状态和保留信息。正文和已交付文件复用原版本。分支删除、备份、恢复、导出与容量核算同时核对引用 |

默认持久化轻量顺序、标题、结果、耗时、改动统计与经过核验的预览引用。原始命令输出、完整 Diff 和思考内容继续有界、按需读取，过期保留摘要。活跃项单独跟踪，超过内存上限只淘汰可回读的已结束项。全轮统计独立累积，不能因窗口滚动丢失。禁止持久化原始协议包、鉴权材料、临时凭据及可执行句柄。

**图片处理顺序**

1. 识别标准工具图片、助手图片、明确的读图或生成图结果。参考 [ORCA ACP 图片存储](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/acp/timeline/acp-tool-images.ts)、[Codex 图片映射](https://github.com/stablyai/orca/blob/77e0b32125d0b4b7bcf8f26bc143f91ed29987da/src/main/codex/structured/items/codex-image-item-translation.ts)和 [OpenCode 工具内容](https://github.com/anomalyco/opencode/blob/v2.7.0/packages/cli/src/acp/tool.ts#L100-L156)。输入支持声明不能用来过滤输出图片。
2. 优先复用已授权副本。仅给路径时，在执行设备核实来源、目录身份、文件归属和访问权限，尽早捕获当时版本。正文中的路径或 URL 不触发主机读盘、下载或访问其他设备。不能核实就保留文字说明。
3. 复用[文件读取与校验](../../../app/backend/src/answer_files.py)及[格式识别](../../../app/backend/src/attachments.py)，约束单帧、单图、像素、总量与存储。只渲染校验通过的位图。重复内容复用对象，展示位置独立。缩略图按需加载，网络只传引用和尺寸，点击后通过当前权限取原图。
4. 过程图和成品独立判定。预览失败不使正文失败，不能把一张过程图算作必需成品。失效、过期、已删除和无法读取有局部状态。历史图片不能重新读取可能已变更的同名路径来冒充原图。

### 前端拆分

- [时间线组件](../../../app/frontend/src/components/development/TimelineBlock.vue)按执行和内容块 ID 展示工具、计划、后台任务、表单和过程图。详情按需展开。
- 扩展[引导分段](../../../app/frontend/src/engine/markdown.ts)和[选区模型](../../../app/frontend/src/engine/textModel.ts)。相同位置按事件顺序排列。插入点落在代码围栏、表格、公式等未完成结构内时，先显示活动，待安全块边界确定再就位。工具和交互标为不可选，跨不可选区域沿用原规则。复制和分支仍按同一回答版本。
- 由同一状态驱动输入框、侧栏、未读、步骤动画与计时。按[产品交互](../../产品设计/Harness统一原生执行与对话时间线PRD.md#一轮回答如何展示)处理聚合、图片占位和暂停跟随。窄屏只改变布局与操作方式。

## 升级与回退

- 先增加可选记录和读路径，再在一次受理时固定写入版本。进行中的旧任务沿原实现收尾，断线或版本升级不切换执行器。可用同一组合成事件比较投影，不向模型双发。回退只影响尚未受理的新任务。
- 旧数据保留 `requests.execution_json.development.summary` 与原有成品。旧版缺少内容块时读原摘要，无依据不生成历史顺序。自动目录首次续问时按选中版本初始化，已有真实路径先核实目录身份，不直接修改或删除用户目录。
- 本次确认的完整原生权限适用于所有者切换后的新任务，包含标题和摘要。保留旧手动审批记录供回退和历史核对，旧任务仍按受理时的权限执行。避免把单次许可写入 Harness 的全局配置，其他身份与其他实例的授权不变。
- 备份恢复只接管已验证的自有文件。回退要还原匹配版本的升级前备份，同时更换前后端和中转协议。

## 实施顺序

下表表示职责分组。具体先后按[提交依赖](../../docs-for-agents/Harness统一原生执行开发清单.md)执行。P1 先建兼容表，P4 启用迁移后的用户流程。P4-06 切换候选版本，完成五款插件和多端验收后再做 P5-07，避免过早移除旧入口。

| 阶段 | 改动与退出依据 |
| --- | --- |
| P0　记录基线并统一入口 | 固化五款样本与故障序列。拆分目标、用途和目录，统一启动、权限与交互。优先消除无独立期限的等待。保留历史数据读取。HT-01～03、HT-06 |
| P1　轮次与事件 | 实现时间线、检查点、终态事务和独立后台任务跟踪，接入新旧投影。验证顺序、去重、活动期限与漏回执。HT-04～09 |
| P2　五款插件 | 按上表逐款接入。各自验证原生权限、有效终态、自动续答、引导和回收。受限组合单列，不能以任意一款代表其他四款。HT-10～14 |
| P3　界面与过程图 | 接入交错呈现、图片、Diff、任务计划、交互与子 Agent。验证流式阅读、选区和移动端。HT-15～17 |
| P4　复用与迁移 | 核实原生恢复、工作文件版本、跨机重连、新版多端、备份与撤权，切换候选版本。HT-18～20 |
| P5　分项验收 | 汇总[五款验收表](../../技术验证/Harness统一原生执行与对话时间线验证方案.md#逐款验收记录)，分别标注合成事件、真实程序、真实模型、平台和未验范围。以相应用户流程实际通过为交付依据 |

执行各阶段时同步更新实际生效的[接口](../接口设计.md#4-实时协议)、[数据库](../数据库设计.md#1-存储约定)、[前端](../前端架构设计.md#5-实时同步与余量展示)、[后端](../后端架构设计.md#3-调度及状态)和 [UI 规范](../UI设计规范.md#管理员开发项目)，保留旧版本证据。
