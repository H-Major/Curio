# Harness 公共事件协议

AC-58 · v1 · **已接入** · [重构总览](Harness统一原生执行与对话时间线.md) · [状态机](Harness执行生命周期状态机.md) · [存储](Harness时间线数据库与迁移.md) · [任务清单](../../docs-for-agents/Harness统一原生执行开发清单.md)

面向五款插件、调度器、桌面与移动端。服务端只发布已提交状态。实现以[服务端模型](../../../app/backend/src/timeline/contracts.py)、[浏览器类型](../../../app/frontend/src/types/timeline.ts)和[读写接口](../../../app/backend/src/timeline/routes.py)为准。正文进度和执行游标各有用途。

## 一次写入的标识

| 名称 | 类型与范围 | 唯一性及用途 |
| --- | --- | --- |
| `Id` | 规范小写 UUID 字符串，沿用 [uid / canonical_id](../../../app/backend/src/db.py) | 服务端分配。原生 ID 只在插件里解释，不直接用作 Curio 资源地址 |
| `Nat / Pos` | JSON 安全整数，分别为 0～2⁵³−1 和 1～2⁵³−1 | 拒绝布尔值、负数、小数和溢出，不用字符串代替数字 |
| `At` | 带 UTC 时区的 ISO 8601 字符串 | 展示和诊断。耗时用整数毫秒，排序不依赖墙钟 |
| `execution_id` | `Id` | 一次实际执行。主回答、标题、摘要、每次压缩调用各有 ID。重连不重分配。一次运行中的引导沿用原执行 |
| `epoch` | `Id` | 同一执行的可恢复记录代次。重连不变。重建投影或恢复备份时换代，旧代消息不得进入新视图 |
| `cursor` | `Nat` | 在 `(execution_id, epoch)` 内从 0 开始，每个提交批次加 1。批内数组下标从 0 开始，构成事件唯一坐标 |
| `item_id / position / revision` | `Id / Pos / Pos` | 均限当前执行。首次出现分配永久位置，修订从 1 开始严格加 1。位置可有空洞，不能因更新、排序或折叠改变 |
| `run_seq` | `Nat 或 null` | 主回答对应 `runs.seq`。正文、审批、引导和回答状态按现行规则推进。纯工具更新保持不变。辅助任务为 null。停止时提交实际已经显示的正文序号，不使用时间线游标 |

同库的客户端缓存键另含设备、账号、`library_id` 和分支。切换账号、设备或换库后，旧请求和缓存都失去应用资格。

## 批次与类型

类型用 TypeScript 记法表达。`?` 仅表示可省略，`null` 表示明确无值。未标可选的字段必须存在，禁止重复 JSON 键。v1 的枚举、判别字段和对象键封闭。厂商新增字段先经插件解释，不能把未知原生包透传给 UI。

```ts
type Id = string
type At = string
type Nat = number
type Pos = number
type Purpose = "answer" | "title" | "summary" | "compression"
type Status = "queued" | "running" | "cancelling" | "completed" | "failed" | "cancelled" | "interrupted"
type Phase = "queued" | "starting" | "active" | "waiting_user" | "settling" | "collecting" | "cancelling" | "ended"
type Head = {
  branch_id: Id
  request_id: Id
  run_id: Id | null
  parent_execution_id: Id | null
  purpose: Purpose
  harness_id: string
  run_seq: Nat | null
  status: Status
  visible_status: Status
  phase: Phase
  started_at: At | null
  finished_at: At | null
  duration_ms: Nat
  ticking: boolean
  reason_code: string | null
  completed_version_id: Id | null
  required_count: Nat
  background_count: Nat
}
type Batch = {
  type: "timeline.batch"
  v: 1
  execution_id: Id
  epoch: Id
  from_cursor: Nat
  to_cursor: Pos
  committed_at: At
  head: Head
  changes: Change[]
}
type Invalidate = {
  type: "timeline.invalidate"
  v: 1
  branch_id: Id
  execution_id: Id
  epoch: Id
  to_cursor: Nat
  reason: "oversize" | "compacted" | "epoch_changed" | "resync"
}
```

- 每个 `Batch` 只含一个执行的一次原子提交。`from_cursor` 是应用前的游标，`to_cursor = from_cursor + 1`。`head` 是这一批全部应用后的权威状态，含首次出现的执行所需路由。`changes` 至少 1 项。进度没有实际变化时不发批次。
- `purpose=answer` 必须带 `run_id/run_seq`。辅助执行这两项为 null，按请求及父执行归属展示。新分支尚未建立时沿用准备请求的来源分支，不创建虚假 Run。`harness_id` 来自[插件注册表](../../../app/backend/src/harness_plugins/registry.py)，不能写死品牌枚举。
- `completed_version_id` 只在主回答界面状态为 `completed` 时可用。它指向已提交版本，不能用预分配版本替代。`reason_code` 使用[错误码](../../../app/backend/src/records.py)或[状态机](Harness执行生命周期状态机.md#结束裁决)中的结束原因，不放供应方原始错误。`required_count` 只数未结必需依赖，独立后台任务计入 `background_count`。
- `Invalidate` 只触发只读同步，不能推进游标或标记结束。网关必须从 Batch 的 `head.branch_id` 或 Invalidate 的 `branch_id` 取路由，并与执行实际所属分支比对。路由缺失或冲突的批次不投递，禁止按全库广播。服务端依据当前订阅和身份生成操作权限，重放不能重授旧许可。主回答原有问题附件、问答版本、压缩详情、审批可操作性等仍从 [RunSnapshot](../../../app/backend/src/contracts.py) 或相应详情取得。

### 内容块

```ts
type Key = {
  item_id: Id
  position: Pos
  revision: Pos
  parent_item_id: Id | null
  agent_id: Id | null
}
type TextBody = { channel: "assistant" | "summary", text: string, closed: boolean }
type ToolBody = {
  kind: "read" | "search" | "fetch" | "edit" | "delete" | "move" | "execute" | "other"
  label: string
  state: "pending" | "in_progress" | "completed" | "failed" | "cancelled" | "interrupted" | "unconfirmed"
  exit_code: number | null
  duration_ms: Nat | null
  start_ms?: Nat | null
  end_ms?: Nat | null
  detail_revision: Nat
  truncated: boolean
}
type PlanBody = {
  entries: { label: string, state: "pending" | "in_progress" | "completed" | "skipped" | "failed" }[]
}
type JobBody = {
  job_id: Id
  label: string
  role: "required" | "independent" | "checking"
  state: "running" | "waiting_user" | "stopping" | "completed" | "failed" | "cancelled" | "interrupted" | "unconfirmed"
  reason_code: string | null
}
type ImageBody = {
  media_id: Id
  origin: "tool" | "assistant" | "generated"
  slot: Nat
  state: "pending" | "available" | "missing" | "expired" | "rejected"
  mime: "image/png" | "image/jpeg" | "image/webp" | "image/gif" | null
  width: Pos | null
  height: Pos | null
  bytes: Pos | null
  has_thumbnail: boolean
}
type InteractionBody = {
  interaction_id: Id
  kind: "permission" | "question" | "form" | "plan"
  title: string
  state: "open" | "answered" | "denied" | "expired" | "withdrawn"
  expires_at: At
}
type GuidanceBody = { queue_item_id: Id, answer_offset: Nat, delivery: "accepted" | "observed" }
type NoteBody = { level: "info" | "warning" | "error", code: string, label: string }
type Write<T extends string, B> = Key & { type: T, body: B }
type Change =
  | { type: "turn.started" | "turn.updated" | "turn.finished" | "turn.visibility" }
  | Write<"text.delta", { channel: TextBody["channel"], append: string }>
  | Write<"text.replace" | "text.closed", TextBody>
  | Write<"tool.started" | "tool.updated" | "tool.finished", ToolBody>
  | Write<"plan.updated", PlanBody>
  | Write<"agent.updated" | "background.updated", JobBody>
  | Write<"image.pending" | "image.available" | "image.unavailable", ImageBody>
  | Write<"interaction.requested" | "interaction.resolved", InteractionBody>
  | Write<"guidance.accepted", GuidanceBody>
  | Write<"notice.updated", NoteBody>
```

| 类别 | 约束 |
| --- | --- |
| 轮次 | `turn.started` 首次创建执行，可处于排队。`turn.updated` 表示阶段或进度变化，`turn.finished` 只提交一次。`turn.visibility` 只用于已完成后的合法撤销。四类均从本批 `head` 读取事实，不产生卡片 |
| 正文 | `text.delta` 只追加非空片段。`text.replace` 覆盖指定段，可清空撤回。`text.closed` 携带最终整段且 `closed=true`。同 ID 的整包校正不得重复拼接。仅主回答根生产者的 `assistant` 文本进入正文，按位置拼接并保留协议插入的换行。`summary` 只表示可公开的过程摘要，禁止混入原始推理 |
| 工具 | 退出码为有符号 32 位整数或 null，未知不能填 0。无开始包时用同 ID 补一次开始再结束。详情单独版本化，只有输出或 Diff 变化才推进 `detail_revision`。非零退出与外层完成冲突时按真实工具结果显示失败 |
| 工具计时 | 快照和增量中的 `start_ms`、`end_ms` 记录首次观察到工具及其终态时的执行头 `duration_ms`，活动时结束值为 null。组耗时取最晚结束减最早开始，活动组用当前执行时钟作为终点，暂停期间停表。旧记录缺少偏移时单步沿用工具 `duration_ms`，多步省略组耗时。 |
| 图片与任务 | 父项必须同执行且先出现。工具图片挂到来源工具，助手图片可在根级。按 `slot` 排序，保留首次占位。可用时 MIME、尺寸和字节数必填。子 Agent 的独立标识限定其所有内容，未携带 `agent_id` 的根项写 null |
| 交互与引导 | 一次交互只接受第一次合法应答。过期或撤销后不再可操作。引导原文和附件按已有 `run_guidance` 读取，`answer_offset` 为接收时原始 Markdown 的 Unicode 码点偏移。正文修正后按段和位置重新投影，不按选文搜索 |
| 快照更新 | 除增量文本，所有写入都带该块完整的可展示状态。上游省略、null 清除、整包替换与增量在插件层区分。更新不能修改块类型、位置、父项或生产者。显示用标签最多 256 码点，截断不更改工具输入。输出、命令全文、图片字节、用户答复和授权句柄不进事件 |

### 插件侧归并

1. 先分流实时、原生回放与管理响应。以原生会话、轮次、进程代次、生产者、通道及原生 ID 关联调用。没有消息 ID 时按连续输出编号。工具、引导或交互切断当前段，后续正文另起段。迟到的工具输出只更新既有项。
2. 有可靠事件序号或 ID 时，按来源和代次记录已消费位置。重投相同坐标忽略，内容冲突触发只读核对。若协议定义了连续序号，先缓存缺口后的包，不能把后来的完成当作正文已齐。没有序号的通道依赖当前有序连接，禁止按文本内容去重，连续两次「哈」应得到「哈哈」。
3. 原生重连没有稳定增量 ID 时只接受能与本轮关联的完整快照或原生游标后的增量。不能确定重叠范围时保留已确认前缀，进入状态机核对，禁止再次提交 prompt。投影回放永远不能触发许可、发信或执行工具。
4. 图片、任务、工具与助手消息分别建键。上游 ID 重用时加入原生轮次或已证实的新调用序号。重复终态和无变化快照不增加修订、不刷新等待期限。原生事件去重与客户端游标去重分开处理。

## 连续批次示例

假定已收到游标 8。位置 1 是已关闭的文字甲，位置 2 是修订 1 的读图工具。下一批一次提交工具结果、图片和文字乙。所有 ID 都是合成值。

```json
{
  "type": "timeline.batch", "v": 1,
  "execution_id": "00000000-0000-4000-8000-000000000001",
  "epoch": "00000000-0000-4000-8000-000000000002",
  "from_cursor": 8, "to_cursor": 9,
  "committed_at": "2026-12-31T12:00:06+00:00",
  "head": {
    "branch_id": "00000000-0000-4000-8000-000000000003",
    "request_id": "00000000-0000-4000-8000-000000000004",
    "run_id": "00000000-0000-4000-8000-000000000005", "parent_execution_id": null,
    "purpose": "answer", "harness_id": "opencode", "run_seq": 7,
    "status": "running", "visible_status": "running", "phase": "active",
    "started_at": "2026-12-31T12:00:00+00:00",
    "finished_at": null, "duration_ms": 6000, "ticking": true,
    "reason_code": null,
    "completed_version_id": null,
    "required_count": 0, "background_count": 0
  },
  "changes": [
    {
      "type": "tool.finished",
      "item_id": "00000000-0000-4000-8000-000000000006", "position": 2, "revision": 2,
      "parent_item_id": null, "agent_id": null,
      "body": {
        "kind": "read",
        "label": "查看预览图", "state": "completed",
        "exit_code": null, "duration_ms": 850, "start_ms": 5150, "end_ms": 6000,
        "detail_revision": 1, "truncated": false
      }
    },
    {
      "type": "image.available",
      "item_id": "00000000-0000-4000-8000-000000000007", "position": 3, "revision": 1,
      "parent_item_id": "00000000-0000-4000-8000-000000000006", "agent_id": null,
      "body": {
        "media_id": "00000000-0000-4000-8000-000000000008",
        "origin": "tool", "slot": 0, "state": "available",
        "mime": "image/png", "width": 800, "height": 600, "bytes": 20318, "has_thumbnail": true
      }
    },
    {
      "type": "text.delta",
      "item_id": "00000000-0000-4000-8000-000000000009", "position": 4, "revision": 1,
      "parent_item_id": null, "agent_id": null,
      "body": {
        "channel": "assistant",
        "append": "按钮已完整显示。"
      }
    }
  ]
}
```

下一批确认文字并结束主回答。`text.closed` 覆盖原段，显示内容不重复。序号 8 标识回答状态，游标 10 标识执行提交。

```json
{
  "type": "timeline.batch", "v": 1,
  "execution_id": "00000000-0000-4000-8000-000000000001",
  "epoch": "00000000-0000-4000-8000-000000000002",
  "from_cursor": 9, "to_cursor": 10,
  "committed_at": "2026-12-31T12:00:07+00:00",
  "head": {
    "branch_id": "00000000-0000-4000-8000-000000000003",
    "request_id": "00000000-0000-4000-8000-000000000004",
    "run_id": "00000000-0000-4000-8000-000000000005", "parent_execution_id": null,
    "purpose": "answer", "harness_id": "opencode", "run_seq": 8,
    "status": "completed", "visible_status": "completed", "phase": "ended",
    "started_at": "2026-12-31T12:00:00+00:00",
    "finished_at": "2026-12-31T12:00:07+00:00", "duration_ms": 7000, "ticking": false,
    "reason_code": null,
    "completed_version_id": "00000000-0000-4000-8000-000000000010",
    "required_count": 0, "background_count": 0
  },
  "changes": [
    {
      "type": "text.closed",
      "item_id": "00000000-0000-4000-8000-000000000009", "position": 4, "revision": 2,
      "parent_item_id": null, "agent_id": null,
      "body": {
        "channel": "assistant",
        "text": "按钮已完整显示。", "closed": true
      }
    },
    {
      "type": "turn.finished"
    }
  ]
}
```

如果顺序为 8、10、10、9，则暂存 10 一次，从 8 请求缺口。9 先到即可应用 9 和缓存的 10。随后 HTTP 返回的 9、10 都丢弃。最终只见一张图、一段文字乙、一条结束记录。若服务端已压缩到 10，则使用快照替换到 10，不能再次执行 9 的追加。

## 协商、快照与补读

本版没有时间线协商字段。下述握手只确认身份和订阅。

### 订阅顺序

1. 沿用 `/api/v1/ws` 的身份校验和分支订阅，统一使用 `v: 1` 批次。所有者任务不再另发 `run.delta/replace`，也没有版本开关。主任务状态、已接受引导、问题附件及其他分支元数据沿用原通道。
2. [网关](../../../app/backend/src/workspaces/realtime.py)先建立分支订阅和订阅代次，再确认订阅。客户端先缓冲后续到达批次，再按[分支同步](../../../app/backend/src/branch_sync.py)读取同一检查点的当前执行和已展示回答。未加载的历史无需全扫。快照读取期间继续缓冲，应用后仅消费较新的连续批次。
3. 分支比较响应直接带 `timelines: Ref[]` 和 `timeline_snapshots: Snapshot[]`，还可带当前分支的 `auto_workspace`。只覆盖本页回答、当前执行和未结后台作业。令牌包含代次和水位，未变项目不重传快照。快照总额最多 512 KiB，超出部分按执行补读。没有时间线的旧回答显示原正文及可用摘要。
4. 主机发布时核对访问身份、执行票据、订阅代次与持久化检查点。保留单帧 16 KiB、队列 512 项与 4 MiB 字节上限，以 UTF-8 实际编码计量。短增量在写入前合并，不能跨语义边界。单批过大则同一事务写入重置标记并只推 `timeline.invalidate`，禁止截断 JSON 或拆开原子终态。慢端超过队列上限沿用 1013 及自动恢复，不阻塞生产者。

### 读取接口

相对 `/api/v1`。沿用当前账号、分支与设备授权，所有读取均不产生模型调用。响应体使用严格类型，原生句柄、真实磁盘路径和持久许可不能充当客户端凭证。

```ts
type Ref = { execution_id: Id, epoch: Id, cursor: Nat, head: Head }
type Item = Key & (
  | { kind: "text", body: TextBody, range: { start_cp: Nat, end_cp: Nat } | null }
  | { kind: "tool", body: ToolBody }
  | { kind: "plan", body: PlanBody }
  | { kind: "agent" | "background", body: JobBody }
  | { kind: "image", body: ImageBody }
  | { kind: "interaction", body: InteractionBody }
  | { kind: "guidance", body: GuidanceBody }
  | { kind: "notice", body: NoteBody }
)
type Snapshot = Ref & { mode: "snapshot", items: Item[], before: Pos | null }
type Delta = {
  mode: "delta", execution_id: Id, epoch: Id, after: Nat, through: Nat,
  head_cursor: Nat, batches: Batch[]
}
type Page = Ref & { mode: "older", items: Item[], before: Pos | null }
type Field = {
  id: string
  label: string
  kind: "single" | "multiple" | "text"
  required: boolean
  choices: { id: string, label: string }[]
}
type InteractionDetail = {
  state: InteractionBody["state"]
  expires_at: At
  can_reply: boolean
  prompt: string
  fields: Field[]
}
type Reply = { operation_id: Id, answers: Record<string, string | string[]> }
```

| 路由 | 参数与返回 |
| --- | --- |
| `GET /executions/{id}/timeline` | 不带参数取 Snapshot。成对传 `epoch, after` 请求 Delta，`after` 为本地已应用的最后游标。每页最多 64 批、未压缩 512 KiB，按提交边界分页。`through` 为本页最后游标，空集等于 `after`。`head_cursor` 为这次读取时服务端水位。`through < head_cursor` 时立即继续 |
| 同一路由的快照回退 | 代次变化、游标超前、缺少保留批次、跨重置标记均返回 Snapshot。首屏按位置从尾部取 64 项，另附当前未结束工具、未决交互、前台依赖、独立任务及必要父项，按 ID 去重后升序。`before` 是连续尾窗最小位置，已经到头时为 null |
| `GET /executions/{id}/timeline?epoch=…&before=…` | 只查 `position < before` 的前 64 条旧项，返回 Page。各页取同一读事务的头和项，返回游标仅用于校验，不推进实时水位。先补齐实时流到该页游标再合并，不用较旧修订覆盖更新项 |
| `GET /executions/{id}/items/{item}/detail` | `revision: Nat` 对应详情版本，`offset: Nat` 默认为 0。返回 `{revision: Nat, command: string 或 null, text: string, next: Nat 或 null, truncated: boolean, diffs: TraceDiff[]}`，偏移为 Unicode 码点，复用[现有 Diff 结构](../../../app/backend/src/development/routes.py)。失效时从新版本起点读取，过期返回 410，保留轻量项 |
| `GET /executions/{id}/media/{media_id}?variant=thumb` | `variant` 取 `thumb` 或 `original`，返回位图字节。GIF 的 `has_thumbnail=false`，内嵌预览取 `original`。只读当前授权且归属匹配的资源，禁止持久缓存。缩略图短时读取失败时沿用只读恢复，结束过期目标的读取。资源生命周期见[图片存取](Harness时间线数据库与迁移.md#图片存取) |
| `GET /executions/{id}/interactions/{interaction_id}` | 返回 InteractionDetail。仅向有权应答的会话交付当前选项。文本输入的 choices 为空数组 |
| `POST /executions/{id}/interactions/{interaction_id}/reply` | 请求 Reply，按已登记字段和选项原值校验。确认后返回 `{interaction_id: Id, state: InteractionBody["state"]}`。同操作重取原结果，另一设备的冲突回复返回 `409 REQUEST_RESOLVED`。回执未知只查询，不重发原生决定 |
| `POST /executions/{id}/jobs/{job_id}/stop` | 请求 `{operation_id: Id}`。仅对当前执行可控的独立后台任务生效，返回 `JobBody`。主回答沿用 `POST /runs/{id}/cancel`，辅助任务按 `POST /executions/{id}/cancel` 传同一操作 ID 并返回 Ref |

根回答文本的 `range` 为同一检查点原始 Markdown 的半开区间 `[start_cp, end_cp)`，单位为 Unicode 码点，其他文本为 null。快照内的文字只覆盖已加载段，有完整回答时按段边界替换其对应视图，禁止再拼到整份正文末尾。用 `run_seq` 对齐正文。无法对齐时取同一检查点的分支内容和快照。旧页未加载的区间可暂按连续正文显示。已加载旧段发生修正时重算后续区间，缺少文本基底时补快照。图片、工具和普通文字都不能触发对该区间逐项取数。

### 客户端合并算法

1. 先校验设备、身份、库、订阅代次、分支、执行和协议。身份失效即丢弃旧帧、终止旧读取。代次不符只能由当前授权的快照确认换代，旧推送不能自行重置新状态。
2. 设 `C` 为已应用游标。`to_cursor ≤ C` 丢弃。`from_cursor = C` 时先在临时状态中按数组顺序合并变更，校验版本和父子关系，再一次性替换视图、head 和游标。失败不能留下已追加的半段文字。终态后仅允许状态机列出的修订。
3. 当前窗口内已存在的项必须接收下一修订，首次新增为 1。对尚未加载的旧项保留最高修订要求，历史读取时补足，不因一次旧工具更新加载整轮。若缺少待追加的文本基底或可操作父项，先补快照。历史页水位早于本地且缺失所需修订时重读该页。
4. `from_cursor > C` 时按游标暂存，同坐标重复只存一份。对同一执行只发一个补读请求，从 `C` 读取并连续排空。首个缺口立即补读。单执行缓冲上限 128 批或 1 MiB，溢出、结构冲突或游标重置时停止追加，保留已读视图，以新快照取代缺口。
5. 断线、切回前台、重新订阅、已获终态提示但本地仍在执行时，读 Ref 并比较水位，能恢复没有后继帧的末尾丢失。网络故障沿用[现有只读恢复](../../../app/frontend/src/stores/run.ts)，退避 1、2、4、8、15 秒封顶，加少量抖动。收到新数据、网络恢复或重新可见即提前核实。无权限或明确删除结束该订阅，不重试写操作。
6. 成功恢复后保留展开状态、选区、输入和阅读位置。不得把浏览器重试、读取快照或延迟显示当作原生任务进展。多端同时在线只在服务端执行一次任务和一次交互裁决。

对应验收见 [HT-04～09、HT-16～19](../../技术验证/Harness统一原生执行与对话时间线验证方案.md#验收矩阵)。
