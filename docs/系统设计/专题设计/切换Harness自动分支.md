# 切换 Harness 自动分支实施设计

2026-12-25 · AC-44 · 已接入。[产品规则与 SW-01～11](../../产品设计/切换Harness自动分支PRD.md) · [界面](../UI设计规范.md#切换-harness-分隔线) · [HTTP 契约](../接口设计.md#切换-harness-自动分支) · [来源标记与升级](../数据库设计.md#自动切换来源)。

## 1. 实现边界

[Composer](../../../app/frontend/src/components/workspace/Composer.vue) 对已绑定的输入框开放下一问目标，异工具用 setDraftTarget 保存，发送走 [useHarnessSwitch](../../../app/frontend/src/composables/useHarnessSwitch.ts)。[useSwitchHistory](../../../app/frontend/src/composables/useSwitchHistory.ts) 负责继承区缓存和补页，[SwitchDivider](../../../app/frontend/src/components/workspace/SwitchDivider.vue) 负责显示切换线。[偏好接口](../../../app/backend/src/workspaces/study.py) 只允许无消息根改绑。[commands.admit](../../../app/backend/src/commands.py) 对非 children 的跨工具请求返回 HARNESS_MISMATCH。这两条服务端保护保留。新增入口复用 children 的准备、计费与事务，对所有已注册 Harness 使用同一规则，无需扩展插件或 ACP 协议。

| 判断顺序 | 发送动作 |
| --- | --- |
| 历史视图、无发送权限、当前稿提交未决或停止未定 | 沿用原有禁发规则，不自动发送未提交的草稿 |
| 已绑定分支有活动任务或队列 | [AC-48](提问排队与引导.md#跨工具分支)。主动发送进入队列，出队时按前轮成功版本判断是否派生。下文即时提交时的普通稿冻结和选择来源只用于空闲发送 |
| 首页、手动 child 草稿、确实无消息的根节点 | 各自的已有首问入口。用服务端全局轮数、父关系、任务与受理状态判断，不能用本页长度或空 tip 推断空根 |
| 绑定与目标 ID 相同 | 保存本节点组合，按原路径提交 questions。连接、模型和档位不参与分支判断 |
| ID 不同且本节点有成功末端 | 使用当前普通稿，按自动切换契约提交一次 children。只在手动首问中运行原有的 child 草稿创建与选中流程 |
| ID 不同但没有成功末端 | 不创建请求，保留目标和输入。按产品规则处理首问失败及取消 |

目标 ID 丢失、未授权或配置未完成时保留选择并处理本次缺项，禁止将空值解释为自动选回父节点。重试、重生成、审批、停止独立按原节点和任务处理。

## 2. 草稿与提交

1. **分开两份状态。** [branch Store](../../../app/frontend/src/stores/branch.ts) 保留服务端节点绑定、下次同工具组合。以账号、库、父节点和普通稿实例为范围另存待用组合。改选时复用 newSessionCombo、当前项目和模型目录，异工具组合仅改草稿，切回清空覆盖。生成、选择及切页并发时按所属草稿和选择代次丢弃迟到结果。发送按钮和快捷键共用一个判断入口。
2. **沿用普通稿同步。** [普通稿](../../../app/frontend/src/lib/attachmentHelpers.ts) 的 `target` 表示当前预选，`savedTarget` 表示服务端已确认的组合。[useQuestionDraftSync](../../../app/frontend/src/composables/useQuestionDraftSync.ts) 用 `targetForSave` 统一决定写入与对账的目标。有非空白正文、上传项或星标时同步预选，清空后将已保存的目标三项置空。保存回执和同一空稿的后台重读保留本地预选，主动采用冲突版本时按服务端恢复。添加首个附件时，先确保对应稿件和目标已落库，再按目标能力预留上传。切换不重传已就绪文件，上传中沿用原上传标识，按最终目标复核。切回后须确认清除已同步再发普通问题。
3. **发送瞬间固定来源。** 以发送面板已确认的 branch_id、tree revision、current_tip_version_id、目标选择、篇幅、目录和草稿内容为准。冻结该实例，等已有的保存完成，用确认的草稿版本和文件集合组成请求。保存期间来源或授权变化就停止本次提交，不随新页面、选择或最新回答改写载荷。禁止从 DOM、最后一个气泡、临时回答 ID 或祖先阅读区取锚点。
4. **复用准备流程。** 从 [useChildDrafts](../../../app/frontend/src/composables/useChildDrafts.ts) 提取可共用的请求跟踪、进度、取消与终态处理。自动切换不占用全局手动首问页，也不走普通问题的乐观气泡。路由停留原节点，冻结期间不允许第二次提交。准备成功后以服务端返回的子节点、任务和实际问题版本接入现有订阅、增量同步与流式展示。
5. **导航归属。** 记录发起时的面板、路由访问代次和阅读锚点。只有仍在该访问且属于原面板才自动切入新子节点。按[双栏规则](../../产品设计/切换Harness自动分支PRD.md#3-连续阅读)切换，保留另一节点的数据与任务。早于创建回执到达的 tree.changed 或 WS 事件按 ID 合并，不能按文字相似或轮数猜测成功。清理仅针对已消费的原稿实例，不清后续新稿。

## 3. 服务端处理顺序

| 阶段 | 入口和不变量 |
| --- | --- |
| 请求解析 | 扩展 [contracts](../../../app/backend/src/contracts.py) 的 CreateChildBranchRequest、BranchSourceInfo 及历史页响应。按[接口](../接口设计.md#切换-harness-自动分支)显式区分入口。保留 [study](../../../app/backend/src/workspaces/study.py) 对 PATCH 未传和显式 null 的区分。注册新读取并补 [gateway](../../../app/backend/src/workspaces/gateway.py) 查询白名单、权限与 JSON 压缩范围 |
| 受理与幂等 | [commands.admit](../../../app/backend/src/commands.py) 在当前库先匹配原键与规范化载荷，精确重放可返回已消费草稿的原回执。新请求验证无活动任务、当前树版本、非空末端与 answer 锚点相等、目标不同、可用和已授权。以 [PathView.validate](../../../app/backend/src/records.py) 复核实际路径，保留普通手动分支可从较早回答创建的能力 |
| 草稿与锁 | [drafts](../../../app/backend/src/drafts.py) 的 patch_draft、check_targets、validate_submission_draft 以及 admit 和 commit_child 统一按入口确定草稿类型。自动入口验证同父 question 草稿且无草稿锚点，**提交锚点单独校验**。普通稿验证版本、内容、目标和文件，继承重点须同时属于固定来源的合法集合。写请求及准备锁同事务完成。锁住期间防止并发修改、丢弃、上传、重复消费。手动入口继续校验 child 锚点一致 |
| 预算与执行 | 沿用同一事务内 child_budget 试算并回滚，试算也走相同的草稿、附件与来源校验。按 [PathView.originals](../../../app/backend/src/records.py) 和[上下文设计](上下文管理.md)从正式路径取史。目标与父不同，禁止复用父 Session 或走原生 Fork。[Scheduler.prepare](../../../app/backend/src/scheduler.py) 在写事务外按需摘要，沿用既有任务授权、身份复核、工具、文件及开发目录快照。不能以父工具离线为由阻止独立目标 |
| 提交 | commit_child 重新核对父节点、树版本、当前末端、任务、来源范围、请求仍在准备、草稿锁归属及冻结内容。锁本身会推进草稿版本，不用锁前版本直接比较。事务内保存子节点、带标记的原回答锚点、首问、重点和授权附件、执行快照、任务及结果，校验最终输入，消费普通稿一次。按现有子首问时序记住目标组合，父节点偏好和账号最近根首问不变 |
| 侧栏与故障 | [mark_tree_used](../../../app/backend/src/records.py) 及 [sidebar_activity](../../../app/backend/src/sidebar_activity.py) 不把普通 draft_id 当作手动子草稿行去提升或替换。成功才新增正式行。试算与失败不留下正式记录或通知。取消、准备失败和进程恢复按 preparing_request_id 解锁原稿并推进版本，释放临时资源。ready 后首答失败保留节点与首问 |

**回执丢失。** 复用 [commandRecovery](../../../app/frontend/src/lib/commandRecovery.ts) 与[同键补发条件](远程访问延迟反馈.md)。手动 children 凭父节点和手动首问草稿 ID 恢复，[普通问题](../../../app/frontend/src/composables/useBranchCommands.ts)按节点查找且跳过 children。为自动入口另设按账号、库、父节点可查的标签页记录，在固定的 harness-switch 槽保存操作与原键，和手动草稿、普通提交分开。不能依赖已被消费的稿件或手动草稿 URL 才能找到记录。获得 request_id 后只查原请求。采用[原回执协议](远程访问延迟反馈.md)，只有明确 missing、原页面仍有冻结载荷且目标仍有效，才可在首次提交后 60 秒内原键补发一次。刷新后无原始请求体，仅核实原键及必要的 close_if_missing。若服务端稿件存在准备锁，按所属请求续查。其它页面只同步结果，不抢导航。确认 ready 后校验父子、树、来源标记与任务对应关系。切号、换库或撤权后禁止旧响应落入当前页面。

## 4. 连续阅读的实现

**从锚点限定范围。** 对 [switch-history](../接口设计.md#切换-harness-自动分支) 在同一授权读事务内，从请求节点沿带切换标记的边向上。每次验证同树、直接父子、回答归属、成功状态及仍处于有效路径。由该回答沿前驱取本段问题与回答，抵达父节点首问时再判断父节点的来源标记。普通边在这里停止。对循环、断链、越界游标拒绝返回数据。当前父末端、创建时间、展示中的其它版本均不能代替截止版本。逐级限定版本后再批量读取页内正文和附件元数据，避免按层发 HTTP 或先拼出整树正文。此范围与模型可读取的合法祖先范围分别计算。

**显示拼接。** [MessageList](../../../app/frontend/src/components/workspace/MessageList.vue) 在本节点真实首问前单独渲染已读的继承区与切换线。用节点、问题及回答版本 ID 去重，线以子节点 ID 唯一标识。本节点按实际首问展示，继承段按路径首轮展示，均取服务端 source。若祖先的最初提问失败且未进入有效路径，仍在该段第一轮有效问答前保留分隔线。原文用现有安全 Markdown 和文件组件，继承区限制写操作，回源带原分支及版本定位。保持 [branchSync](../../../app/frontend/src/engine/branchSync.ts) 的总轮数、position、首问、重试判断、历史选择和 active_run 全部只针对本节点。全景图、目录、导出、上下文核算都不消费拼接结果。

**分页与滚动。** 创建时复用本页已确认、版本与当前授权匹配的来源段，仅截到固定回答，不复制父 Store 的草稿、任务或后续更新。已有页有缺口时分段保留，禁止把不相邻的内容接成连续历史。直达先读当前分支 tail，真正首问进入可见区域且不足一屏时最多补一页继承内容，后续由翻页意图触发。跨页以相邻已读 ID 衔接，定位远端位置用 at，回底直接切回当前节点末页。沿用 [useMessagePages](../../../app/frontend/src/composables/useMessagePages.ts) 的方向、去重、偏移补偿和失败就地恢复。阅读位置另带原节点与版本，不能把继承段游标交给本节点 sync。

**过期与撤销。** 页面内按账号、库与访问代次、阅读节点、来源版本、页方向及边界合并读取。响应核验树版本和请求代次。重连或路径变化后按需核实，过期读取静默丢弃，暂时无法确认时保留当前授权内的已读内容。父节点新增消息不会扩展旧范围。删除、归档、撤权、切号或换库清除相关缓存与在途引用。文件点击按原版本重新鉴权。继承页不写入持久缓存，不为祖先自动订阅任务或轮询。

## 5. 实施顺序与出口

| 步骤 | 交付和验证 |
| --- | --- |
| P0 数据与契约 | 先落实[迁移和恢复](../数据库设计.md#自动切换来源)，同步后端 Schema、[前端类型](../../../app/frontend/src/types/api.ts)、[HTTP](../../../app/frontend/src/api/http.ts) 与 [Mock](../../../app/frontend/src/api/mock/mockServer.ts)。新旧库、旧请求、手动边、升级中断、个人及整机恢复按 SW-10 核验 |
| P1 创建与读取 | 先跑通自动入口及历史分页的正反例，再开放 UI。扩展 [Harness](../../../app/backend/tests/test_harness.py)、[路径历史](../../../app/backend/tests/test_branch_history.py)、[按需读取](../../../app/backend/tests/test_branch_sync.py)。覆盖 SW-02、05～08、11 的事务、授权、竞态和范围 |
| P2 草稿与路由 | 扩展 [Composer](../../../app/frontend/tests/components/composer.test.ts)、[普通稿](../../../app/frontend/tests/stores/attachmentsAndDrafts.test.ts)、[手动首问](../../../app/frontend/tests/stores/childDrafts.test.ts) 的差异路径。覆盖 SW-01、03、05、07、08，核对已绑定输入框旧的禁用断言 |
| P3 阅读与验收 | 扩展[滚动](../../../app/frontend/tests/components/messageScroll.test.ts)和[分页](../../../app/frontend/tests/components/branchPaging.test.ts)，核对 SW-02～04、09。用实际浏览器检查桌面单双栏、窄屏、切换中滚动、断线刷新和真实传输。以两种可用 Harness 核实上下文边界，分别记录模拟、真实程序、上游和手机范围 |

每阶段按[仓库选测规则](../../../AGENTS.md)执行。迁移、备份恢复、权限与隔离改动跑对应完整专项，已有用例的相同断言不跨层重复。已完成项目与未验范围见[实施与验证](../../docs-for-agents/开发日志/2026-12-25-18-切换Harness自动分支.md#实施与验证)。
