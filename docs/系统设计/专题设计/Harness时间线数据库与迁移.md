# Harness 时间线数据库与迁移

AC-58 · v1 设计 · **未创建迁移，未改动任何个人库** · [总览](Harness统一原生执行与对话时间线.md) · [公共协议](Harness公共事件协议.md) · [状态机](Harness执行生命周期状态机.md) · [实施任务](../../docs-for-agents/Harness统一原生执行开发清单.md)

基线 `eac43ede` 的个人库头为 [0021](../../../app/backend/migrations/versions/session_messaging.py)，[允许的旧版](../../../app/backend/src/owned_library.py) 为 0013～0020。本方案在个人库增加八张表，暂按 `0022 ← 0021` 说明。编码时重新确认唯一 Alembic head，若已被占用按真实后继编号落地。站点账号库版本保持不变。

## 数据归属

- [runs](../../../app/backend/migrations/versions/initial.py) 继续拥有主回答状态、`seq`、`partial_text` 和 `planned_id`。成功后在原事务创建 `message_versions.body`、关联 `answer_version_id`。未成功时不伪造消息版本。标题、分支摘要和压缩只建执行记录，不建虚构回答。
- 工作区记录只定位来源。自动目录由执行主机按本库目录、工作区 ID 和受控子目录拼出。指定项目用[已有绑定](../../../app/backend/src/development/bindings.py)复核。目录改绑时创建新记录并保留旧归属。客户端不能提交任意路径替换旧目录。
- 快照是执行头、内容块和对应扩展行的当前值。增量表只承担短期重连。删除增量不影响历史顺序。额外大对象走现有 `attachments → attachment_blobs`，避免第二套文件存储或引用计数。
- 所有 `TEXT` 标识均在写入层核对[公共事件类型](Harness公共事件协议.md#一次写入的标识)。时间统一用带 UTC 时区的文本，耗时为整数毫秒。下列 SQL 是设计原型。外键开启，沿用现有 rowid 表与 `trusted_schema=OFF`。JSON 在应用层做严格 Schema 校验，迁移时逐表检查数据不变量。

## 表结构

### 工作区与执行

```sql
CREATE TABLE timeline_workspaces (
    id TEXT PRIMARY KEY NOT NULL,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('auto','bound')),
    binding_id TEXT,
    directory_identity TEXT,
    generation INTEGER NOT NULL CHECK (generation >= 1),
    is_current INTEGER NOT NULL CHECK (is_current IN (0,1)),
    created_at TEXT NOT NULL,
    UNIQUE (branch_id, generation),
    UNIQUE (branch_id, id),
    CHECK ((origin='auto' AND binding_id IS NULL) OR
           (origin='bound' AND binding_id IS NOT NULL))
);
CREATE UNIQUE INDEX timeline_workspace_current
    ON timeline_workspaces(branch_id) WHERE is_current=1;

CREATE TABLE timeline_executions (
    id TEXT PRIMARY KEY NOT NULL,
    request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    branch_id TEXT NOT NULL REFERENCES branches(id) ON DELETE CASCADE,
    workspace_id TEXT NOT NULL,
    run_id TEXT UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
    parent_execution_id TEXT REFERENCES timeline_executions(id) ON DELETE SET NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('answer','title','summary','compression')),
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    harness_id TEXT NOT NULL,
    epoch TEXT NOT NULL,
    cursor INTEGER NOT NULL DEFAULT 0 CHECK (cursor >= 0),
    replay_floor INTEGER NOT NULL DEFAULT 0 CHECK (replay_floor BETWEEN 0 AND cursor),
    run_seq INTEGER CHECK (run_seq >= 0),
    status TEXT NOT NULL CHECK (status IN
        ('queued','running','cancelling','completed','failed','cancelled','interrupted')),
    phase TEXT NOT NULL CHECK (phase IN
        ('queued','starting','active','waiting_user','settling','collecting','cancelling','ended')),
    reason_code TEXT,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    ticking INTEGER NOT NULL DEFAULT 0 CHECK (ticking IN (0,1)),
    last_progress_at TEXT,
    deadline_at TEXT,
    summary_json TEXT NOT NULL,
    UNIQUE (request_id, purpose, attempt),
    FOREIGN KEY (branch_id, workspace_id)
        REFERENCES timeline_workspaces(branch_id, id) ON DELETE CASCADE,
    CHECK ((purpose='answer' AND run_id IS NOT NULL AND run_seq IS NOT NULL) OR
           (purpose<>'answer' AND run_id IS NULL AND run_seq IS NULL)),
    CHECK ((phase='ended') = (status IN ('completed','failed','cancelled','interrupted'))),
    CHECK (phase<>'ended' OR (finished_at IS NOT NULL AND ticking=0))
);
CREATE INDEX timeline_branch ON timeline_executions(branch_id, updated_at, id);
CREATE INDEX timeline_open ON timeline_executions(phase, deadline_at) WHERE phase<>'ended';
CREATE INDEX timeline_parent ON timeline_executions(parent_execution_id);
CREATE INDEX timeline_workspace_use ON timeline_executions(branch_id, workspace_id);
```

`device_id` 是原执行设备的稳定标识，`directory_identity` 是已核实的目录身份描述，不能凭其自动恢复访问。一个真实项目的多条分支可各自指向同一绑定。工作区退役时只撤销 `is_current`，不删除仍有历史引用的行。只有分支彻底删除才级联清理。

`attempt` 为同一请求和用途下的调用序号，包括压缩批次。与一次通信重试无关。主回答须核对 `requests.result_id = run_id`、Run 所在分支和请求目标。准备期摘要归当时存在的来源分支和工作区。禁止跨库或循环父子引用。`status/run_seq` 在主回答上是同事务检查点副本，冲突时以原 Run 核实并重建。`visible_status/completed_version_id` 按 Run 和取消标记取得，不另写一套。`summary_json` 保存版本化计数和已确认改动摘要，必需及独立任务数从作业行派生。持久时间用于恢复核对，不能拿上次进程的单调时钟值跨重启累加。

### 内容、作业与交互

```sql
CREATE TABLE timeline_items (
    execution_id TEXT NOT NULL REFERENCES timeline_executions(id) ON DELETE CASCADE,
    item_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 1),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    kind TEXT NOT NULL CHECK (kind IN
        ('text','tool','plan','agent','background','image','interaction','guidance','notice')),
    parent_item_id TEXT,
    agent_id TEXT,
    start_cp INTEGER,
    end_cp INTEGER,
    body_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (execution_id, item_id),
    UNIQUE (execution_id, position),
    FOREIGN KEY (execution_id, parent_item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE,
    CHECK (parent_item_id IS NULL OR parent_item_id<>item_id),
    CHECK ((start_cp IS NULL AND end_cp IS NULL) OR
           (kind='text' AND start_cp IS NOT NULL AND end_cp IS NOT NULL
            AND start_cp>=0 AND end_cp>=start_cp))
);
CREATE INDEX timeline_children ON timeline_items(execution_id, parent_item_id, position);

CREATE TABLE timeline_jobs (
    job_id TEXT PRIMARY KEY NOT NULL,
    execution_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    owner_generation INTEGER NOT NULL CHECK (owner_generation >= 1),
    source_key TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('required','independent','checking')),
    previous_role TEXT CHECK (previous_role IN ('required','independent')),
    state TEXT NOT NULL CHECK (state IN
        ('running','waiting_user','stopping','completed','failed','cancelled','interrupted','unconfirmed')),
    reason_code TEXT,
    last_progress_at TEXT,
    check_until TEXT,
    deadline_at TEXT,
    ended_at TEXT,
    UNIQUE (execution_id, item_id),
    UNIQUE (execution_id, owner_generation, source_key),
    FOREIGN KEY (execution_id, item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE
);
CREATE INDEX timeline_job_state ON timeline_jobs(execution_id, role, state);
CREATE INDEX timeline_job_due ON timeline_jobs(state, deadline_at);

CREATE TABLE timeline_interactions (
    interaction_id TEXT PRIMARY KEY NOT NULL,
    execution_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('permission','question','form','plan')),
    state TEXT NOT NULL CHECK (state IN ('open','answered','denied','expired','withdrawn')),
    expires_at TEXT NOT NULL,
    resolved_at TEXT,
    UNIQUE (execution_id, item_id),
    FOREIGN KEY (execution_id, item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE
);
CREATE INDEX timeline_requests_due ON timeline_interactions(state, expires_at);
```

- `position` 严格递增分配，已有项不重排，父项必须存在且在子项之前。`body_json` 对应[内容块](Harness公共事件协议.md#内容块)的轻量展示字段。作业、交互和媒体的可变状态只存在各自表，内容块仅留标签等未在扩展表表示的字段。每次改变扩展行都在同一事务提升内容块修订，检查类别与对应行一一匹配。
- 根回答文本段只存 `channel/closed` 和原始 Markdown 的半开区间 `[start_cp, end_cp)`，查询时从对应检查点切片。按位置拼接必须精确等于整份原文。修正旧段时同事务移动后续区间，未改变的展示正文不必重发。其他可见文字用有界正文，辅助任务只持久化允许展示的摘要和结果引用。引导复用 `run_guidance`，不能将实时投影当作执行凭据。
- `source_key` 只保存不可用于调用的关联标识。进程句柄、原生授权、完整命令输出、Diff、私密推理、表单答案和登录资料不能落入本组表。作业 `checking` 记录此前角色和核对期限。交互可答字段留在原生调用的内存上下文，丢失上下文时将记录置 withdrawn。

### 批次、去重和媒体

```sql
CREATE TABLE timeline_batches (
    execution_id TEXT NOT NULL REFERENCES timeline_executions(id) ON DELETE CASCADE,
    epoch TEXT NOT NULL,
    cursor INTEGER NOT NULL CHECK (cursor >= 1),
    committed_at TEXT NOT NULL,
    payload_json TEXT,
    byte_count INTEGER NOT NULL CHECK (byte_count BETWEEN 0 AND 16384),
    PRIMARY KEY (execution_id, epoch, cursor),
    CHECK ((payload_json IS NULL) = (byte_count=0))
);
CREATE INDEX timeline_batch_age ON timeline_batches(committed_at);

CREATE TABLE timeline_receipts (
    execution_id TEXT NOT NULL REFERENCES timeline_executions(id) ON DELETE CASCADE,
    scope TEXT NOT NULL CHECK (scope IN ('input','source','reply','stop','cancel','finish')),
    operation_key TEXT NOT NULL,
    target_id TEXT,
    state TEXT NOT NULL CHECK (state IN ('claimed','confirmed','unknown')),
    result_code TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (execution_id, scope, operation_key)
);
CREATE UNIQUE INDEX timeline_one_decision ON timeline_receipts(execution_id, target_id)
    WHERE scope='reply';
CREATE UNIQUE INDEX timeline_one_finish ON timeline_receipts(execution_id)
    WHERE scope='finish';

CREATE TABLE timeline_media (
    media_id TEXT PRIMARY KEY NOT NULL,
    execution_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('tool','assistant','generated')),
    slot INTEGER NOT NULL CHECK (slot >= 0),
    state TEXT NOT NULL CHECK (state IN ('pending','available','missing','expired','rejected')),
    original_id TEXT REFERENCES attachments(id),
    thumb_id TEXT REFERENCES attachments(id),
    width INTEGER CHECK (width > 0),
    height INTEGER CHECK (height > 0),
    created_at TEXT NOT NULL,
    expires_at TEXT,
    UNIQUE (execution_id, item_id),
    FOREIGN KEY (execution_id, item_id)
        REFERENCES timeline_items(execution_id, item_id) ON DELETE CASCADE,
    CHECK (state<>'available' OR (original_id IS NOT NULL AND width IS NOT NULL AND height IS NOT NULL)),
    CHECK (state NOT IN ('expired','rejected') OR (original_id IS NULL AND thumb_id IS NULL))
);
CREATE INDEX timeline_media_gc ON timeline_media(state, expires_at);
CREATE INDEX timeline_media_original ON timeline_media(original_id);
CREATE INDEX timeline_media_thumb ON timeline_media(thumb_id);
```

每个图片槽位对应一个 image 内容块。写入器在同一事务按来源父项和 slot 查找，重复通知修订原项。无父项的助手图按消息、段和 slot 关联。图片 MIME、大小及缩略图可用性由附件与 Blob 行读取。禁止根据同名文件覆盖历史版本。

## 写入、快照与压缩

1. 一个执行只有一个有序写入器。重查库代次、请求、执行身份及来源归属。在短事务中按旧 `epoch/cursor` 比较更新。先归并内容与回执、刷新作业和统计，再提交批次与新水位。比较失败时整批回滚，重新读取已确认状态。发生冲突不得再次调用原生工具。
2. `timeline_receipts` 的 `operation_key` 由调用方操作 ID、原生事件稳定坐标或内部唯一结束键生成，不用正文相似度判重。回复必须填写 `target_id=interaction_id`，对同一请求只认领一次。先提交 claimed，再发送外部动作，明确回执写 confirmed，失联写 unknown。结果不明仅允许查询。无稳定标识的连续文本按有序通道处理，不能跨连接猜测续接。
3. 沿用[调度检查点](../../../app/backend/src/scheduler.py)合并纯文本，默认最多约 200 ms。工具边界、用户交互、结束和取消前冲刷。`run.seq`、正文、引导位置、时间线水位在同一提交中推进，确认后才发布。超出 16 KiB 的批次写 `payload_json=NULL, byte_count=0`，网关发送重置通知。读取遇到该标记即返回一致快照。
4. 主回答收尾将 [commands.finish](../../../app/backend/src/commands.py) 的版本、文件、未读、引导及队列写入，与 `scope=finish` 回执、残留项收尾、计时和最后批次纳入同一事务。排队取消、撤权、重启中断和迟到撤销也要同步更新投影。当前状态已经提交但发送失败由游标恢复，不重做业务操作。
5. 建议增量保留最近 512 批，单执行最多 2 MiB 且最长 24 小时，任一边界触发都只裁最旧连续前缀。删除至游标 N 时同事务设置 `replay_floor=N`，`after=N` 仍可续读。当 `after < replay_floor`、代次不符或水位超前时回退快照。增量裁剪不删除内容块和终态回执。换代后从新快照建立水位，旧代次不能继续写入。
6. 协议对应的详细输出只保留在有界活动缓存，沿用[步骤限长](../../../app/backend/src/development/trace.py)。回收时保留轻量摘要，读详情返回过期。不能把完整输出复制进批次或通知。已结清的原生事件收据可在执行终态、所有相关后台作业结束且无可重放来源后随增量裁剪。派发、应答、停止和结束收据保留至所属执行删除。

## 图片存取

沿用[附件对象](../../../app/backend/src/attachments.py)、[回答文件复制](../../../app/backend/src/answer_files.py)和[容量核算](../../../app/backend/src/workspaces/capacity.py)。过程预览是独立引用。用户上传、工作文件或成品即使字节相同，也各自保持可验证的用途。

| 环节 | v1 规则 |
| --- | --- |
| 接收 | 只接收当前执行的原生图片块或已核实可读的文件引用。路径由执行端按授权根和文件身份打开，拒绝链接替换、目录或不稳定对象。文本中的远程 URL 不自动抓取。先登记 pending 占位，再异步读取 |
| 校验 | 仅接受 PNG、JPEG、WebP。建议预览副本每张至多 8 MiB，单执行最多 32 个槽位、64 MiB 原图，像素沿用 4000 万上限。先计解码前后长度，核对真实格式和尺寸，再受限解码。更小的原生通道帧上限仍有效，不能因为允许 8 MiB 图片就无限放大协议行缓冲 |
| 生成缩略图 | 建议长边至多 480 px，保留比例、不放大，重新编码、移除元数据，最多 256 KiB。缩略图失败保留已验证原图，显示可点击占位。无可用解码器或格式不符时拒绝预览，不影响回答 |
| 落盘 | 原图及可选缩略图写入当前库的受控临时区，先登记容量并计算内容标识，按固定顺序取现有对象锁，复用健康对象或原子发布新对象，再在事务内建立独立附件行和媒体引用。事务结束前保持对象保护。失败仅清理本次新建且无其他引用的对象 |
| 发布 | 写入 available 和尺寸、更新对应项及批次。图片仍在生成时不发伪造 URL。派生缩略图可在回答结束后就位。取件按当前账号、库、分支、执行和媒体 ID 联合核对。返回明确位图类型、禁止 MIME 嗅探和持久缓存。读者持有对象租约，结束后释放 |
| 失效 | 原始资料不足或校验失败置 rejected。已记录的对象丢失或损坏置 missing，不能退回读取磁盘上的同名文件。有相同内容标识且经过完整校验的副本才允许修复。已回收为 expired。授权失败不泄露资源存在性 |

**保存与清理建议**　活跃执行和仍需交付的文件不因预览期限被回收。纯过程图自所属执行结束和图片就绪两者中较晚的时刻起保存 30 天，写入 `expires_at`。独立后台作业的图片以该作业结束为准。已作为成品发布的文件仍按回答版本保留。预览过期释放过程副本及缩略图引用，若同版成品仍可取，界面保留独立成品入口。删除时间线不能删除仍被引用的文件。

### 回收顺序

1. 复用启动清理和既有维护时机，按 `timeline_media_gc` 索引每批最多取 100 个到期项。短事务内复核期限、状态与引用，清空 `original_id/thumb_id`，标记 expired，推进修订与游标。彻底删除分支时在同一删除事务级联清理，处于可撤销删除期的分支不作永久清理。撤权只收回访问，不提前删除本人历史。
2. 修改 [cleanup_orphans](../../../app/backend/src/records.py) 的引用集合。两种媒体外键都必须参与检查，避免误删或外键失败。先删确无引用的附件行，再将无附件引用的 Blob 标记 `pending_delete`。不能只在 Blob 层判断引用。旧 schema 校验阶段不查询尚不存在的表。
3. 提交后调用 [gc_pending_blobs](../../../app/backend/src/attachments.py)。沿用对象锁、备份暂停和读取租约，删除前再次检查零引用。文件删除失败保留待清状态，下次维护重试。禁止删除来源工程、外部目录或仍被成品、上传、草稿、排队问题、引导、工作版本引用的 Blob。
4. 重启时处理遗留 pending 和未提交临时文件，已落盘但无引用的对象由原有扫描处理。还原中的库不参与回收。配额不足时优先处理已到期资源，仍不足就跳过本次过程预览并保留提示，不能静默删除未过期成品。

## 迁移、备份与回退

| 步骤 | 修改入口和验证依据 |
| --- | --- |
| 1　确定版本 | 在[个人库迁移目录](../../../app/backend/migrations/versions/)新增一个后继版本，创建表和索引，旧表不重写。把原头加入 LEGACY，保留原结构指纹。新指纹从空库按完整迁移链生成，包含索引和触发器，不手填未验证值 |
| 2　校验源库 | [owned_library](../../../app/backend/src/owned_library.py) 同步更新 `VERSION/LEGACY/_SCHEMAS`、表集合、`_validate/_digest/_clean` 和恢复规则。将「版本等于最新」换成按已知版本集合判断。0017 起含队列，0018 起引导有偏移，0020 起保留项目颜色，0021 起包含三张跨会话表，只有新版本才含时间线。保留 0013 专用设置转换 |
| 3　暂存升级 | [workspaces/upgrade.py](../../../app/backend/src/workspaces/upgrade.py) 在受控副本完成迁移。旧版时间线按空集合参与前后语义对比，不回填历史事件。不改变旧问题、锚点、会话来源、已发送序号和成品引用。核对结构指纹、所有权、外键、完整性和投影摘要，全部通过后才原子启用 |
| 4　读取旧数据 | 无时间线时读取 `requests.execution_json.development.summary`、原始正文及原有 `settings['answer-files:' + version_id]` 的 out、work、warnings。历史不推断工具位置。首次续问按指定版本初始化自动工作区，按请求去重。真实项目只核实绑定。原任务正在执行时不得切换运行器 |
| 5　快照和备份 | [维护备份](../../../app/backend/src/maintenance.py) 与[个人库备份](../../../app/backend/src/owned_backups.py) 沿用附件引用、租约及缺件清单。工作区只备份版本化文件和绑定描述。快照先将活动执行按中断规则规范化，再计算预期摘要。批次是可重建缓存，备份副本清空并令 `replay_floor=cursor`。运行中的队列、作业、临时许可和可执行句柄不得转成恢复后的执行指令 |
| 6　恢复 | 同时核对[整机恢复](../../../app/backend/src/site_recovery/)及个人恢复。恢复后换库代次与事件 epoch，旧游标失效，原活动项改为中断或未确认，交互撤销。旧主机工作区身份失效时不直接绑定到同名目录。恢复只读历史，不重放、不拉起后台服务 |
| 7　回退 | 副本校验或替换失败按升级日志恢复原库。切换前已有任务沿原实现收尾。新库已写入数据时保留现场，应用内停用新执行入口只能影响后续受理。旧二进制需要匹配的离线备份，禁止直接降版本号、删除新表或以旧库覆盖新提交 |

**摘要对比的边界**　保留历史 ID、原始正文、块位置和修订、父子关系、引用、最终结果与收据。仅对明确的恢复转换做相同规范化，包括临时批次裁剪、换代、未完执行中断及其相关计时和交互。迁移前后两侧都按同一规则生成期望值，禁止把整张新增表加入忽略清单。备份内缺图沿现有缺件流程处理，不能影响正文恢复。[项目导出](../../../app/backend/src/project_export.py)默认沿用原问答和已交付文件，不自动附加过程图、内部路径、工具原文或凭据。

**验证重点**　新库、0021 含跨会话记录、0017 含排队、0013 旧设置、已有同名图但内容变化、相同 Blob 多处引用、读图时删除、备份中断、恢复后旧游标及回退。优先扩展[个人库](../../../app/backend/tests/test_owned_library.py)、[附件引用](../../../app/backend/tests/test_attachments_db.py)、[回答文件](../../../app/backend/tests/test_answer_files.py)和[备份](../../../app/backend/tests/test_backup_v2.py)的现有样本。验收对应 HT-04、HT-09、HT-15、HT-18～20。
