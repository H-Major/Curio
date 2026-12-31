# Harness 统一原生执行开发清单

AC-58 · **首版接入，分项验收中** · [重构设计](../系统设计/专题设计/Harness统一原生执行与对话时间线.md) · [公共协议](../系统设计/专题设计/Harness公共事件协议.md) · [状态机](../系统设计/专题设计/Harness执行生命周期状态机.md) · [数据库](../系统设计/专题设计/Harness时间线数据库与迁移.md) · [HT-01～20](../技术验证/Harness统一原生执行与对话时间线验证方案.md#验收矩阵)

每行是一项可独立评审的工作。依赖列只列直接前置。☑ 表示已有实现和相应范围的检查，◐ 表示已接入但仍有实现或验收缺口。用户已取消旧客户端兼容要求，按[同一实施记录](开发日志/2026-12-31-77-统一原生执行与对话时间线.md#原生执行与时间线实施)同步切换前后端和中转协议。旧数据、原生程序的不同版本仍按[备份与回退](../系统设计/专题设计/Harness时间线数据库与迁移.md#迁移备份与回退)及[分项证据](../技术验证/Harness统一原生执行与对话时间线验证方案.md#逐款验收记录)追踪。

### 已知缺口

- P0～P1　完整权限只作用于所有者生成。五款插件和四种调用目的共 20 种授权组合已通过单测。验证了自动命名与主回答的独立归属、OpenCode 同连接分支摘要和轮内压缩的成功交付。跨连接多批压缩、复杂表单、断电和常驻进程回收仍需更多实机证据。Curio 终端单独托管，原生进程按次释放。
- P2　[WSL2 真实模型补验](../技术验证/Harness统一原生执行与对话时间线验证方案.md#真实模型与断线补验)覆盖 Codex 两种协议、OpenCode、Antigravity 和 DSH 的工具调用与完成态。Codex App Server 另验证项目目录、读图及独立终端停止。OpenCode 个人连接的纯文本精确分叉和思考模式的本地回退已[实测](../技术验证/Harness统一原生执行与对话时间线验证方案.md#分支与压缩修复复验)。完整子会话、其他 Harness 的真实模型分叉与长作业仍有缺口。
- P3～P4　已接入桌面和移动端共用视图。过程图支持图片块及工作区、授权输入与交付目录中的可验证文件。屏幕外迟到大图、跨机高延迟、多端同时操作和实机发布包仍需核对。自动工作目录在首轮执行时创建，随分支同步返回。退役目录暂留原机，过程图和附件引用有独立回收机制。
- P5　已补两端独立浏览器会话的离线与 WSS 重连、回环中转、迁移与图片恢复。发布前继续核对实体多机、公网及原生平台。WorkBuddy 实机按用户决定跳过。

路径从仓库根起算。B 指 [app/backend/src](../../app/backend/src/)，F 指 [app/frontend/src](../../app/frontend/src/)，BT 指 [app/backend/tests](../../app/backend/tests/)，FT 指 [app/frontend/tests](../../app/frontend/tests/)。`B/timeline/` 及未存在的文件是建议新增位置。相同行中逗号后的文件沿用此前的目录。下表的通过条件用于划定交付范围，日常按[选测规则](../../AGENTS.md#按改动验证)执行。

## P0 统一入口

| 任务 | 依赖 | 修改入口 | 完成标准 |
| --- | --- | --- | --- |
| ☑ P0-01 固化回放 | 无 | BT/test_async_delivery.py、BT/test_development_trace.py、BT/test_workbuddy_code_cn.py | [五组基线序列](../技术验证/Harness统一原生执行与对话时间线验证方案.md#基线回放)能离线输入。另有 SDK 先通知后受理和完整消息修正样本。记录原始观察，不把错误表现固化为目标 |
| ☑ P0-02 分开用途与权限 | 无 | B/workspaces/tasks.py、provider.py，B/isolation/turn.py | 声明 answer、title、summary、compression，各自冻结身份、目标和工作区，不因用途或是否绑定项目改变所有者原生权限。旧票据可读。HT-02 |
| ☑ P0-03 工作区解析 | P0-02 | B/development/bindings.py、host.py，B/answer_files.py | 以分支和目录来源解析稳定工作区。同一隐式项目的两个新聊目录不同，指定目录身份变化时不误投。先以可替换仓储验证，不提前迁移用户数据。HT-01 |
| ◐ P0-04 插件启动契约 | P0-02 | B/harness_plugins/contracts.py、registry.py，B/development/provider.py | 插件可提供启动、事件、核实、交互、取消与关闭。用陌生插件验证默认 ACP 路径，无需新增品牌分支。HT-20 |
| ☑ P0-05 原生权限处理 | P0-04 | B/harness_plugins/permissions.py、agent.py，B/development/acp.py | 明确启动授权、握手回读、逐次批准和实际受限。表单不会自动代填，永久许可不按一次许可处理。HT-03 |
| ☑ P0-06 共同调用入口 | P0-03, P0-05 | B/workspaces/provider.py，B/development/provider.py、personal.py，B/isolation/driver.py | 抽取一次调用固定一个适配器的执行入口，按注入的工作区启动。旧入口仍可使用，管理操作和连接核验未改变。HT-01、02 |
| ☑ P0-07 命名调用 | P0-06 | B/titles.py，B/scheduler.py 的 name_branch，B/workspaces/tasks.py | 命名使用独立执行与完整原生工具权限。失败使用原标题，用户已改名不覆盖，无递归命名。HT-02 |
| ◐ P0-08 两类摘要 | P0-06 | B/providers.py、context.py，B/scheduler.py 的 prepare 和 _prompt | 分支摘要、轮内压缩共用新入口，批次归属明确，无同槽互等和重复提交。失败保留输入。HT-02 |
| ☑ P0-09 修复无期限等待 | P0-01 | B/harness_plugins/activity.py，B/development/acp.py、sessions.py | 只有具备独立期限的等待可暂停父级。无变化事件不续时，异常退出释放等待计数。用受控时钟覆盖到期边界。HT-06 |

## P1 状态与事件

| 任务 | 依赖 | 修改入口 | 完成标准 |
| --- | --- | --- | --- |
| ☑ P1-01 内容块类型 | P0-04 | B/timeline/contracts.py、B/contracts.py，F/types/ws.ts、api.ts | 两端可解码协议示例，拒绝非法枚举、溢出游标和不完整终态。原 WS 类型保持可用。HT-04 |
| ☑ P1-02 个人库增量迁移 | P1-01 | app/backend/migrations/versions/，B/owned_library.py、B/workspaces/upgrade.py | 八表及索引一次迁移。空库和 0021 库可打开，旧队列、邮件和颜色校验正确，迁移前后稳定投影一致。未开启新写入。HT-20 |
| ☑ P1-03 位置与修订 | P1-01, P0-01 | B/timeline/reducer.py，B/development/trace.py | 追加、修正、撤回与匿名段正确，工具按原位置修订，子会话隔离，重复事件不累计。HT-04、09 |
| ☑ P1-04 执行头与批次 | P1-02, P1-03 | B/timeline/store.py，B/scheduler.py 的 flush_ticket，B/branch_sync.py | 工作区和执行归属持久化。正文、旧 seq、块与水位同事务提交，超限批次回退快照。写冲突无半条记录。HT-04、19 |
| ◐ P1-05 前台状态机 | P0-09, P1-03 | B/timeline/lifecycle.py，B/harness_plugins/delivery.py | 每个阶段有进入、退出及截止条件。等待只在有效进展时续期，纯后台监控不计时。HT-05～07 |
| ◐ P1-06 后台作业 | P1-04, P1-05 | B/timeline/runtime.py，B/development/background.py、sessions.py | 父调用、角色、设备和作业身份可核实。独立停止有回执，不影响下一轮。迟到信息不重开前台。HT-06、09 |
| ☑ P1-07 交互认领 | P0-05, P1-04, P1-05 | B/timeline/interactions.py，B/development/routes.py，B/scheduler.py 的 approve | 同一交互并发只答一次。断线补读能看到未决请求，到期、取消和撤权关闭请求。HT-03 |
| ☑ P1-08 原子收尾 | P1-06, P1-07 | B/commands.py 的 finish、late_cancel、revoke_job、recover，B/scheduler.py，B/answer_files.py | 成品、回答、未读、队列和时间线共享终态事务。停止竞争与崩溃恢复无重复版本。HT-05、07、08 |
| ☑ P1-09 读接口与保留窗口 | P1-04 | B/timeline/routes.py、store.py，B/workspace.py，B/branch_sync.py | 按授权返回执行引用、快照、增量、旧页与详情。裁剪后能从快照继续，不形成逐项请求。HT-09、19 |
| ☑ P1-10 WS 单路发布 | P1-08, P1-09 | B/workspaces/realtime.py，B/contracts.py，BT/test_realtime.py | 写后推送，单连接只消费一种投影。所有者正文只发布一次，无能力协商。超出 16 KiB 或积压可自动补读。HT-19 |
| ◐ P1-11 复用与回收职责拆分 | P1-06, P0-06 | B/development/acp.py 的 connected，B/sessions.py，B/development/host.py | 请求结束可释放前台，仍被依赖的进程保持可控，空闲按期限回收，失去身份不允许新操作。HT-06、08 |
| ◐ P1-12 操作接口 | P1-07, P1-08, P1-09 | B/timeline/routes.py、B/workspace.py、B/route_access.py，F/api/http.ts | 应答、后台停止和辅助任务取消按设备及分支核权。重复操作返回原结果，跨端并发不重复调用，回执不明只查询。HT-03、08 |

## P2 五款插件

以下子任务共用 P1 的类型和生命周期。各插件可分别推进。先交付事件解释和可回放样本，再接入真实权限、核实与关闭流程。不能用另一品牌的用例替代。

| 任务 | 依赖 | 修改入口 | 完成标准 |
| --- | --- | --- | --- |
| ☑ P2-01 Codex 事件 | P1-03, P0-05 | B/harness_plugins/codex/development.py，B/acp_proxy/native.py | ACP 兼容事件归一化。C2 的独立退出回执同步结清计时、步骤与交付。读图、生成图能分别定位。HT-10 |
| ◐ P2-02 Codex 原生通道 | P2-01, P1-11 | B/harness_plugins/codex/，B/isolation/codex/authorization.py | 插件内接入 App Server 请求与结束映射，核实身份、模型和权限，保留单选 ACP 兼容通道。运行中不切换重发。HT-10 |
| ◐ P2-03 Codex 终端核实 | P2-02, P1-08 | B/harness_plugins/codex/，BT/test_async_delivery.py | C1 能区分仍存活、已消失、待审批和不完整清单。覆盖停止竞争、原生分叉和引导。HT-10 |
| ☑ P2-04 OpenCode 分段 | P1-03, P0-05 | B/harness_plugins/opencode/development.py、delivery.py | 2.6.7 与 2.7.0 的消息归属均正确。O1 在完整时清零，缺段时继续核实。HT-11 |
| ◐ P2-05 OpenCode 后台与子会话 | P2-04, P1-08, P1-11 | B/harness_plugins/opencode/api.py、delivery.py，B/opencode/client.py | 只读会话对账、原生许可、shell 与图片作业、子会话及续答按各自标识处理。首次 idle 不误结。HT-11 |
| ☑ P2-06 Antigravity 工具 | P1-03, P0-05 | B/harness_plugins/antigravity/development.py、__init__.py | A1 守护命令不暂停父级，审批回退、计划、命令快照与退出码不重复。HT-12 |
| ◐ P2-07 Antigravity 引导 | P2-06, P1-08, P1-11 | B/antigravity_cli/client.py，B/acp_proxy/steering.py | 多请求按实际归属结算。旧请求提前结束后仍可收齐后继正文、子任务和表单。HT-12 |
| ☑ P2-08 DSH 消息 | P1-03, P0-05 | B/dsh_cli/client.py、bridge.mjs，B/harness_plugins/dsh/development.py | 整包与预览合并、撤回、同 ID 分通道及读图正确，补丁提案不计入已修改。HT-13 |
| ☑ P2-09 DSH 作业 | P2-08, P1-08, P1-11 | B/harness_plugins/dsh/delivery.mjs、steering.mjs、development.py | D1 成功清提示。Cordis 乱序、重复、失败和取消可核实。权限不残留到后续调用。HT-13 |
| ◐ P2-10 WorkBuddy SDK 桥 | P1-03, P0-05 | B/harness_plugins/workbuddy_code_cn/bridge.mjs、spec.py、desktop.py | 标识实际 SDK 和产品，识别原生权限选项，转发可用的工具、图片、表单、终端与子任务事实。未证实的 CLI 选项不套用。HT-14 |
| ◐ P2-11 WorkBuddy 运行 | P2-10, P1-08, P1-11 | B/isolation/workbuddy_code_cn/__init__.py，BT/test_workbuddy_code_cn.py | 同一根请求关联通知、受理、整包修正、结束与错误。抢先通知、取消后迟到和换号不串用。HT-14 |

## P3 界面与图片

| 任务 | 依赖 | 修改入口 | 完成标准 |
| --- | --- | --- | --- |
| ☑ P3-01 客户端归并 | P1-01 | F/stores/run.ts、timeline.ts，F/engine/timeline.ts，FT/components/timeline.test.ts | 合成的 8、10、10、9、旧代迟到和冲突帧均按契约处理。批次原子应用，展开状态不因修订丢失。HT-04 |
| ◐ P3-02 订阅与恢复 | P3-01, P1-10 | F/api/ws.ts、http.ts，F/stores/branch.ts | 缺片补读、最后一帧丢失、游标过期、窗口恢复、设备切换有独立样本。HT-19 |
| ☑ P3-03 正文与工具交错 | P3-01 | F/components/workspace/MessageBubble.vue，F/engine/markdown.ts、throttledRenderer.ts、textModel.ts | 工具行留在两段正文之间。流式渲染、整段修订、代码围栏、Unicode、引导和划词偏移正确。HT-04、16 |
| ☑ P3-04 步骤与改动文件 | P3-03 | F/components/development/TimelineBlock.vue、TimelineTool.vue、RunDetailsStep.vue、ChangedFiles.vue，F/engine/runDetails.ts | 按连续边界分组，按需取详情。失败和提案不冒充改动，折叠不会阻断进度。HT-09、17 |
| ◐ P3-05 图片落库与回收 | P1-04 | B/timeline/media.py，B/attachments.py、records.py、answer_files.py | 校验字节和文件来源，记录原图、缩略图引用。去重、过期、共享 Blob、读取租约和删除不误删。保留旧库读路径。HT-15、20 |
| ☑ P3-06 图片读取与展示 | P3-05, P3-03, P1-09 | B/timeline/routes.py，F/components/development/TimelineImage.vue，F/components/workspace/MessageBubble.vue | 缩略图保留尺寸、折叠仍可见、原图按需加载，缺图只降级一项。成品下载仍按版本。HT-15 |
| ◐ P3-07 任务与交互 | P3-02, P3-04, P1-12 | F/components/workspace/Composer.vue、ApprovalCard.vue，F/components/development/TerminalPanel.vue，F/stores/run.ts | 主回答、辅助任务和后台作业的计时及停止分开。并发提问可答，工具收起不隐藏卡片。HT-03、05、06 |
| ◐ P3-08 工作区与多端阅读 | P3-06, P3-07 | F/composables/useRightSidebar.ts、useWorktreeViews.ts，F/components/workspace/MessageList.vue、RightSidebar.vue | 自动目录同样提供原生操作。桌面与窄屏共享逻辑，上翻和旧页展开不抢焦点，后台补读不清屏。HT-01、17 |

## P4 复用、迁移和切换

| 任务 | 依赖 | 修改入口 | 完成标准 |
| --- | --- | --- | --- |
| ☑ P4-01 目录版本与派生 | P0-03, P1-04 | B/answer_files.py，B/development/bindings.py，B/commands.py | 自动目录从选中版本恢复，缺件不读错版本，真实项目不回滚。两次并发初始化只得到一个当前工作区。HT-18 |
| ◐ P4-02 会话复用 | P4-01, P1-11 | B/acp_proxy/history.py、native.py，B/sessions.py，B/workspaces/tasks.py | 目录、连接、程序、权限、历史位置和代次一致才复用。已投递后无重放，跨 Harness 不借用原会话。HT-08、18 |
| ◐ P4-03 恢复与撤权 | P1-08, P4-02 | B/workspaces/registry.py、tasks.py，B/commands.py，B/timeline/runtime.py | 已受理停止优先，崩溃后检查点一致。旧许可不恢复，旧进程未经核实不接管，旧设备回包不能改新状态。HT-08、19 |
| ◐ P4-04 备份与导出 | P1-02, P3-05, P4-03 | B/owned_library.py、owned_backups.py、maintenance.py、project_export.py，B/site_recovery/ | 新旧备份可校验，恢复换代且无执行副作用。共享图片引用完整，项目导出无新增过程资源或工作区私有数据。HT-20 |
| ☑ P4-05 旧回答读取与接口切换 | P3-02, P3-04, P4-01 | B/records.py、branch_sync.py，B/development/routes.py，F/stores/branch.ts | 仅有旧摘要时照常可读。新任务只用执行时间线，移除旧详情请求，不猜测历史顺序。HT-19、20 |
| ◐ P4-06 统一受理与切换 | P0-07, P0-08, P2-03, P2-05, P2-07, P2-09, P2-11, P3-08, P4-04, P4-05 | B/scheduler.py、B/workspaces/provider.py、tasks.py，F/stores/settings.ts | 在受理时按已验证组合选择原生入口，既有任务不换路。五款均可进入同一主流程。验证切换与回退期间没有双发，权限切换只作用于新任务。HT-01～03、20 |

## P5 分项验收

P5-01～05 分别产生一份可复查的插件证据，可在 P4-06 切换候选版本后并行进行。五款通过再执行 P5-07，继续核对程序级回退和独立授权路径。验收提交以新增的最小回归样本或证据为单位，不作空提交。以下「记录」均指[逐款验收记录](../技术验证/Harness统一原生执行与对话时间线验证方案.md#逐款验收记录)。

| 任务 | 依赖 | 修改入口 | 完成标准 |
| --- | --- | --- | --- |
| ◐ P5-01 Codex 验收 | P4-06 | BT/test_async_delivery.py、BT/test_acp_proxy.py、记录 | HT-10 有真实程序版本、正常与缺回执、两类目录、权限回读和后台命令证据。按实际协议分列 |
| ◐ P5-02 OpenCode 验收 | P4-06 | BT/test_async_delivery.py、BT/test_development_trace.py、记录 | HT-11 区分不同分段格式、作业 ID 与后续消息。成功、失败、延迟交付和停止各有结论 |
| ◐ P5-03 Antigravity 验收 | P4-06 | BT/test_async_delivery.py、BT/test_development_trace.py、记录 | HT-12 保留引导先后、表单结果、守护程序和普通命令的分项时序 |
| ◐ P5-04 DSH 验收 | P4-06 | BT/test_dsh.py、BT/test_async_delivery.py、记录 | HT-13 记录 Cordis 与 ACP 同轮顺序、预览修正和作业结果，成功不遗留等待提示 |
| ◐ P5-05 WorkBuddy Code CN 验收 | P4-06 | BT/test_workbuddy_code_cn.py、记录 | HT-14 区分同包 SDK 真实能力与模拟项。受理、权限、正文修正、图片事件、取消及终态均有结论，未验证项不报通过 |
| ◐ P5-06 多端与历史验收 | P4-06 | FT/components/answerBranches.test.ts、developmentLoading.test.ts，FT/stores/branchSync.test.ts，BT/test_owned_library.py、test_backup_v2.py | HT-15～20 分开记录浏览器、手机、弱网、换机和恢复结果，验证图片及历史任务不能越权 |
| ◐ P5-07 核验统一分派 | P5-01, P5-02, P5-03, P5-04, P5-05, P5-06 | B/development/personal.py，B/isolation/driver.py，B/acp_proxy/managed.py，B/workspaces/provider.py | 复核已移除的所有者权限分流，保留身份、管理、程序验证和历史数据读取。陌生插件接入无需编辑通用界面。HT-20 |
| ◐ P5-08 汇总与发布依据 | P5-07 | [验收矩阵](../技术验证/Harness统一原生执行与对话时间线验证方案.md#验收矩阵)、[状态索引](../技术验证/验证状态索引.md)、[开发计划](开发计划.md#统一原生执行与对话时间线) | 核对 HT-01～20。每款分列合成回放、真实程序配受控上游、真实模型、平台与未验证项。记录剩余风险、可回退版本及恢复依据 |

### 接续规则

先按依赖选择一项。完成一个条目后，记录对应提交、变更文件、验证范围及未通过原因。接口实现与文档不一致时在同一变更中修订两端契约。可复用已有验证结果，涉及模型自主决定的结论仍须实际模型证据。切换候选实现与对外发布分别记录，任何未验组合都不能借另一款的结果关闭。
