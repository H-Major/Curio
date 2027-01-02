import {mockAccount, mockHarness} from './accountHarness';
import {
  NORMALIZATION_VERSION,
  codePointLength,
  anchorTextFromMarkdown,
  sliceByCodePoints,
  utf16OffsetToCodePointOffset,
} from '@/engine/textModel';
import type {
  AnchorRecord,
  AttachmentAvailability,
  AttachmentPreviewKind,
  BackupRecord,
  BranchNodeSummary,
  CapabilitiesResponse,
  DraftRecord,
  AccountSettings,
  HistoricalTurn,
  MessageVersionDetail,
  QuotaUsage,
  RunSnapshot,
  SessionLabel,
  TreeSummary,
  UnreadKind,
  UsageSnapshot,
} from '@/types/api';

export interface MockBlobRecord {
  id: string;
  size_bytes: number;
  media_type: string;
  availability: AttachmentAvailability;
  text_content?: string;
  base64_content?: string;
}

export interface MockAttachmentRecord {
  attachment_id: string;
  blob_id: string;
  name: string;
  extension: string;
  media_type: string;
  size_bytes: number;
  preview_kind: AttachmentPreviewKind;
  created_at: string;
}

export interface MockQuestionFilesRecord {
  attachment_ids: string[];
  focus_attachment_ids: string[];
}

export interface MockTurnRecord {
  path_spans?: import('@/lib/pathSpans').PathSpan[];
  previous_questions?: Record<string, Pick<MockTurnRecord,
    'question_version_id' | 'question_text' | 'question_created_at' | 'path_spans'>>;
  question_message_id: string;
  question_version_id: string;
  question_text: string;
  question_created_at: string;
  active_answer_version_id: string | null;
  answer_version_ids: string[];
}

export interface MockBranchRecord {
  origin?: 'harness_switch';
  summary_turns?: number;
  harness_id?: string | null;
  next_model?: string | null;
  next_effort?: string | null;
  preference_revision?: number;
  id: string;
  tree_id: string;
  parent_branch_id: string | null;
  source_anchor_id: string | null;
  title: string;
  depth: number;
  session_generation: number;
  created_at: string;
  updated_at: string;
  turns: MockTurnRecord[];
  active_run_id: string | null;
  last_visible_status: RunSnapshot['visible_status'] | null;
  event_version?: number;
  read_version?: number;
  todo?: boolean;
  unread_kind?: UnreadKind | null;
}

export interface MockTreeRecord {
  summary: TreeSummary;
  branch_ids: string[];
}

export interface MockDbState {
  references?: Record<string, string[]>;
  sharedSessions?: Record<string, (SessionLabel | string)[]>;
  queues?: import('./questionQueue').Queues;
  openCodeEfforts?: Record<string, string[]>;
  catalog?: import('./catalog').MockCatalog;
  trees: Record<string, MockTreeRecord>;
  branches: Record<string, MockBranchRecord>;
  versions: Record<string, MessageVersionDetail>;
  historical_subsequent: Record<string, HistoricalTurn[]>;
  anchors: Record<string, AnchorRecord>;
  runs: Record<string, RunSnapshot>;
  usage_by_branch: Record<string, { generation: number; seq: number; remaining_percent: number | null }>;
  quotaByPool?: Record<string, QuotaUsage>;
  quota: {
    pool_id: string;
    seq: number;
    five_hour_percent: number | null;
    week_percent: number | null;
  };
  settings: AccountSettings;
  capabilities: CapabilitiesResponse;
  blobs: Record<string, MockBlobRecord>;
  attachments: Record<string, MockAttachmentRecord>;
  drafts: Record<string, DraftRecord>;
  question_files_by_qv: Record<string, MockQuestionFilesRecord>;
  backups: Array<{
    record: BackupRecord;
    snapshot: Omit<MockDbState, 'backups'>;
  }>;
}

function buildAnchor(
  id: string,
  version: MessageVersionDetail,
  exactText: string,
  childBranchId: string,
  childBranchTitle: string,
  createdAt: string,
): AnchorRecord {
  const norm = version.normalized_text;
  const utf16Idx = norm.indexOf(exactText);
  const startOffset = utf16Idx >= 0 ? utf16OffsetToCodePointOffset(norm, utf16Idx) : 0;
  const endOffset = startOffset + codePointLength(exactText);
  const prefix = sliceByCodePoints(norm, Math.max(0, startOffset - 12), startOffset);
  const suffix = sliceByCodePoints(norm, endOffset, endOffset + 12);
  return {
    id,
    message_version_id: version.id,
    start_offset: startOffset,
    end_offset: endOffset,
    exact_text: exactText,
    prefix,
    suffix,
    normalization_version: NORMALIZATION_VERSION,
    child_branch_id: childBranchId,
    child_branch_title: childBranchTitle,
    created_at: createdAt,
  };
}

function makeVersion(params: {
  id: string;
  message_id: string;
  branch_id: string;
  version_index: number;
  raw_text: string;
  model: string | null;
  effort: string | null;
  search_enabled?: boolean;
  status?: MessageVersionDetail['status'];
  run_id?: string | null;
  created_at: string;
}): MessageVersionDetail {
  return {
    id: params.id,
    message_id: params.message_id,
    branch_id: params.branch_id,
    role: 'assistant',
    version_index: params.version_index,
    raw_text: params.raw_text,
    normalized_text: anchorTextFromMarkdown(params.raw_text),
    normalization_version: NORMALIZATION_VERSION,
    model: params.model,
    effort: params.effort,
    search_enabled: params.search_enabled ?? true,
    status: params.status ?? 'completed',
    error: null,
    run_id: params.run_id ?? null,
    created_at: params.created_at,
    anchors: [],
  };
}

const ALL_TARGET_FILE_EXTENSIONS = [
  'txt',
  'md',
  'json',
  'xml',
  'yaml',
  'yml',
  'csv',
  'tsv',
  'xlsx',
  'xls',
  'docx',
  'doc',
  'pptx',
  'ppt',
  'pdf',
  'png',
  'jpg',
  'jpeg',
  'webp',
  'py',
  'ts',
];

const NATIVE_IMAGE_EXTENSIONS = ['png', 'jpg', 'jpeg', 'webp'];

export function createDefaultCapabilities(): CapabilitiesResponse {
  return {
    harness_id: 'codex',
    connection_status: 'connected',
    connection_message: '本地 Codex 连接组件已就绪',
    auth_status: 'authenticated',
    auth_account: 'codex-local@curio.dev',
    default_model: 'gpt-6-luna',
    default_effort: 'low',
    models: [
      {
        id: 'gpt-6-luna',
        label: 'GPT-6 Luna',
        supports_effort: true,
        efforts: [
          { value: 'low', label: '低（Low）' },
          { value: 'medium', label: '中（Medium）' },
          { value: 'high', label: '高（High）' },
        ],
        effort_disabled_reason: null,
        available: true,
        files: {
          vision: true,
          native_image_extensions: [...NATIVE_IMAGE_EXTENSIONS],
          readable_extensions: [...ALL_TARGET_FILE_EXTENSIONS],
        },
      },
      {
        id: 'gpt-5.4',
        label: 'GPT-5.4 Pro',
        supports_effort: true,
        efforts: [
          { value: 'minimal', label: '极速（Minimal）' },
          { value: 'medium', label: '中（Medium）' },
          { value: 'high', label: '高（High）' },
        ],
        effort_disabled_reason: null,
        available: true,
        files: {
          vision: true,
          native_image_extensions: [...NATIVE_IMAGE_EXTENSIONS],
          readable_extensions: [...ALL_TARGET_FILE_EXTENSIONS],
        },
      },
      {
        id: 'codex-mini-fast',
        label: 'Codex Mini Fast',
        supports_effort: false,
        efforts: [],
        effort_disabled_reason: '该模型不支持调节思考强度，将按模型默认行为运行。',
        available: true,
        files: {
          vision: false,
          native_image_extensions: [],
          readable_extensions: [
            'txt',
            'md',
            'json',
            'xml',
            'yaml',
            'yml',
            'csv',
            'tsv',
            'py',
            'ts',
            'pdf',
            'docx',
            'pptx',
            'xlsx',
          ],
        },
      },
      {
        id: 'gpt-legacy-offline',
        label: 'GPT Legacy (已下线测试项)',
        supports_effort: true,
        efforts: [{ value: 'medium', label: '中（Medium）' }],
        effort_disabled_reason: null,
        available: false,
        files: {
          vision: false,
          native_image_extensions: [],
          readable_extensions: [],
        },
      },
    ],
    supported_usage_fields: {
      context: true,
      five_hour: true,
      week: true,
    },
    files: {
      enabled: true,
      max_new_files: 10,
      max_file_bytes: 104_857_600,
      reader_ready: true,
      ocr_ready: true,
      read_events: false,
      extensions: [...ALL_TARGET_FILE_EXTENSIONS, 'gif', 'mp4', 'mov', 'zip'],
      source_extensions: ['py', 'ts'],
    },
    checked_at: '2026-12-14T00:00:00.000Z',
  };
}


export function createSeedState(): MockDbState {
  const t0 = '2026-12-13T09:00:00.000Z';
  const t1 = '2026-12-13T09:05:00.000Z';
  const t2 = '2026-12-13T09:12:00.000Z';
  const t3 = '2026-12-13T09:20:00.000Z';
  const t4 = '2026-12-13T09:28:00.000Z';
  const t5 = '2026-12-13T09:35:00.000Z';
  const t6 = '2026-12-13T09:42:00.000Z';

  // Tree 1: 7 层深递归对话树（验证无限缩进横向滚动 + 超 4 层折叠面包屑 + 重叠锚点 + 历史只读版本 + 锚点定位失效降级）
  const rootAnswer1Raw = [
    '在理解现代编程语言的执行机制时，递归不仅仅是一种语法技巧 🌱，更直接关联到编译器的核心设计。',
    '',
    '通常我们需要同时关注三个关键环节：**尾调用优化（TCO）与栈帧复用**、**抽象语法树（AST）** 的中间表示变换，以及运行时栈空间的复杂度控制。',
    '',
    '对于分治型递归算法，其时间复杂度常通过主定理表达，例如归并排序满足 $T(n) = 2T(n/2) + O(n)$，展开后得到：',
    '',
    '$$T(n) = \\Theta(n \\log n)$$',
    '',
    '```ts',
    'function factorialTail(n: number, acc = 1): number {',
    '  if (n <= 1) return acc;',
    '  return factorialTail(n - 1, n * acc);',
    '}',
    '```',
    '',
    '下面的流程图展示了递归调用在编译期如何被识别并改写为循环跳转：',
    '',
    '```mermaid',
    'flowchart LR',
    '  A["源码解析 (AST)"] --> B["尾位置检测"]',
    '  B -->|"是尾调用"| C["栈帧复用 / 跳转"]',
    '  B -->|"非尾调用"| D["常规压栈"]',
    '```',
    '',
    '你可以在任意普通文本片段中划选概念，例如对「尾调用优化」或「抽象语法树（AST）」继续递归追问。',
  ].join('\n');

  const vRootA1 = makeVersion({
    id: 'v-root-a1',
    message_id: 'm-root-q1',
    branch_id: 'b-root',
    version_index: 1,
    raw_text: rootAnswer1Raw,
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t0,
  });

  const vRootA2V1 = makeVersion({
    id: 'v-root-a2-v1',
    message_id: 'm-root-q2',
    branch_id: 'b-root',
    version_index: 1,
    raw_text:
      '【旧版回答】如果不做尾调用优化，每一次递归调用都会分配一个新的调用栈帧，深度过大时会触发栈溢出（Stack Overflow）。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t1,
  });

  const vRootA2V2 = makeVersion({
    id: 'v-root-a2-v2',
    message_id: 'm-root-q2',
    branch_id: 'b-root',
    version_index: 2,
    raw_text:
      '【当前版本回答】未启用尾调用优化时，每次递归调用都需要压入返回地址、局部变量与保存寄存器，空间复杂度为 $O(n)$。当需要兼顾调试堆栈可读性时，许多运行时（如 V8 默认配置）会选择保留完整栈帧而非强制启用 TCO（可对照参考实现 [tco_examples.py 第 1-4 行](#ct-file/550e8400-e29b-41d4-a716-446655440001?line_start=1&line_end=4)）。',
    model: 'gpt-5.4',
    effort: 'medium',
    created_at: t2,
  });

  const vRootHistA3 = makeVersion({
    id: 'v-root-hist-a3',
    message_id: 'm-root-hist-q3',
    branch_id: 'b-root',
    version_index: 1,
    raw_text:
      '这是仅属于旧版回答（v1）之后的原第三轮回答。在第二轮重新生成后，原第二轮与本轮一并转为只读历史记录，不可继续追问或划词建分支。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t1,
  });

  const vTcoA1 = makeVersion({
    id: 'v-tco-a1',
    message_id: 'm-tco-q1',
    branch_id: 'b-tco',
    version_index: 1,
    raw_text:
      '尾调用优化的核心在于：**栈帧与活动记录**在函数即将返回前已经不再需要旧的局部变量。编译器将调用指令 `CALL` 替换为无条件跳转 `JMP`，从而实现常数空间开销。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t1,
  });

  const vTcoFrameA1 = makeVersion({
    id: 'v-tco-frame-a1',
    message_id: 'm-tco-frame-q1',
    branch_id: 'b-tco-frame',
    version_index: 1,
    raw_text:
      '当多个子分支源自父回答中相互重叠的文本区间时，Curio 会按区间端点拆分成互不重叠的高亮段，并在末端展示角标数字，点击即可在多个关联子分支间自由选择跳转。',
    model: 'gpt-6-luna',
    effort: 'medium',
    created_at: t2,
  });

  const vAstA1 = makeVersion({
    id: 'v-ast-a1',
    message_id: 'm-ast-q1',
    branch_id: 'b-ast',
    version_index: 1,
    raw_text:
      '抽象语法树（AST）去除了源码中的括号与分隔符等语法糖，直接保留表达式的层次语义，方便编译器执行语义分析、控制流图构建和尾位置检测。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t2,
  });

  const vStackA1 = makeVersion({
    id: 'v-stack-a1',
    message_id: 'm-stack-q1',
    branch_id: 'b-stack',
    version_index: 1,
    raw_text:
      '活动记录（Activation Record）包含参数区、返回地址、动态链和溢出槽。进入后端优化阶段后，编译器会优先通过**寄存器分配**减少对内存栈槽的读写次数。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t2,
  });

  const vRegA1 = makeVersion({
    id: 'v-reg-a1',
    message_id: 'm-reg-q1',
    branch_id: 'b-reg',
    version_index: 1,
    raw_text:
      '经典后端将寄存器分配抽象为冲突图上的**图着色算法**（Chaitin-Briggs）：若两个虚拟变量的活跃区间重叠，则在冲突图中连边，尝试用 $K$ 个物理寄存器着色。',
    model: 'gpt-6-luna',
    effort: 'medium',
    created_at: t3,
  });

  const vGraphA1 = makeVersion({
    id: 'v-graph-a1',
    message_id: 'm-graph-q1',
    branch_id: 'b-graph',
    version_index: 1,
    raw_text:
      '当冲突图中所有节点的度数都大于等于物理寄存器数 $K$ 时，需要触发**启发式溢出策略**，挑选循环嵌套最浅、访问成本最低的变量溢写到栈内存。',
    model: 'gpt-6-luna',
    effort: 'medium',
    created_at: t4,
  });

  const vSpillA1 = makeVersion({
    id: 'v-spill-a1',
    message_id: 'm-spill-q1',
    branch_id: 'b-spill',
    version_index: 1,
    raw_text:
      '对于 JIT 即时编译器而言，图着色的二次时间开销往往偏高，因此常引入**线性扫描对比**，按活跃区间起点排序在 $O(n \\log n)$ 时间内完成快速寄存器分配。',
    model: 'gpt-5.4',
    effort: 'medium',
    created_at: t5,
  });

  const vLinearA1 = makeVersion({
    id: 'v-linear-a1',
    message_id: 'm-linear-q1',
    branch_id: 'b-linear',
    version_index: 1,
    raw_text:
      '这里是第 7 层分支！你可以在侧栏横向滚动查看完整层级，也可以点击顶部路径中的 `…` 一键跳回任意上级对话。',
    model: 'gpt-5.4',
    effort: 'medium',
    created_at: t6,
  });

  const vBrokenA1 = makeVersion({
    id: 'v-broken-a1',
    message_id: 'm-broken-q1',
    branch_id: 'b-broken-anchor',
    version_index: 1,
    raw_text:
      '这个分支用于演示定位降级提示：点击顶部「返回上级对话」后，因为原引用文字在父回答中已无法精确匹配，页面会显示原始引文和「无法精确定位原文」提示。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t3,
  });

  // Tree 2: 第二棵树
  const vRaftRootA1 = makeVersion({
    id: 'v-raft-root-a1',
    message_id: 'm-raft-q1',
    branch_id: 'b-raft-root',
    version_index: 1,
    raw_text:
      'Raft 将分布式共识拆解为三个清晰子问题：**领导者选举**、**日志复制**和**安全性约束**。通过强领导者模型与随机选举超时，大幅降低了理解与工程实现的复杂度。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t2,
  });

  const vRaftElecA1 = makeVersion({
    id: 'v-raft-elec-a1',
    message_id: 'm-raft-elec-q1',
    branch_id: 'b-raft-election',
    version_index: 1,
    raw_text:
      '当 Follower 在选举超时窗口内未收到 Leader 心跳，会自增任期号 `currentTerm` 并转为 Candidate，向集群广播 `RequestVote` RPC。获得超过半数选票即成为新 Leader。',
    model: 'gpt-6-luna',
    effort: 'low',
    created_at: t3,
  });

  // 构造精确码点锚点（含重叠区间与失效降级示例）
  const ancTco = buildAnchor('anc-tco', vRootA1, '尾调用优化', 'b-tco', '尾调用优化原理', t1);
  const ancTcoFrame = buildAnchor(
    'anc-tco-frame',
    vRootA1,
    '尾调用优化（TCO）与栈帧复用',
    'b-tco-frame',
    '栈帧复用与重叠选区示例',
    t2,
  );
  const ancAst = buildAnchor('anc-ast', vRootA1, '抽象语法树（AST）', 'b-ast', '抽象语法树变换', t2);
  const ancStack = buildAnchor('anc-stack', vTcoA1, '栈帧与活动记录', 'b-stack', '栈帧与活动记录', t2);
  const ancReg = buildAnchor('anc-reg', vStackA1, '寄存器分配', 'b-reg', '寄存器分配基础', t3);
  const ancGraph = buildAnchor('anc-graph', vRegA1, '图着色算法', 'b-graph', '图着色冲突图', t4);
  const ancSpill = buildAnchor('anc-spill', vGraphA1, '启发式溢出策略', 'b-spill', '启发式溢出策略', t5);
  const ancLinear = buildAnchor('anc-linear', vSpillA1, '线性扫描对比', 'b-linear', '线性扫描与 JIT 权衡', t6);

  // 故意构造一个定位失效的锚点（验证 AC-07 定位降级，不猜测高亮）
  const ancBroken: AnchorRecord = {
    id: 'anc-broken',
    message_version_id: vTcoA1.id,
    start_offset: 999,
    end_offset: 1012,
    exact_text: '已漂移的旧版术语引用片段',
    prefix: '不存在的前文',
    suffix: '不存在的后文',
    normalization_version: NORMALIZATION_VERSION,
    child_branch_id: 'b-broken-anchor',
    child_branch_title: '定位失效降级示例',
    created_at: t3,
  };

  const ancRaftElec = buildAnchor(
    'anc-raft-elec',
    vRaftRootA1,
    '领导者选举',
    'b-raft-election',
    '领导者选举与随机超时',
    t3,
  );

  // 挂载锚点到对应版本
  vRootA1.anchors = [ancTco, ancTcoFrame, ancAst];
  vTcoA1.anchors = [ancStack, ancBroken];
  vStackA1.anchors = [ancReg];
  vRegA1.anchors = [ancGraph];
  vGraphA1.anchors = [ancSpill];
  vSpillA1.anchors = [ancLinear];
  vRaftRootA1.anchors = [ancRaftElec];

  const versions: Record<string, MessageVersionDetail> = {
    [vRootA1.id]: vRootA1,
    [vRootA2V1.id]: vRootA2V1,
    [vRootA2V2.id]: vRootA2V2,
    [vRootHistA3.id]: vRootHistA3,
    [vTcoA1.id]: vTcoA1,
    [vTcoFrameA1.id]: vTcoFrameA1,
    [vAstA1.id]: vAstA1,
    [vStackA1.id]: vStackA1,
    [vRegA1.id]: vRegA1,
    [vGraphA1.id]: vGraphA1,
    [vSpillA1.id]: vSpillA1,
    [vLinearA1.id]: vLinearA1,
    [vBrokenA1.id]: vBrokenA1,
    [vRaftRootA1.id]: vRaftRootA1,
    [vRaftElecA1.id]: vRaftElecA1,
  };

  const anchors: Record<string, AnchorRecord> = {
    [ancTco.id]: ancTco,
    [ancTcoFrame.id]: ancTcoFrame,
    [ancAst.id]: ancAst,
    [ancStack.id]: ancStack,
    [ancReg.id]: ancReg,
    [ancGraph.id]: ancGraph,
    [ancSpill.id]: ancSpill,
    [ancLinear.id]: ancLinear,
    [ancBroken.id]: ancBroken,
    [ancRaftElec.id]: ancRaftElec,
  };

  const branches: Record<string, MockBranchRecord> = {
    'b-root': {
      id: 'b-root',
      tree_id: 'tree-recursion',
      parent_branch_id: null,
      source_anchor_id: null,
      title: '递归与编译器优化总览',
      depth: 0,
      session_generation: 1,
      created_at: t0,
      updated_at: t6,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-root-q1',
          question_version_id: 'vq-root-1',
          question_text: '请从编译器原理的角度，介绍递归调用的核心优化机制，并用公式和流程图说明。',
          question_created_at: t0,
          active_answer_version_id: vRootA1.id,
          answer_version_ids: [vRootA1.id],
        },
        {
          question_message_id: 'm-root-q2',
          question_version_id: 'vq-root-2',
          question_text: '如果不开启尾调用优化，实际运行中会有哪些代价和权衡？',
          question_created_at: t1,
          active_answer_version_id: vRootA2V2.id,
          answer_version_ids: [vRootA2V1.id, vRootA2V2.id],
        },
      ],
    },
    'b-tco': {
      id: 'b-tco',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-root',
      source_anchor_id: ancTco.id,
      title: '尾调用优化原理',
      depth: 1,
      session_generation: 1,
      created_at: t1,
      updated_at: t3,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-tco-q1',
          question_version_id: 'vq-tco-1',
          question_text: '编译器具体是如何把尾调用改写成常数空间的？',
          question_created_at: t1,
          active_answer_version_id: vTcoA1.id,
          answer_version_ids: [vTcoA1.id],
        },
      ],
    },
    'b-tco-frame': {
      id: 'b-tco-frame',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-root',
      source_anchor_id: ancTcoFrame.id,
      title: '栈帧复用与重叠选区示例',
      depth: 1,
      session_generation: 1,
      created_at: t2,
      updated_at: t2,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-tco-frame-q1',
          question_version_id: 'vq-tco-frame-1',
          question_text: '栈帧复用和前面的尾调用优化在重叠引用时如何区分？',
          question_created_at: t2,
          active_answer_version_id: vTcoFrameA1.id,
          answer_version_ids: [vTcoFrameA1.id],
        },
      ],
    },
    'b-ast': {
      id: 'b-ast',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-root',
      source_anchor_id: ancAst.id,
      title: '抽象语法树变换',
      depth: 1,
      session_generation: 1,
      created_at: t2,
      updated_at: t2,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-ast-q1',
          question_version_id: 'vq-ast-1',
          question_text: 'AST 相比源码文本，为尾位置检测提供了哪些便利？',
          question_created_at: t2,
          active_answer_version_id: vAstA1.id,
          answer_version_ids: [vAstA1.id],
        },
      ],
    },
    'b-stack': {
      id: 'b-stack',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-tco',
      source_anchor_id: ancStack.id,
      title: '栈帧与活动记录',
      depth: 2,
      session_generation: 1,
      created_at: t2,
      updated_at: t3,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-stack-q1',
          question_version_id: 'vq-stack-1',
          question_text: '活动记录里具体保存了哪些字段，和寄存器分配有什么关系？',
          question_created_at: t2,
          active_answer_version_id: vStackA1.id,
          answer_version_ids: [vStackA1.id],
        },
      ],
    },
    'b-broken-anchor': {
      id: 'b-broken-anchor',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-tco',
      source_anchor_id: ancBroken.id,
      title: '定位失效降级示例',
      depth: 2,
      session_generation: 1,
      created_at: t3,
      updated_at: t3,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-broken-q1',
          question_version_id: 'vq-broken-1',
          question_text: '当父节点锚点无法精确定位时，界面应该如何降级展示？',
          question_created_at: t3,
          active_answer_version_id: vBrokenA1.id,
          answer_version_ids: [vBrokenA1.id],
        },
      ],
    },
    'b-reg': {
      id: 'b-reg',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-stack',
      source_anchor_id: ancReg.id,
      title: '寄存器分配基础',
      depth: 3,
      session_generation: 1,
      created_at: t3,
      updated_at: t4,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-reg-q1',
          question_version_id: 'vq-reg-1',
          question_text: '寄存器分配为什么常建模为图着色问题？',
          question_created_at: t3,
          active_answer_version_id: vRegA1.id,
          answer_version_ids: [vRegA1.id],
        },
      ],
    },
    'b-graph': {
      id: 'b-graph',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-reg',
      source_anchor_id: ancGraph.id,
      title: '图着色冲突图',
      depth: 4,
      session_generation: 1,
      created_at: t4,
      updated_at: t5,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-graph-q1',
          question_version_id: 'vq-graph-1',
          question_text: '冲突图无法直接 K 着色时如何处理寄存器溢出？',
          question_created_at: t4,
          active_answer_version_id: vGraphA1.id,
          answer_version_ids: [vGraphA1.id],
        },
      ],
    },
    'b-spill': {
      id: 'b-spill',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-graph',
      source_anchor_id: ancSpill.id,
      title: '启发式溢出策略',
      depth: 5,
      session_generation: 1,
      created_at: t5,
      updated_at: t6,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-spill-q1',
          question_version_id: 'vq-spill-1',
          question_text: 'JIT 编译器会直接用图着色和溢出策略吗？',
          question_created_at: t5,
          active_answer_version_id: vSpillA1.id,
          answer_version_ids: [vSpillA1.id],
        },
      ],
    },
    'b-linear': {
      id: 'b-linear',
      tree_id: 'tree-recursion',
      parent_branch_id: 'b-spill',
      source_anchor_id: ancLinear.id,
      title: '线性扫描与 JIT 权衡',
      depth: 6,
      session_generation: 1,
      created_at: t6,
      updated_at: t6,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-linear-q1',
          question_version_id: 'vq-linear-1',
          question_text: '线性扫描寄存器分配在编译速度和生成代码质量上如何取舍？',
          question_created_at: t6,
          active_answer_version_id: vLinearA1.id,
          answer_version_ids: [vLinearA1.id],
        },
      ],
    },
    'b-raft-root': {
      id: 'b-raft-root',
      tree_id: 'tree-raft',
      parent_branch_id: null,
      source_anchor_id: null,
      title: 'Raft 共识协议核心机制',
      depth: 0,
      session_generation: 1,
      created_at: t2,
      updated_at: t3,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-raft-q1',
          question_version_id: 'vq-raft-1',
          question_text: '为什么说 Raft 比 Paxos 更容易理解？核心模块有哪些？',
          question_created_at: t2,
          active_answer_version_id: vRaftRootA1.id,
          answer_version_ids: [vRaftRootA1.id],
        },
      ],
    },
    'b-raft-election': {
      id: 'b-raft-election',
      tree_id: 'tree-raft',
      parent_branch_id: 'b-raft-root',
      source_anchor_id: ancRaftElec.id,
      title: '领导者选举与随机超时',
      depth: 1,
      session_generation: 1,
      created_at: t3,
      updated_at: t3,
      active_run_id: null,
      last_visible_status: 'completed',
      turns: [
        {
          question_message_id: 'm-raft-elec-q1',
          question_version_id: 'vq-raft-elec-1',
          question_text: '领导者选举过程中如果发生平票（Split Vote）怎么解决？',
          question_created_at: t3,
          active_answer_version_id: vRaftElecA1.id,
          answer_version_ids: [vRaftElecA1.id],
        },
      ],
    },
  };

  const capabilities = createDefaultCapabilities();
  for (const branch of Object.values(branches)) {
    branch.next_model = capabilities.default_model;
    branch.next_effort = capabilities.default_effort;
  }
  const summaryState = { runs: {}, anchors, drafts: {}, capabilities };
  const trees: Record<string, MockTreeRecord> = {
    'tree-recursion': {
      summary: {
        project_id: 'default',
        root: buildBranchNodeSummary(branches['b-root'], summaryState),
        id: 'tree-recursion',
        title: '递归与编译器优化',
        root_branch_id: 'b-root',
        revision: 7,
        branch_count: 10,
        created_at: t0,
        updated_at: t6,
      },
      branch_ids: [
        'b-root',
        'b-tco',
        'b-tco-frame',
        'b-ast',
        'b-stack',
        'b-broken-anchor',
        'b-reg',
        'b-graph',
        'b-spill',
        'b-linear',
      ],
    },
    'tree-raft': {
      summary: {
        project_id: 'default',
        root: buildBranchNodeSummary(branches['b-raft-root'], summaryState),
        id: 'tree-raft',
        title: '分布式一致性与 Raft',
        root_branch_id: 'b-raft-root',
        revision: 2,
        branch_count: 2,
        created_at: t2,
        updated_at: t3,
      },
      branch_ids: ['b-raft-root', 'b-raft-election'],
    },
  };

  const historical_subsequent: Record<string, HistoricalTurn[]> = {
    [vRootA2V1.id]: [
      {
        question_message_id: 'm-root-hist-q3',
        question_text: '（原第三轮）那么如何在语言层面手动规避栈溢出？',
        question_created_at: t1,
        answer_version: vRootHistA3,
      },
    ],
  };

  // 不同分支覆盖 UI 自检清单的四种余量状态：正常(68%) / <20%(16%) / <10%(7%) / 0% / null(暂不可用)
  const usage_by_branch: MockDbState['usage_by_branch'] = {
    'b-root': { generation: 1, seq: 8, remaining_percent: 68 },
    'b-tco': { generation: 1, seq: 4, remaining_percent: 16 },
    'b-stack': { generation: 1, seq: 3, remaining_percent: 7 },
    'b-reg': { generation: 1, seq: 2, remaining_percent: 0 },
    'b-ast': { generation: 1, seq: 1, remaining_percent: null },
    'b-tco-frame': { generation: 1, seq: 2, remaining_percent: 84 },
    'b-broken-anchor': { generation: 1, seq: 1, remaining_percent: 91 },
    'b-graph': { generation: 1, seq: 2, remaining_percent: 54 },
    'b-spill': { generation: 1, seq: 2, remaining_percent: 45 },
    'b-linear': { generation: 1, seq: 2, remaining_percent: 72 },
    'b-raft-root': { generation: 1, seq: 3, remaining_percent: 79 },
    'b-raft-election': { generation: 1, seq: 2, remaining_percent: 88 },
  };

  const seedCodeText = [
    '# 尾调用优化（TCO）与栈帧复用演示',
    'def factorial_tail(n: int, acc: int = 1) -> int:',
    '    """尾递归形式：递归调用位于函数返回前的最后一步。"""',
    '    if n <= 1:',
    '        return acc',
    '    return factorial_tail(n - 1, n * acc)',
    '',
    'def factorial_loop(n: int) -> int:',
    '    """等价循环形式：编译器将尾调用改写为原地跳转以复用栈帧。"""',
    '    acc = 1',
    '    while n > 1:',
    '        acc *= n',
    '        n -= 1',
    '    return acc',
  ].join('\n');

  const seedAttCodeId = '550e8400-e29b-41d4-a716-446655440001';
  const seedAttDocxId = '550e8400-e29b-41d4-a716-446655440002';

  const blobs: Record<string, MockBlobRecord> = {
    'blob-seed-code': {
      id: 'blob-seed-code',
      size_bytes: new TextEncoder().encode(seedCodeText).byteLength,
      media_type: 'text/plain',
      availability: 'available',
      text_content: seedCodeText,
    },
    'blob-seed-docx': {
      id: 'blob-seed-docx',
      size_bytes: 248_320,
      media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      availability: 'available',
    },
  };

  const attachments: Record<string, MockAttachmentRecord> = {
    [seedAttCodeId]: {
      attachment_id: seedAttCodeId,
      blob_id: 'blob-seed-code',
      name: 'tco_examples.py',
      extension: 'py',
      media_type: 'text/plain',
      size_bytes: blobs['blob-seed-code'].size_bytes,
      preview_kind: 'text',
      created_at: t0,
    },
    [seedAttDocxId]: {
      attachment_id: seedAttDocxId,
      blob_id: 'blob-seed-docx',
      name: '编译原理第3章讲义.docx',
      extension: 'docx',
      media_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      size_bytes: blobs['blob-seed-docx'].size_bytes,
      preview_kind: 'none',
      created_at: t0,
    },
  };

  const question_files_by_qv: Record<string, MockQuestionFilesRecord> = {
    'vq-root-1': {
      attachment_ids: [seedAttCodeId, seedAttDocxId],
      focus_attachment_ids: [seedAttCodeId],
    },
  };

  const baseState: Omit<MockDbState, 'backups'> = {
    trees,
    branches,
    versions,
    historical_subsequent,
    anchors,
    runs: {},
    usage_by_branch,
    quota: {
      pool_id: 'codex:demo',
      seq: 15,
      five_hour_percent: 42,
      week_percent: 80,
    },
    settings: mockAccount([mockHarness('codex')]).settings,
    capabilities,
    blobs,
    attachments,
    drafts: {},
    question_files_by_qv,
  };


  return {
    ...baseState,
    backups: [
      {
        record: {
          id: 'backup-initial-seed',
          created_at: '2026-12-13T10:00:00.000Z',
          schema_version: '0014',
          compatible: true,
          tree_count: 2,
          branch_count: 12,
          size_bytes: 266_752,
          format: 'bundle_v2',
          attachment_count: 2,
          missing_count: 0,
          note: '初始示例应用数据整套备份',
        },
        snapshot: structuredClone(baseState),
      },
    ],
  };
}

export function buildBranchNodeSummary(
  branch: MockBranchRecord,
  state: Pick<MockDbState, 'runs' | 'anchors' | 'drafts' | 'capabilities'>,
): BranchNodeSummary {
  const { runs, anchors, drafts, capabilities } = state;
  const target = Object.values(drafts).find(
    (d) => d.branch_id === branch.id && d.kind === 'question' && d.harness_id,
  );
  const selector = target ? target.model : branch.next_model;
  const harness = target?.harness_id ?? branch.harness_id ?? capabilities.harness_id;
  const model = harness === capabilities.harness_id
    ? capabilities.models.find((row) => row.id === selector)
    : undefined;
  const activeRun = branch.active_run_id ? runs[branch.active_run_id] ?? null : null;
  const isUnfinished =
    activeRun !== null &&
    (activeRun.status === 'queued' ||
      activeRun.status === 'running' ||
      activeRun.status === 'cancelling');
  const sourceAnchor = branch.source_anchor_id ? anchors[branch.source_anchor_id] ?? null : null;

  return {
    id: branch.id,
    harness_id: branch.harness_id,
    draft_harness_id: target?.harness_id,
    sidebar_model: selector,
    sidebar_model_info: model
      ? { native_id: model.native_id ?? model.id, label: model.label }
      : undefined,
    tree_id: branch.tree_id,
    parent_branch_id: branch.parent_branch_id,
    source_message_version_id: sourceAnchor?.message_version_id ?? null,
    title: branch.title,
    depth: branch.depth,
    created_at: branch.created_at,
    updated_at: branch.updated_at,
    active_run: isUnfinished && activeRun
      ? {
          run_id: activeRun.run_id,
          status: activeRun.status,
          visible_status: activeRun.visible_status,
          has_pending_approval: activeRun.pending_approval !== null,
        }
      : null,
    last_visible_status: branch.last_visible_status,
    todo: branch.todo || undefined,
    unread: branch.unread_kind ?? null,
    event_version: branch.event_version ?? 0,
  };
}

export function mockQuota(state: MockDbState, pool: string): QuotaUsage {
  const reading = state.quotaByPool?.[pool] ?? state.quota;
  if (pool && reading.pool_id === pool) return structuredClone(reading);
  return { pool_id: pool, seq: 0, five_hour_percent: null, week_percent: null };
}

export function buildUsageSnapshot(state: MockDbState, branchId: string): UsageSnapshot {
  const ctx = state.usage_by_branch[branchId] ?? {
    generation: state.branches[branchId]?.session_generation ?? 1,
    seq: 1,
    remaining_percent: null,
  };
  const branch = state.branches[branchId];
  const [, connection, source] = branch?.next_model?.split(':') ?? [];
  const model = state.capabilities.harness_id === branch?.harness_id
    ? state.capabilities.models.find((m) => m.available && m.id === branch.next_model)
    : undefined;
  const quota = {
    pool_id: ['opencode', connection, source].join(':'),
    seq: 0, five_hour_percent: null, week_percent: null,
    supported_usage_fields: { context: true, five_hour: false, week: false, monthly: false },
  };
  return {
    branch_id: branchId,
    generation: ctx.generation,
    context: {
      seq: ctx.seq,
      remaining_percent: ctx.remaining_percent,
    },
    quota: branch?.harness_id === 'antigravity'
      ? mockQuota(state, model?.pool_id ?? 'antigravity:pending')
      : branch?.harness_id === 'opencode' ? structuredClone(quota) : {
      pool_id: state.quota.pool_id,
      supported_usage_fields: { ...state.capabilities.supported_usage_fields },
      seq: state.quota.seq,
      five_hour_percent: state.quota.five_hour_percent,
      week_percent: state.quota.week_percent,
    },
  };
}
