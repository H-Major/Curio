# 工具、授权与回执

从[资源决策](../../../../app/backend/src/isolation/decisions.py)的 `decide` 开始，经 `Provider.freeze` 固定上限，再由 `check_turn` 与每次工具调用核对。动态发现的工具名只能帮助识别操作，不能扩大授权。按授权与通道提供工具，模型声明与历史拒绝仅作传输参考或诊断，不在发送前预测任务能否完成。

| 资源 | 交付与证据 | 反例 |
| --- | --- | --- |
| 附件 `attachments` | 通过 [ReaderBroker](../../../../app/backend/src/reader_broker.py) 给本轮授权资料签发短期令牌。使用 `turn.servers(plan)` 或映射对应 MCP 协议，`turn.read_receipt()` 核对真实交付 | 装载了工具、模型说读过、出现文件名都不足以证明读取。明确声明可用于附加原生图片块。无声明也能走授权副本或读取器。用[原生问答样本](../../../../app/backend/tests/test_personal_chat.py)核对没有附件 MCP 时子进程确实可读输入，受管会话不能借用不可见路径 |
| [跨会话交流](../../../../docs/系统设计/专题设计/跨会话交流.md) | 管理员普通聊天和开发项目通过 [bridge](../../../../app/backend/src/session_messaging/bridge.py) 向原生 ACP 提供 `curio-sessions`。新建和恢复都传本轮端点。macOS 本机 Codex 订阅的普通聊天使用受管 ACP，通过 [runtime](../../../../app/backend/src/isolation/operations.py) 提供相同工具。子任务不继承。用[应用验证](../../../../docs/技术验证/跨会话交流验证方案.md#应用接入验证)分别核对调用者、工具入参、目标库接收决定及任务数 | 不用模型参数指定发送者。无附件不代表 MCP 列表为空，工具受理或中转成功不证明对方已保存。后台新轮仍须核对接收方的任务代次、模型目录和存储额度 |
| 搜索 `search` | 按本轮开关、批准、固定服务和具体查询绑定。`Forward.receipt` 核对有效响应，`delivered` 对应实际交付，再记录 `turn.delivered("search")` | 工具可见、收到拒绝、另一请求的成功结果均不足。自定义连接需单独声明 `custom_search` 并具备受控出口 |
| 同轮读搜 `combined` | [Turn.delivered](../../../../app/backend/src/isolation/turn.py) 只在同一轮取得两种证据后记录组合。工具诊断与真实回答分别报告 | 两个单项测试各成功一次不能合并。附件不可用时保留普通问答，明确要求读附件的请求不可悄悄丢弃资料 |
| 计算与分派 `execution / delegation` | 体验调用用 [operations.attach / Channel](../../../../app/backend/src/isolation/operations.py) 和[独立计算环境](../../../../app/backend/src/isolation/compute.py)。父子共享限制、撤权和取消，子任务只取授权子集 | 不能将服务端分派约束推断为原生 Shell 的系统权限边界 |

Antigravity 经 call_mcp_tool 转交读文件和计算时，核对外层的 ServerName、ToolName 和 Arguments，再看本轮 [MCP 参数结构](../../../../app/backend/src/isolation/antigravity/gemini.py)与真实工具回执。HTTP 200 和调用帧不代表工具已执行或最终正文已交付。见[家庭版失败阶段](../../../../docs/技术验证/Windows家庭版验收/四款真实账号网页验收.md#antigravity-失败边界)。

## 追踪一次审批

OpenCode 本机默认代理可直接写入。检查 [manual_permissions](../../../../app/backend/src/harness_plugins/opencode/development.py) 的临时配置、显式用户规则和后加载的项目规则。用真实 ACP 对照允许一次、拒绝及磁盘结果。若等待状态只在展开详情后出现，检查 [Trace.version](../../../../app/backend/src/development/sessions.py) 是否随问题增删推进。

Codex 工具发现后报 `EMPTY_RESPONSE`，先核对实际权限预设和 `tool_call` 的类型。区分原生评审失败、客户端拒绝、工具没有执行和回执配对失败。ACP 2.14.1 可以把工具名放在开始事件中，后续权限帧只用 `toolCallId` 关联。核对同会话的明确 MCP 审批标记和仍生效的本轮授权，不根据标题或最后一项猜测。见[固定版本对照](../../../../docs/docs-for-agents/开发日志/2026-12-27-25-Codex工具发现与审批.md)及[处理入口](../../../../app/backend/src/isolation/README.md#codex-工具审批)。

按 [AC-45](../../../../docs/产品设计/统一权限选择器PRD.md)，缺省自动审批。先看受理时的 `Ticket.approval_mode`，再区分原生程序是否发出请求、适配器如何回复、工具是否实际执行。没有卡片时，从[四款入口对照](../../../../docs/系统设计/专题设计/统一权限选择器.md#1-当前实现)核对原生配置和客户端回调。在插件确认操作已获授权后，用 [permissions.select](../../../../app/backend/src/harness_plugins/permissions.py) 区分单次与长期授权。管理员普通聊天检查 [PersonalConversation.answer](../../../../app/backend/src/development/personal.py)，受管路径检查 [Client.permission](../../../../app/backend/src/acp_proxy/client.py) 和 [Scheduler.approve](../../../../app/backend/src/scheduler.py)，开发项目检查 [Conversation.answer](../../../../app/backend/src/development/acp.py) 与 [Trace.ask](../../../../app/backend/src/development/sessions.py)，区分批准操作和补充输入。可对照[搜索审批](../../../../app/backend/tests/test_codex_tools.py)和[原生交互](../../../../app/backend/tests/test_development.py)用例，两者均不能证明原生跳过参数生效。原生参数须核对实际 ACP 子命令，参考[逐款依据](../../../../docs/系统设计/专题设计/统一权限选择器.md#自动审批的原生入口)与[实测范围](../../../../docs/docs-for-agents/开发日志/2026-12-25-22-统一权限选择器.md#实施与验证)。

## 回答输出文件

短文件名链接只在当前回答的已交付清单中匹配。复验时分别检查工作目录、回答卡片和下载字节。调试项目输出时留意 [Developer](../../../../app/backend/src/development/provider.py) 追加的复制要求，改动文件的路径或差异仅供查看。

按 [AC-50 实施范围](../../../../docs/系统设计/专题设计/全会话原生执行.md#当前实现与限制)从 [Workspace](../../../../app/backend/src/answer_files.py) 核对输入、前驱版本、工作目录、交付目录和终态。管理员普通聊天在启动时调用 stage_inputs，运行中引导也生成副本。体验计算与分派按当前授权取用输入，分派不继承父目录。开发项目让原生 Harness 复制成品到本轮独立目录。只从该目录取件，禁止从回复解析宿主路径。用[真实程序与受控上游](../../../../app/backend/tests/check_account_opencode.py)核对实际写盘与授权下载，再按[版本与隔离用例](../../../../app/backend/tests/test_answer_files.py)区分原件、历史和工作快照。工具声明或正文链接都不能证明交付。

## 工具结果怎样安全地进入下一次生成

1. 首次请求绑定原始问题和已授权输入。后续报文只接受相同历史加本轮新内容。按协议处理允许的包装或增量，拒绝替换既有问题。
2. 新调用按 ID、名称、规范参数与批准、执行回执配对。考虑事件与请求到达顺序相反的情况。搜索和计算分别核对，`Channel.confirm` 只消费匹配的执行凭证。
3. 在外发前登记防重信息，不能靠丢弃较早调用记录节约空间。未完成、回放、改参或串轮时拒绝越界请求。用 `Turn.rejection` 按明确的模型或工具拒绝更新证据，短暂网络错误不能永久禁用工具。

按消息形态选例子。[Codex 工具发现](../../../../app/backend/src/isolation/codex/transport.py)、[OpenCode 历史配对](../../../../app/backend/src/isolation/opencode/transcript.py)、[agy 搜索和 MCP](../../../../app/backend/src/isolation/antigravity/transcript.py)、[dsh 双协议续轮](../../../../app/backend/src/isolation/dsh/dispatch.py)。
