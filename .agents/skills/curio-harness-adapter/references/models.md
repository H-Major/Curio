# 模型目录与选择

遇到少模型、同名冲突或档位不生效，沿四个位置追踪同一个样本。只用脱敏的原生标识、档位和来源，不保存账号目录原文。

1. **上游目录**　核对本人授权、项目与计费来源，读全分页，处理明确禁用和退役。结合程序可选项，区分未说明与明确不支持。原生 ID 保留大小写、分隔符和限定词，URL 路径组件单独编码、校验。参考 [Codex](../../../../app/backend/src/isolation/codex/capabilities.py)和 [Gemini Key](../../../../app/backend/src/isolation/antigravity/gemini.py)。
2. **原生选择**　用 [agent.identity / confirm](../../../../app/backend/src/harness_plugins/agent.py) 绑定程序与实际默认 Agent。用 [choices / effort_fields](../../../../app/backend/src/harness_plugins/catalog.py) 表示档位、标签和已知默认值。默认项不明确时不猜列表首项。显式档位不可用时保留用户选择并说明原因。
3. **Curio 展示**　插件 `selection(owner, cid, native)` 生成稳定且可区分来源的选择值。经 [Directory.publish / selections](../../../../app/backend/src/personal_connections/catalog.py)、[分页](../../../../app/backend/src/personal_connections/paging.py)与 [Provider.resolve](../../../../app/backend/src/workspaces/provider.py)反查。禁止按展示名去重、解析 UI 拼接文本或在前端静态枚举模型。检查两个连接有同名模型、一个连接移除和旧会话读取。
4. **实际请求**　用所选模型和档位重建预期上游目标，发送前比对最终请求。分别核对显式档、默认档、错档以及目录变更后的旧选择。冻结的目标失效时仅终止受影响的调用。

## 模型选择列表

遵循[提供商分组规范](../../../../docs/系统设计/UI设计规范.md#模型选择列表)。新增入口优先复用 [ModelChoiceList](../../../../app/frontend/src/components/workspace/ModelChoiceList.vue)，自定义布局与发送框共用 [useModelChoiceGroups 和 modelName](../../../../app/frontend/src/composables/useModelChoices.ts)。传原目录项，先过滤再分组。检查下拉选项、收起后的按钮、标题与总结的当前配置和 [Harness 设置的勾选行](../../../../app/frontend/src/components/settings/connections/ModelCatalog.vue)，均用 `modelName` 显示。批量勾选和体验授权保留独立选项。若模型名重复显示提供商，核对目录后缀与 `connection_label`、`source` 是否匹配，勿删除任意括号内容。用[首次选择和默认模型用例](../../../../app/frontend/tests/components/harnessModels.test.ts)核对跨组同名选择、模型限定词、未确认标记及同一连接多来源。

## 项目级记忆

[AC-46](../../../../docs/产品设计/Harness自动接入与依赖托管PRD.md) [首次选择页](../../../../app/frontend/src/components/views/FirstUsePage.vue)按实际任务逐项结束等待，整轮结束后一次列出候选。通过[首次使用能力接口](../../../../docs/系统设计/接口设计.md#平级-harness-契约)读取 `discovery_pending` 和 `program_detected`，用 `available` 区分有效连接，再按可用模型与目录判断可选项。进度覆盖启动扫描登记、程序探测、连接队列及直接触发的本机检查。旧失败记录也可能带有 `automatic_setup`，检测中使用 `discovery_pending`。首次选择通过同一次设置提交保存组合与确认标记。重复订阅先查 [equivalent_subscriptions](../../../../app/backend/src/workspaces/provider.py) 的身份、目标和模型能力，再查 [useModelChoices](../../../../app/frontend/src/composables/useModelChoices.ts)。只合并展示，切换来源必须提交真实选择 ID。不能用标签、页面次序或同名 Key 推导等价关系。

新建会话选错模型或强度时，按目标项目 ID 对照 [settings.ts](../../../../app/frontend/src/stores/settings.ts) 的 `sessionHarness`、`newSessionCombo` 和 [create_tree](../../../../app/backend/src/catalog.py)。项目列表的 `question_choices` 来自[个人库](../../../../app/backend/src/project_choices.py)，先看项目再看账号。核对 [admit 与 commit_child](../../../../app/backend/src/commands.py) 的受理时间、是否真正创建子分支及目录变化通知。禁止从显示名、未发草稿或历史 `@native` 推断连接。验收见[项目级问答组合](../../../../docs/docs-for-agents/开发日志/2026-12-25-08-项目级问答组合.md)。

## 旧对话切换同一模型的连接

AC-26 先按选择 ID 补取原项。原项缺失或实际提交被拒且连接目录异常时，[目录查询](../../../../docs/系统设计/接口设计.md#按需读取模型目录)的 `recover` 只收原选择 ID。[prior_connection](../../../../app/backend/src/personal_connections/actions.py)从本人已提交问答取原连接标识。[Provider.alternatives](../../../../app/backend/src/workspaces/provider.py)也可核对仍留在目录中的绑定。用原连接标识和当前候选的原生信息调用插件 `selection`，只有精确复现旧选择值，才返回其他就绪连接上的已确认项。新插件应保证选择值可稳定复现且包含必要限定信息。没有可靠依据时留给用户重选。

[ModelRecovery](../../../../app/frontend/src/components/workspace/ModelRecovery.vue)按本人可见范围和原强度筛选，点击才沿用输入框改选流程。默认强度保留空值。不要通过替换选择 ID 中的字符串构造新目标。回归用例见[旧连接失效排障](lessons.md)。

## 两种容易混淆的映射

- [Antigravity 订阅](../../../../app/backend/src/isolation/antigravity/subscription.py)的 ACP 给出模型组和 `thought_level`，上游按具体档位 ID 路由。沿 `grouped_models → options → target` 查分组、后缀、有效档位与实际请求。保留非分组模型路径。这个差异由适配器消化，公共模型仍分开保存 ID 与强度。
- OpenCode 的提供商原生档位可能和备用档位同名。[`effort_entry`](../../../../app/backend/src/isolation/opencode/runtime.py)保留目录来源，[`model_overlay`](../../../../app/backend/src/opencode/efforts.py)生成所选模型的档位配置。开发项目与个人原生问答复用这两个入口，内置提供商缺少明确配置时以会话公布的选项为准。自定义服务按已批准的协议和显式目录判断。见[一次发送](../../../../docs/系统设计/专题设计/OpenCode接入与设置.md#43-一次发送)。

## 思考强度展示顺序

目录顺序未必体现强度，例如 `none` 可能排在 `high` 后面。新增选择入口复用 [sortEfforts](../../../../app/frontend/src/lib/effortOrder.ts)，仅用小写原值匹配[展示顺序](../../../../docs/产品设计/Harness兼容性与运行限制PRD.md#思考强度展示顺序)，保留原标签和提交值。未知档位置后，同级按原序。核对[滑块与长列表](../../../../app/frontend/tests/components/composerOptions.test.ts)和[手动编辑](../../../../app/frontend/tests/components/harnessModels.test.ts)时，区分排序结果、目录原序与默认项。

## 增量与弱网

[后台队列](../../../../app/backend/src/personal_connections/refresh.py)在启动和每 6 小时运行，主动刷新可合并在途任务。查页面、改选、重新回答和发送时复用已有目录，缺页只补取 Curio 快照。模型行不发布逐项工具矩阵。实际下架时通过 `after_rejection` 在票据释放后刷新对应来源，避免占用冲突。复验见[目录重启与周期更新](../../../../app/backend/tests/test_personal_connections.py)和[失败不重放](../../../../app/backend/tests/test_personal_concurrency.py)。

重启后模型可见，首问却返回 `CONNECTION_BUSY` 时，先区分手动操作和服务启动检查。前者保留互斥，后者按[首问并发规则](../../../../docs/系统设计/专题设计/Harness兼容性与运行限制.md#启动增量更新)检查同一连接的后台续签是否已完成。不要让问答占用续签所需的执行槽，也不要通过自动重发验证。

后台目录超时不触发提示或发送前复检。先查 [Provider.catalog_usable](../../../../app/backend/src/workspaces/provider.py) 的快照范围、失效标记和临时错误，再看实际提交结果。沿用目录时仍按当前授权执行，禁止重投问题。用户主动[检查连接](../../../../app/frontend/src/stores/settings.ts)时，对仍可解析的失败项调用 `prepareModel`，按[单个选择 ID](../../../../docs/系统设计/接口设计.md#按需读取模型目录)加入或重启目录检查。普通能力读取和 `recover` 只用于同步与查候选。遇到浏览器先于检查结束报错，核对 [queryModels](../../../../app/frontend/src/api/http.ts) 的 `prepare` 请求是否沿用连接检查时限。复检失败按原连接的错误码判断，不能由同一 Harness 的其他连接推断登录失效。

[Discovery](../../../../app/backend/src/personal_connections/incremental.py) 在相同身份和授权范围复用元数据。变更会影响路由或能力的字段时，把这些字段纳入 `source / reuse` 的失效条件。只有整份目录的校验标识可用于整表复用。检查弱网、换号、换程序、端点变化与迟到结果。保留可见内容，发送仍复核授权，禁止靠旧缓存恢复失效权限。

## 体验模型与来源

管理员勾选时从 [bindings](../../../../app/backend/src/workspaces/provider.py) 枚举可调用来源。[DemoAccess](../../../../app/backend/src/workspaces/demo.py) 按来源、身份、端点和原生模型建立授权，管理端使用 option_id，体验端仅使用 grant_id。搜索、分页、预选、补取和恢复连接须先过滤授权，再计算结果。新增模型不能因同名或管理员正在使用就进入体验目录。个人隐藏偏好不参与授权。

接入新插件时用两条同名来源复核。只勾选一项，取消后既不能用旧选择发起任务，也不能自动回退到另一项。检查 [test_demo.py](../../../../app/backend/tests/test_demo.py) 及[凭据边界](authentication.md#体验账号借用指定模型)。
