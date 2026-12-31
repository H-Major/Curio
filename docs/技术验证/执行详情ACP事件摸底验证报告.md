# 执行详情 ACP 事件摸底技术验证报告

2026-12-26 · 基线 `3fcd452` · AC-40 / 开发项目原生路径 · **纯只读摸底，未修改业务代码**

关联目标：历史执行详情摸底，当前入口见「时间线」（[TimelineBlock.vue](../../app/frontend/src/components/development/TimelineBlock.vue)）内容与样式前，核实四款 Harness（Codex、OpenCode、Antigravity、DeepSeek Harness）在开发项目 ACP v1 通道下实际发出的 `session/update` 与 `session/request_permission` 载荷形态，并结合官方协议资料确定**公共层与插件适配层的准确边界**。

已确认的四项产品取舍：

1. **运行中展示**：自动露出 3～4 行紧凑实时流，结束后自动收起为单行摘要。
2. **相对位置**：放在**回答正文下方**（与介绍页示意统一，后续需调整 [MessageBubble.vue](../../app/frontend/src/components/workspace/MessageBubble.vue)）。
3. **历史持久化**：重启或超出内存缓冲后，**仅保留轻量摘要**（步数、改动文件、耗时、失败数等，不落盘命令输出尾部）。
4. **思考与计划**：若 Harness 上报思考过程与任务清单，**统一收进「执行详情」内部**（思考默认折叠）。

---

## 1. 验证环境与方法

- **隔离方式**：全部实测在 `bwrap --unshare-net --unshare-pid` 沙箱内运行，使用临时 `HOME`、临时工作目录、合成 API Key 和进程内回环模拟上游，**未访问外网、未读取或使用任何真实账号凭据**。
- **被测程序与版本**：

| Harness | 实测版本 / 形态 | `initialize` 自报 `agentInfo` | 模拟上游协议 |
| --- | --- | --- | --- |
| Codex | `codex-cli 0.180.0` + `@agentclientprotocol/codex-acp 2.17.0` | `name: "@agentclientprotocol/codex-acp"`, `title: "Codex"`, `version: "2.17.0"` | Responses SSE |
| OpenCode | `opencode v2.6.7` | `name: "OpenCode"`, `version: "2.6.7"` | Chat Completions SSE |
| Antigravity | `agy 1.6.3` | `name: "Antigravity ACP Server"`, `version: "1.6.3"` | Gemini `streamGenerateContent` SSE |
| DeepSeek Harness | `dsh 0.3.0-rc.3`（Node `v24.24.0`） | `name: "deepseek-harness-acp"`, `version: "0.0.1"` | Chat Completions SSE |

- **协议基准**：仓库后端依赖 `agent-client-protocol 1.1.0`（ACP v1，`protocolVersion: 1`）。[development/acp.py](../../app/backend/src/development/acp.py) 经 [acp_proxy/client.py](../../app/backend/src/acp_proxy/client.py) 握手，当前发送 `clientCapabilities: {}` 或 `{"session": {"cursors": {}}}`，**未声明** `plan`、`subagents` 或厂商私有扩展能力。
- **覆盖场景**：先记录每款程序发给模型的真实工具声明（schema），再以真实工具名触发：① 思考/推理块；② 计划/待办工具；③ 读文件；④ 搜索/列目录（`glob`/`grep`/`ls`）；⑤ 编辑已有文件；⑥ 新建文件；⑦ `apply_patch`（仅 dsh 声明）；⑧ 分段输出命令（带 `sleep` 与时间戳）；⑨ 非零退出命令（同时写 `stdout`/`stderr` 并 `exit 7`）。
- **辅助核对**：对照 Codex 分别测试 `clientCapabilities: {}` 与 `clientCapabilities: {"plan": {}}`；阅读本机 `@agentclientprotocol/codex-acp 2.17.0` 自带 `README.md` 并检索官方资料（见第 6 节）。

> 注：模拟场景为受控模型输出，用于观测各 CLI 及其 ACP 适配层对真实工具调用与流事件的封装格式，不代表真实订阅服务行为。四款中除 `dsh` 外，其余三款在主对话外还会额外发出一条流式标题生成请求（`agy` 使用 `gemini-3.1-flash-lite`），探针已按特征分流。

---

## 2. 四款原生工具声明与握手能力

### 2.1 `initialize` 关键能力摘要

- **Codex 2.17.0**：`loadSession: true`，`promptCapabilities: {embeddedContext: true, image: true}`，`sessionCapabilities: {resume, list, close, delete, fork, options, title, additionalDirectories, systemPrompt, _meta.ephemeral}`，`_meta: {authStatus: {}}`，根级 `_meta: {steering: {supported: true}, sessionRead: {supported: true}}`。
  - `session/new` 返回 `modes`: `read-only` / `workspace-write` / `agent` / `agent-full-access`，`configOptions`: `['model', 'mode', 'collaboration_mode']`。
- **OpenCode 2.6.7**：`loadSession: true`，`promptCapabilities: {embeddedContext: true, image: true}`，`sessionCapabilities: {additionalDirectories, close, delete, fork, list, resume}`，`_meta: {"opencode/child-session-updates": true}`。
- **Antigravity 1.6.3**：`loadSession: true`，`promptCapabilities: {image: true, audio: true, embeddedContext: true}`，`sessionCapabilities: {resume, close, load, list, additionalDirectories, fork}`，`_meta: {antigravity: {tier: true, systemPrompt: {append: true}, autoReview: true, turnUsage: true}}`。
- **DeepSeek Harness 0.3.0-rc.3**：无 `loadSession` 字段，`promptCapabilities: {image: false, audio: false, embeddedContext: false}`，`sessionCapabilities: {close, list, resume}`。

### 2.2 实测暴露的核心开发工具

| 类别 | Codex（`mock-model` 下） | OpenCode 2.6.7 | Antigravity 1.6.3 | DeepSeek Harness 0.3.0-rc.3 |
| --- | --- | --- | --- | --- |
| 读文件 | 经 `exec_command` | `read` | `read_file` | `read`（另 `read_image`） |
| 搜索 / 列目录 | 经 `exec_command` | `glob`、`grep` | 无独立工具，走 `run_command` | `glob`、`grep` |
| 编辑 / 新建 / 补丁 | 经 `exec_command`（未暴露 `apply_patch`） | `edit`、`write` | `edit_file`、`write_file` | `edit`、`write`、`apply_patch` |
| 命令执行 | `exec_command`、`write_stdin` | `shell`、`execute` | `run_command` | `bash`（另 `job_list`/`job_output`/`job_kill`） |
| 计划 / 待办 | 默认未暴露 `update_plan` | **无 `todowrite` 工具** | `update_steps` | `todo_write` |
| 联网 / 提问 | `web_search`、`message_user` | `websearch`、`webfetch`、`question` | `search_web`、`ask_question` | `web_fetch` |

---

## 3. 核心事件矩阵（实测载荷对比）

| 能力维度 | ACP v1 标准字段 | Codex 2.17.0 | OpenCode 2.6.7 | Antigravity 1.6.3 | DeepSeek Harness 0.3.0-rc.3 |
| --- | --- | --- | --- | --- | --- |
| **思考块** | `agent_thought_chunk` | **原生支持**。含 `messageId`（`rs_1`）及 `content.text`；首帧可能发纯换行 `"\n\n"` | **原生支持**。上游 `reasoning_content` 转为 `agent_thought_chunk`，`messageId` 为 `...:reasoning:0` | **原生支持**。Gemini `thought: true` 转为 `agent_thought_chunk`，含 `messageId` | **原生支持**。上游 `reasoning_content` 转为 `agent_thought_chunk`，含 `messageId` |
| **计划 / 步骤** | `plan`（条目含 `content`/`priority`/`status`） | `clientCapabilities: {}` 与 `{"plan": {}}` 下本轮模型未获 `update_plan` 工具；官方 README 指明支持 `plan`（详见 §4.1） | v2.6.7 默认工具集无 `todowrite`，未触发 `plan` | **不发 `plan`**。发 `tool_call(name="update_steps", kind="other", title="Run update_steps", rawInput={steps:[{title,status}]})`，状态词为 `pending`/`in_progress`/`done`/`skipped`/`failed` | **不发 `plan`**。发 `tool_call(title="todo_write", kind="other", rawInput={todos:[{content,status}]})`，状态词为 `pending`/`in_progress`/`completed` |
| **工具名字段** | `name` / `title` | `name: "exec_command"`，`title` 为人类可读摘要或命令行 | `name` 准确；`title` 仅工具名（如 `"read"`/`"edit"`），`shell` 在 `in_progress` 时改为命令 | `name` 准确；`args` 与 `rawInput` **每包双写**；`title` 为 `"File src/hello.py"` 或命令行 | **无 `name` 字段**；工具名仅写在 `title`（如 `"read"`/`"bash"`） |
| **`kind` 分类** | `read`/`edit`/`delete`/`move`/`search`/`execute`/`fetch`/`think`/`other` | **智能归类**：`cat`→`read`、`ls`→`read`、`grep`→`search`、其它命令→`execute` | **准确**：`read`→`read`、`glob`/`grep`→`search`、`edit`/`write`→`edit`、`shell`→`execute` | **准确**：`read_file`→`read`、`edit_file`/`write_file`→`edit`、`run_command`→`execute`、`update_steps`→`other` | **全部硬编码为 `"other"`**（包括 `read`/`edit`/`write`/`apply_patch`/`glob`/`grep`/`bash`/`todo_write`） |
| **`locations`** | `[{path, line?}]` | `cat` 有 `locations`；`grep`/`ls`/`exec` 无 | `read`/`edit`/`write`/`shell`（目录）有；**`glob`/`grep` 为空 `[]`** | `read_file`/`edit_file`/`write_file` 有 | **全部缺失** |
| **读文件输出** | `content` | 放在 `_meta.terminal_output_delta.data`，`rawOutput: {exit_code: 0}` | 放在 `content[0].content.text`（带行号头）；`rawOutput.metadata: {truncated}` | **`rawOutput` 为纯字符串，与 `content[0].content.text` 完全重复** | 放在 `content[0].content.text`（包在 `<path>/<type>/<content>` XML 文本中），无 `rawOutput` |
| **编辑 Diff** | `content[{type:"diff", path, oldText?, newText}]` | 经 `python3` 执行时无 diff（仅 `execute`）；`codex-acp` 文档称支持文件变更事件 | `edit` **同时给** `content[type="diff"]`（含完整 `oldText`/`newText`）**及** `rawOutput.metadata.files[0]`（含 `patch`/`status`/`additions`/`deletions`） | `edit_file` 给 `content[type="diff"]`（完整 `oldText`/`newText`），`rawOutput: {}` | **无 `diff` 块**。`edit` 仅文本 `"has been updated successfully"`；`apply_patch` 仅文本 `"M <path>"`；内容只在 `rawInput` |
| **新建文件 Diff** | `content[{type:"diff", path, newText}]` | 同上 | **无 `diff` 块**，仅文本 `"Created file successfully: ..."`，新内容只在 `rawInput.content` | **给 `content[type="diff"]`**（`path` + `newText`，省略 `oldText`，符合 ACP v1） | **无 `diff` 块**，仅 `<content>Created file</content>`，新内容只在 `rawInput.content` |
| **命令退出码与失败状态** | `status: "failed"` + 结构化退出码 | **准确**：`status: "failed"` 且 `_meta.terminal_exit: {exit_code: 7, signal: null}` | **状态误导**：`status: "completed"`，退出码在 `rawOutput.metadata.exit == 7`（另附 `"Exit code: 7"` 文本块） | **状态误导**：`status: "completed"`，退出码在 `rawOutput.exit_code == 7`（输出含 `\r\n`） | **最弱**：`status: "completed"`，**无任何结构化退出码**，仅在 `content` 末尾拼接 `[stderr]\n...\n[exit code: 7]` |
| **命令运行中实时输出** | 增量更新 / 终端引用 | **唯一支持增量流**：`_meta.terminal_output_delta.data` 逐块下发（**见 §4.2 缺首块现象**） | **不支持**：仅发两包空 `in_progress`，结束时一次性倾倒全部输出 | **不支持**：结束时一次性倾倒全部输出（且含 PTY `\r\n`） | **不支持**：结束时一次性倾倒全部输出 |
| **状态流转异常** | `pending → in_progress → completed/failed` | 直接 `in_progress → completed/failed` | `pending → in_progress → in_progress → completed` | **回退异常**：`run_command` 为 `in_progress → pending → PERMISSION → in_progress → completed` | 直接 `in_progress → completed` |
| **权限请求** | `session/request_permission` | 本样本 0 次 | 本样本 0 次 | `run_command` 触发 2 次，`options: [{optionId:"allow", kind:"allow_once"}, {optionId:"deny", kind:"reject_once"}]` | 本样本 0 次 |

> 异步/后台交付差异已由[异步交付验证](../docs-for-agents/开发日志/2026-12-25-07-Harness异步交付验证.md)单独实测覆盖（Codex `_meta.terminal_exit`、OpenCode `rawOutput.metadata.shellID/jobID` + 原生 API `synthetic` 对账、Antigravity `rawInput.IsDaemon`、DSH Cordis `cn.curio/delivery` 注入），本报告不重复。

---

## 4. 实测关键发现与易踩陷阱

### 4.1 公共层必须注意的 4 个实测事实

1. **「运行中 3～4 行紧凑实时流」不能假定所有命令都有流式 stdout**  
   实测 4 款程序中，**只有 Codex 2.17.0** 会在前台命令运行期间发出增量 stdout（`_meta.terminal_output_delta`）；OpenCode、Antigravity、DSH 都是等命令退出后才一次性返回完整输出。因此实时窗口的主内容应设计为**「实时步骤行 + 思考摘要 + Codex 增量输出尾段」**，对无增量输出的命令显示运行中状态与耗时，不能让窗口长期空白显得卡死。
2. **Codex 2.17.0 无 $O(n^2)$ 重发问题，但存在首块丢失现象**  
   早期已归档的 `zed-industries/codex-acp` 曾存在 Issue #225（`exec_command_output_delta` 每块重发全量累计缓冲）。本机已迁至 `@agentclientprotocol/codex-acp 2.17.0`，实测 `_meta.terminal_output_delta.data` 确为**真增量**（分别发出 `"BBB\n"` 和 `"CCC\n"`，不重复前文）。  
   但需留意：执行 `echo AAA; sleep 0.3; echo BBB; sleep 0.3; echo CCC`（`yield_time_ms: 100`）时，初始窗口内产生的 **`"AAA\n"` 未出现在任何 `terminal_output_delta` 事件中**，且 `"BBB\n"` / `"CCC\n"` / `terminal_exit` 在 `agent_message_chunk` 之后才陆续到达。UI 必须在 `terminal_exit` 之前持续接收同 `toolCallId` 的晚到增量，且不能把缺首行误判为丢包。
3. **Antigravity 的状态机存在 `in_progress → pending` 回退与字段双写**  
   实测 `run_command` 发出 `in_progress` → `pending` → `session/request_permission` → `in_progress` → `completed`。公共层的状态合并逻辑必须允许 `pending`（等待审批）覆盖此前的 `in_progress`，同时避免把每包重复的 `args` / `rawInput` / `rawOutput` 重复追加为多条日志。此外 `run_command` 输出包含 PTY 的 `\r\n`，前端需统一规范化换行。
4. **OpenCode / Antigravity / DSH 均可能把非零退出码标为 `status: "completed"`**  
   若只看 ACP 的 `status` 字段，7 号退出码在三款程序里都会被画成绿色「已完成」。统一判断逻辑必须由插件层提供结构化 `exit_code`，非零即视作步骤失败。

### 4.2 实测与官方资料印证

- **DeepSeek Harness（`kind: "other"` 与无 diff）**：与官方仓库讨论（如 `deepseek-ai/deepseek-harness` 的 `packages/acp/acp/src/updates.ts` 相关 issue）完全吻合——当前版本将所有工具硬编码为 `kind: "other"`，未向 ACP 投影 `locations`、`meta.diffs` 与退出码。好消息是：**现有 `rawInput` 已包含完整文件编辑参数**（`edit` 含 `file_path`/`old_string`/`new_string`，`write` 含 `file_path`/`content`，`apply_patch` 含标准 `*** Begin Patch` 文本），无需修改 DSH 二进制即可在 Python 插件层还原 `kind`、`locations`、标题与 Diff 统计；`bash` 另带 `rawInput.description`，非常适合作为中文/简短步骤标题。
- **Codex（`@agentclientprotocol/codex-acp 2.17.0`）**：本机 README 明确指出适配器已从归档的 `zed-industries/codex-acp` 迁至 `agentclientprotocol/codex-acp`，基于 Codex App Server 实现，并在 ACP v1 中保留兼容字段（另有一组需要能力协商的 AIR 扩展，如紧凑 diff patch 与 tool call contract）。`clientCapabilities.plan` 是否触发 `plan` 更新取决于模型是否调用 `update_plan`；`mock-model` 下 Codex 未声明该工具，后续需在真实 OpenAI 模型上复核一次。
- **OpenCode（`v2.6.7`）**：官方资料提到 `todowrite` 会映射为 ACP `plan`，但本机 v2.6.7 默认工具声明中已无 `todowrite`（可能是版本差异或特定模式才启用）。另据 `anomalyco/opencode` 相关 issue，**`shell` 工具的 `locations` 放的是工作目录而非文件**，做「可点击文件链接」时必须过滤目录类 `location`（仅 `read`/`edit`/`write` 跳编辑器）。
- **ACP 协议演进（v1 → v2）**：ACP v2 将 `diff` 从 `{path, oldText, newText}` 演进为 `{changes[], patch?}`，并将 `terminal` 作为引用对象配 `terminal_output_chunk`，`plan` 成为基线能力。Curio 现用 `agent-client-protocol 1.1.0`（v1），设计内部统一事件模型时应与 ACP v1/v2 解耦（使用 Curio 自己的归一化结构），便于日后升级协议。

---

## 5. 结论：公共层 vs 四款插件适配清单

基于已确认的 4 项产品决策（实时 3～4 行流、放回答下方、轻量摘要持久化、思考与计划收进内部），推荐采用**「公共 ACP 归一化器 + 插件可选钩子」**（延续 [Launch.delivery](../../app/backend/src/development/provider.py) 同一平级模式，公共层不写品牌分支，第 5 款插件零强制实现即可降级运行）：

### 5.1 公共层直接统一（无需按 Harness 适配）

- 按 `toolCallId` 原地更新（upsert）并继承首包字段，允许 `in_progress → pending` 审批态回退。
- 统一收口四款均已原生发出的 `agent_thought_chunk`（忽略纯空白首帧如 Codex 的 `"\n\n"`），默认折叠。
- 统一支持标准 ACP `plan` 渲染（为未来升级或其它 Harness 预留）。
- 统一处理标准 `content[type="diff"]`（含无 `oldText` 的新建文件）、计算 `+N -M`、规范化 `\r\n`、将 `locations` 转为相对工作目录路径（过滤等于项目根目录的 `shell` 位置）。
- 统一限制主时间线单步文本量（如 `read`/`search` 默认只保留路径/行数/命中数，不灌入文件全文；`execute` 仅在单步详情与实时尾段保留有限行数）。
- 统一输出轻量摘要结构供任务完成时写入 `requests.execution_json.development`。

### 5.2 四款插件各自需补的最小适配点

| 插件 | 适配内容（均为轻量纯函数，几十行级别） | 预计覆盖率 |
| --- | --- | --- |
| **Codex** | 从 `_meta.terminal_output_delta.data` 追加增量输出（允许 `agent_message_chunk` 后晚到）；从 `_meta.terminal_exit.exit_code` 取退出码并对齐失败态；识别 MCP `rawInput.server/tool`（避免误显示为 Shell）；保留 `codex-acp` 自带的 `read`/`search` 分类与标题。 | 高（唯缺 `exec_command("python ...")` 改文件的结构化 diff） |
| **OpenCode** | 从 `rawOutput.metadata.exit` 取退出码（非零覆盖 `completed` 为失败）；`write` 无 `diff` 块时用 `rawInput.content` 构造新建文件预览/行数；从 `rawOutput.metadata.files[0]` 直接复用 `additions`/`deletions`；`glob`/`grep` 从 `rawOutput.metadata.count/matches` 提取摘要数；过滤 `shell` 的目录级 `locations`；对 `title == name` 补齐目标路径/pattern；配合现有 `Jobs` 回写异步交付终态。 | 极高（所有维度齐备，仅无流式 stdout） |
| **Antigravity** | 从 `rawOutput.exit_code` 取退出码（非零覆盖 `completed` 为失败）；识别 `update_steps`（`rawInput.steps`）映射为统一计划清单（`done→completed`、`skipped`/`failed` 保留原语义）；识别 `call_mcp_tool` 的 `rawInput.ServerName/ToolName`；忽略 `read_file` 中重复的纯字符串 `rawOutput`；标识 `rawInput.IsDaemon` 守护任务；优先用 `rawInput.toolSummary` 辅以短命令作为 `run_command` 标题。 | 极高（所有维度齐备，仅无流式 stdout） |
| **DeepSeek Harness** | 当 `kind == "other"` 且无 `name` 时按 `title` 映射真实 `kind`（`read`→`read`、`glob`/`grep`/`web_fetch`→`search`/`fetch`、`edit`/`write`/`apply_patch`→`edit`、`bash`→`execute`）；从 `rawInput` 提取 `locations`（`file_path`）与 `diff`（`old_string`/`new_string`、`content`、解析 `*** Begin Patch`）；`todo_write` 映射为统一计划清单；`bash` 优先用 `rawInput.description` 做标题，并从 `content` 末尾正则提取 `[exit code: N]`（非零标记失败）；配合现有 `cn.curio/delivery` 回写异步作业状态。 | 高（无需改 DSH 源码；如日后需要实时 stdout 或精准 hunk diff，再评估扩展 `delivery.mjs` 监听 Cordis 事件） |

> 降级安全：以上解析均遵循「拿不到字段就退回通用行，绝不伪造行数、退出码或文件归属」。例如 `dsh` 未来升级若原生开始发送 `kind`/`locations`/`diff`/`exit_code`，插件钩子应**优先信任原生字段**，仅在缺失时兜底。

---

## 6. 未验证范围与官方参考资料

### 6.1 仍待后续补验的项

- **真实模型与真实账号**：本次未调用真实 OpenAI/Google/DeepSeek/OpenCode 订阅；需在后续实施后，用真实模型复核 Codex 的 `apply_patch` 与 `update_plan` 实际是否下发、以及 OpenCode 高版本是否在特定 Agent 下重新暴露 `todowrite`。
- **大图/超大输出与权限交互**：未测数十 MB stdout、二进制文件、`subagent` 子会话事件以及 `codex`/`opencode`/`dsh` 触发 `session/request_permission` 时的真实 `rawInput` 载荷。
- **DSH 扩展路径**：未验证在 `delivery.mjs` 中读取 `dsh` 内部 `meta.diffs` 与退出码的可行性及版本稳定性（当前建议先靠 Python 解析 `rawInput` + `[exit code: N]` 文本，零侵入且跨小版本更稳）。
- **版本波动**：以上结论仅针对第 1 节所列实测版本。

### 6.2 参考资料

- [Agent Client Protocol v1 — Tool Calls](https://agentclientprotocol.com/protocol/v1/tool-calls)
- [Agent Client Protocol v1 — Agent Plan](https://agentclientprotocol.com/protocol/v1/agent-plan)
- [Agent Client Protocol v1 — Prompt Turn](https://agentclientprotocol.com/protocol/v1/prompt-turn)
- [Agent Client Protocol v1 — Content](https://agentclientprotocol.com/protocol/v1/content)
- [Agent Client Protocol v2 — Subagents](https://agentclientprotocol.com/protocol/v2/subagents)（`@agentclientprotocol/codex-acp 2.17.0` 本地 `README.md` 引用）
- `@agentclientprotocol/codex-acp`（已从归档的 `zed-industries/codex-acp` 迁至 `agentclientprotocol/codex-acp`；历史 Issue #225 描述旧版 `exec_command_output_delta` 累计重发问题）
- [OpenCode ACP 文档](https://opencode.ai/docs/cli/acp/)（`anomalyco/opencode` `acp/tool.ts` 与 `acp/agent.ts`）
- [Antigravity ACP 文档](https://antigravity.google/docs/ide/extensions/acp/)
- [DeepSeek Harness CLI 文档](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.4/apps/cli/README.zh.md)（社区关于 `packages/acp/acp/src/updates.ts` 将工具硬编码为 `kind: 'other'` 并省略 `meta.diffs`/`locations` 的讨论与本次实测完全一致）
- 本仓前置实测：[Harness 异步交付验证](../docs-for-agents/开发日志/2026-12-25-07-Harness异步交付验证.md)
