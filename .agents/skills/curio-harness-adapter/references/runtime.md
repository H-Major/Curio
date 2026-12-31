# 问答与终态

先查 [Provider.use_personal_tools](../../../../app/backend/src/workspaces/provider.py) 和 [Driver.generate](../../../../app/backend/src/isolation/driver.py) 的实际选择。v0.4.0 按[调用范围](../../../../docs/系统设计/专题设计/全会话原生执行.md#当前实现与限制)复用原生 ACP。

- 管理员未绑定的可执行正文走 [PersonalConversation](../../../../app/backend/src/development/personal.py)，共用项目插件 prepare 与异步交付，独立准备回答目录和临时登录。项目委托账号、开发轨迹和项目权限不进入普通聊天。
- 体验、标题、摘要及模拟验收走[受管代理](../../../../app/backend/src/acp_proxy/managed.py)。新增插件只有具备系统通道后才声明 demo_system。复用[体验指令](../../../../app/backend/src/harness_plugins/experience.py)，在核对原生历史后补入模型协议并验证续轮。用户消息、回答中的复述均不能证明系统指令生效。
- 用[真实 CLI 与本机合成端点](../../../../app/backend/tests/check_personal_chat.py)核对两类正文。设置临时 HOME、XDG、CODEX_HOME 和插件配置时要覆盖父进程及子进程。仅拦截受管出口不能拦住原生 CLI 直连。验收与真实模型、常用登录分离。
- OpenCode 普通聊天的[检查点](../../../../app/backend/src/harness_plugins/opencode/checkpoint.py)额外绑定配置，使用本轮临时数据目录。自定义提供方通过本机临时票据转发，禁止在 CLI 配置内填入明文密钥后复制数据库或 WAL。核对旧回答分叉与续问的实际外发历史。

以下协议出口检查适用于经 Curio 转发的请求。直接使用本机 CLI 的工具或网络行为需另做实测。

| 阶段 | 有效证据与实现 |
| --- | --- |
| 受理 | `resolve / freeze` 固定本人连接、程序、原生 Agent、模型和权限。启动前 `check_turn`，配置后再核对实际选项。历史上下文沿用[分支管理](../../../../docs/系统设计/专题设计/Harness兼容性与运行限制.md#原生上下文与分支)，重连只接续原任务 |
| 上游请求 | 为实际选定推理设置 `Forward(generation=True)`，只允许本轮首问和合法工具续轮。额度、搜索、标题与正文分开识别。未收到首字也可能已计费，交付后不自动重发 |
| 流事件 | 用 `turn.delta` 逐段交付正文。供应方会修正累计文本时检查 `features.replace_text` 与 `turn.replace`，参考 [dsh](../../../../app/backend/src/isolation/dsh/__init__.py)。独立映射用量、活动、工具和推理事件。不得将诊断、思考或错误文本当作回答 |
| 进度 | 复用 [activity](../../../../app/backend/src/harness_plugins/activity.py) 和 [StreamProgress](../../../../app/backend/src/isolation/stream_progress.py)。以有效增量、工具与依赖进度更新时间。心跳、空包、过期事件不能续期。特殊包装在协议层解析，参考 [Subscription.observe](../../../../app/backend/src/isolation/antigravity/subscription.py) |
| 完成 | ACP 由 [prompt_reason / finish_reason](../../../../app/backend/src/harness_plugins/protocol.py) 核对最终答复，公共 `Answer.check` 再核对非空正文与生成错误。仅文件回答允许暂存成品进入[最终核验](tools.md#回答输出文件)，至少一个合格成品才可提交。区分截断、拒绝、撤销和未知终态。流结束、退出码 0、非空 CLI 文本均不足以独立证明完成 |
| 收尾 | 区分单次推理结束、HTTP 连接关闭与整轮任务结束。前一请求已合法结束时允许工具续轮，仍拒绝并发生成和重放。清理沿用 `Process.close`。唯一任务终态交给调度器 |

普通聊天中，插件在 prepare 阶段通过 Launch.chat_mode 声明 [ChatMode](../../../../app/backend/src/harness_plugins/agent.py) 的目录值和期望值。按[模式契约](../../../../docs/系统设计/专题设计/Harness兼容性与运行限制.md#公共契约)区分权限预设与工作模式。无差异时保留严格指纹校验。

## SDK 异步受理

先查原生协议中 `prompt` 返回的是消息受理还是整轮终态。前者按[异步问答与终态](../../../../docs/系统设计/专题设计/ACP协议代理.md#异步问答与终态)实现。记录脱敏事件顺序，核对回执前的更新、片段后的完整消息、交互、同轮空闲原因及错误。用[一次真实问答](../../../../docs/技术验证/WorkBuddy桌面接入验证.md#一次真实问答)区分会话累计量和单请求成本，另用受控样本覆盖取消与断开。

## 运行中引导

跨会话交流的[收件任务](../../../../app/backend/src/session_messaging/dispatch.py)复用同一引导窗口。复现“重启后有来信却不唤醒”时，关闭所有网页请求再测。只有设备提交时才有的容量记录会在空闲后释放，后台调度需要独立的 `Capacity.message`，不能跳过存储上限。核对[重启与去重用例](../../../../app/backend/tests/test_session_messaging.py)。

[AC-48 实施设计](../../../../docs/系统设计/专题设计/提问排队与引导.md#引导协议) · [四款实测与范围](../../../../docs/技术验证/提问排队与引导验证方案.md#应用接入验证)。[Followups](../../../../app/backend/src/question_queue/service.py) 负责持久队列，[投递入口](../../../../app/backend/src/question_queue/guidance.py)只向当前任务的 [Window](../../../../app/backend/src/acp_proxy/steering.py) 发送一条增量。接入新程序时保留单个正文任务。按握手能力或适配器明确支持的协议选择引导方式，没有可用通道时只开放排队。

- 核对握手**顶层** `_meta.steering.supported` 和具体版本的空闲回执。Codex 与 OpenCode 可共享扩展，接收回执不能单独证明模型读到了消息。OpenCode 开发项目要核对[当前原生会话的新用户输入和后续回答](../../../../app/backend/src/harness_plugins/opencode/delivery.py)。受管出口只有精确匹配待投递的文本及图片才消费一次。
- agy 遵循 [Google ACP 引导约定](https://antigravity.google/docs/ide/extensions/acp/#work-with-the-agent)。[受管调用](../../../../app/backend/src/antigravity_cli/client.py)和[开发启动计划](../../../../app/backend/src/harness_plugins/antigravity/development.py)均设置 `steer_with_prompt=True`，不依赖版本号或 `_meta.steering`。同会话原请求提前 `end_turn` 时，继续等待后继请求和晚到正文。变更时核对[两条路径的跨版本用例](../../../../app/backend/tests/test_async_delivery.py)。
- dsh 遇到并发 prompt 的 -32602 时，核实是否只有单请求 ACP，另查[根会话插件](../../../../app/backend/src/harness_plugins/dsh/steering.mjs)的同轮认领和消息 ID。
- 用受控模型端暂缓第一条响应再投递第二条，分开统计正文、标题、工具和摘要。核对真正外发的输入、最终回执与不确定时的去重。受管路径另查[增量外发和文件](../../../../docs/系统设计/专题设计/提问排队与引导.md#文件与外发)。禁止因引导而放开任意续轮，不能把临时插件或裸 CLI 验证写成应用已支持。

## 开发项目异步交付

在插件 prepare 中按需设置 `plan.delivery`，每次运行新建 [Delivery](../../../../app/backend/src/harness_plugins/delivery.py)。`observe` 只处理当前会话实时事件，按原生标识登记和去重。优先事件，必要时覆盖 `wait` 做受限的原生核对。只读复查不续期，不能补发 prompt。新接入同时检查自动续答、提前返回、独立守护任务、退出码与晚到成品。执行回收见 [Conversation.deliver](../../../../app/backend/src/development/acp.py) 和 [NH-11](../../../../docs/系统设计/专题设计/全会话原生执行.md#异步交付)。

## 对话分支原生 Fork

[切换 Harness 自动分支（AC-44 已接入）](../../../../docs/系统设计/专题设计/切换Harness自动分支.md)沿用跨工具本地重建。排查时分别核对来源版本、实际传给模型的历史与[界面连续阅读范围](../../../../docs/产品设计/切换Harness自动分支PRD.md#3-连续阅读)。看到切换前的原文不能证明复用了原生会话。手动分支也能使用另一款工具。按 [source.origin 与 switch-history](../../../../docs/系统设计/接口设计.md#切换-harness-自动分支) 核对自动来源，用[离线父工具与跨层分页用例](../../../../app/backend/tests/test_branch_sync.py)区分回执复用、手动草稿隔离和历史截止点。

沿[分支准备流程](../../../../docs/系统设计/专题设计/上下文管理.md#原生-fork-与本地重建)区分原生 ACP 转发、代理补齐及 Curio 重建。[OpenCode 2.5.1 示例](../../../../docs/系统设计/专题设计/ACP协议代理.md#opencode-示例)中的 `before` 是第一条应排除的消息。须在实际版本核对边界、原生存储可见性和子会话能否重新交给 ACP。核对[验收场景](../../../../docs/产品设计/分支原生ForkPRD.md#4-验收场景)时，用已有 A3 的会话从 A2 分出，检查实际派生请求、子会话收到的历史和新增首问。仅见握手声明、运行环境的 `fork()` 或模型答对都不足以证明按回答版本派生。子 Agent 分派另按[分派与服务器资源](../../../../docs/系统设计/专题设计/Agent原生能力与沙箱边界.md#5-分派与服务器资源)处理。

- [位置核对](../../../../app/backend/src/acp_proxy/history.py)以成功版本为键，比对完整问答与合法工具结果。声明 `clientCapabilities.session.cursors` 后，核对当前回答后的游标或第一条排除问题前的游标，同时要求位置声明 `fork`。不能自己生成游标。复制后必须重载并复核，不能依赖原生消息 ID 保持不变。
- [受管 OpenCode](../../../../app/backend/src/isolation/opencode/history.py)使用所选回答的独立检查点。先离线派生，再检查[实际外发的历史](../../../../app/backend/src/isolation/opencode/transcript.py)。用[OpenCode 工作台用例](../../../../app/backend/tests/check_account_opencode.py)或 [Windows 实包用例](../../../../app/backend/tests/check_windows_native.py)的 `test_opencode_checkpoint_and_fork` 核对两次父问答和一次从旧回答派生，模型服务收到的非系统消息数应分别为 1、3、3。开发项目使用[正式接口](../../../../app/backend/src/harness_plugins/opencode/fork.py)时另验当前授权实例、第一条排除消息和 ACP 接手。
- 仅在确定新问题没有交付时由 [Scheduler](../../../../app/backend/src/scheduler.py) 捕获 `CannotResume` 并重新组装一次。创建回执丢失、取消和已交付后断线都不能套用此路径。详见[受控上游记录](../../../../docs/docs-for-agents/开发日志/2026-12-24-16-分支原生Fork需求.md#实施与验证)。

核对 [AP-08～11](../../../../docs/产品设计/ACP协议代理PRD.md#4-验收场景) 时按来源和当前权限判断工具结果，不按界面展示判断。升级后重新核对内部接口。区分普通问答私有状态与[管理员开发项目的共用历史](../../../../docs/系统设计/专题设计/ACP协议代理.md#管理员开发项目的共用历史)，验证删除后关联失效且原生共用记录未被联动删除。

## 复现顺序

先让真实程序连受控上游返回一段短文。再按故障注入分片、延迟响应尾部、工具回传、截断或取消，核对外发次数、回调顺序、前端正文与最终存储。若上游已经拒绝却看到“回答成功”，检查推理请求归类、错误被 CLI 包装的位置和 [Answer](../../../../app/backend/src/harness_plugins/protocol.py) 的投递条件。不要通过自动重试、放宽完成条件或全局增加时限修复。
