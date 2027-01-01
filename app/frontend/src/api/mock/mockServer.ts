import { mockSideChats } from './sideChat';
import { MockQuestionQueue } from './questionQueue';
import { historicalLocation, MockBranchSync } from './branchSync';
import { ARCHIVED_CHATS, CHATS, pageSize } from '@/engine/catalog';
import {mockAccount, mockHarness} from './accountHarness';
import {
  count,
  directory,
  exportTreeData,
  flatPage,
  visibleChild,
  failure,
  getProject,
  getTree,
  mockProjectColor,
  ordered,
  preview,
  project,
  promoteProject,
  reorderVisibleTrees,
  roots,
  seedRecentOrder,
  snapshot,
} from './catalog';
import type {CatalogResult,CatalogOperation,Project} from '@/types/api'
import { ApiError, DEFAULT_ERROR_MESSAGES } from '@/api/errors';
import { mockSummaryTurns } from './branchHistory';
import type {
  AttachmentContentResult,
  CurioApiClient,
  UploadContentOptions,
  UploadDeleteResult,
  UploadMutationResult,
} from '@/api/http';
import type { CurioWsClient, WsEventListener, WsStateListener } from '@/api/ws';
import {
  DEFAULT_MAX_FILE_BYTES,
  DEFAULT_MAX_NEW_FILES,
} from '@/engine/attachmentRules';
import {
  NORMALIZATION_VERSION,
  codePointLength,
  anchorTextFromMarkdown,
  sliceByCodePoints,
} from '@/engine/textModel';
import { projectBranchPreview } from '@/lib/branchPreview';
import { sessionLabel } from '@/lib/sessionMessages';
import { generateUuid } from '@/lib/utils';
import type {
  AnchorInput,
  AnchorRecord,
  ApiErrorCode,
  ApprovalReplyRequest,
  ApprovalReplyResponse,
  AsyncRequestStatus,
  CommandOperation,
  CommandReceipt,
  AttachmentAvailability,
  AttachmentContextQuery,
  BackupRecord,
  BranchAttachmentsResponse,
  BranchDetail,
  BranchTurn,
  CancelRunRequest,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
  CreateDraftRequest,
  CreateTreeRequest,
  DraftRecord,
  FilesCapability,
  MarkBranchReadResponse,
  MessageVersionDetail,
  ModelChoice,
  PatchDraftRequest,
  RegenerateAccepted,
  RegenerateMessageRequest,
  ResponseVerbosity,
  RenameBranchResponse,
  RenameRequest,
  ReserveUploadRequest,
  RestoreBackupRequest,
  RestoreBackupResponse,
  RetryRunAccepted,
  QuestionEdit,
  RunSnapshot,
  SessionCandidate,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
  TreeDetail,
  TreeSummary,
  UploadRecord,
  UsageSnapshot,
  VersionLookupResponse,
} from '@/types/api';
import type { WsConnectionState, WsProof, WsServerEvent } from '@/types/ws';
import {
  buildAttachmentDto,
  buildQuestionFilesDto,
  cleanupOrphanAttachmentsAndBlobs,
  computeAuthorizedMaterials,
  countBackupAttachments,
  findDraftByScope,
  normalizeMockExtension,
  reconcileDraftState,
  resolveMediaAndPreview,
} from './mockAttachments';
import {
  type MockBranchRecord,
  type MockDbState,
  type MockTurnRecord,
  buildBranchNodeSummary,
  buildUsageSnapshot,
  createSeedState,
  mockQuota,
} from './seedData';

const MOCK_STORAGE_KEY = 'curio.mock.account.v2';

interface IdempotencyEntry {
  branchId: string;
  operation: CommandOperation;
  fingerprint: string;
  response: CommandReceipt | null;
}

interface ActiveSimulation {
  runId: string;
  branchId: string;
  answerVersionId: string;
  questionMessageId: string;
  isRegenerate: boolean;
  previousActiveVersionId: string | null;
  activities: NonNullable<RunSnapshot['tool_activity']>[];
  chunks: string[];
  chunkIndex: number;
  timer: ReturnType<typeof setTimeout> | null;
  approvalTimer: ReturnType<typeof setTimeout> | null;
  persistent: boolean;
  pausedForApproval: boolean;
  cancelRequested: boolean;
  failWithCode: 'SEARCH_UNAVAILABLE' | 'CODEX_UNREACHABLE' | 'PERMISSION_DENIED' | null;
  simulateCancelRace: boolean;
}

interface PendingAsyncRequest {
  treeId: string;
  status: AsyncRequestStatus;
  timer: ReturnType<typeof setTimeout> | null;
}

export interface MockServerOptions {
  wsProof?: () => WsProof | null;
  branchSync?: boolean;
  speechInstalled?: () => boolean;
  persist?: boolean;
  chunkIntervalMs?: number;
  prepareDelayMs?: number;
  approvalTimeoutMs?: number;
  uploadStepDelayMs?: number;
}

function fallbackTitle(text: string) {
  return sliceByCodePoints(text.trim().replace(/\s+/g, ' '), 0, 20).trimEnd();
}

function nowIso(): string {
  return new Date().toISOString();
}

function sameChoice(a?: ModelChoice | null, b?: ModelChoice | null) {
  return a?.model === b?.model && a?.effort === b?.effort;
}

export class MockCurioServer {
  private accountModels() {
    const caps = this.state.capabilities;
    const harness = {
      ...mockHarness(caps.harness_id),
      development_available: true,
      ...caps,
      files: caps.files ?? null,
      models: caps.models.map((m) => ({
        ...m,
        files: m.files ?? null,
        supports_title: true,
        supports_summary: true,
        connection_id: m.connection_id ?? 'demo',
        pool_id: m.pool_id ?? (caps.harness_id === 'codex' ? this.state.quota.pool_id : null),
      })),
    };
    return mockAccount([harness]);
  }
  public state: MockDbState;
  public branchSync: boolean;
  private sessionCandidates(): SessionCandidate[] {
    const state = this.state;
    return Object.values(state.branches)
      .filter((branch) => this.visibleBranch(branch.id))
      .map((branch) => {
        const projectId = state.trees[branch.tree_id].summary.project_id ?? CHATS;
        const project = state.catalog?.projects.find((row) => row.id === projectId);
        const node = buildBranchNodeSummary(branch, state);
        return {
          address: branch.id,
          tree_id: branch.tree_id,
          project_id: projectId,
          project: project?.title ?? '聊天',
          directory_name: project?.development?.path.split(/[\\/]/).filter(Boolean).at(-1),
          name: branch.title,
          device: '本机',
          icon_color: project?.icon_color,
          updated_at: branch.updated_at,
          model:
            node.sidebar_model_info ?? (node.sidebar_model ? { native_id: node.sidebar_model } : null),
        };
      });
  }

  private readonly speechInstalled: () => boolean;
  public readonly syncIndex = new MockBranchSync();
  public runVerbosityById: Record<string, ResponseVerbosity> = {};
  private readonly persistEnabled: boolean;
  private readonly chunkIntervalMs: number;
  private readonly prepareDelayMs: number;
  private readonly approvalTimeoutMs: number;
  private readonly uploadStepDelayMs: number;

  private readonly idempotencyStore = new Map<string, IdempotencyEntry>();
  private readonly choiceTimes = new Map<string, Map<string, number>>();
  private readonly asyncRequests = new Map<string, PendingAsyncRequest>();
  private readonly simulations = new Map<string, ActiveSimulation>();
  private readonly subscribedBranches = new Set<string>();
  private viewing = new Set<string>();
  private readonly eventListeners = new Set<WsEventListener>();
  private readonly stateListeners = new Set<WsStateListener>();
  private wsState: WsConnectionState = 'disconnected';
  private readonly wsProof: () => WsProof | null;
  private wsGeneration = 0;
  private bound: WsProof | null = null;
  private nextDropCount = 0;
  private nextUploadFailCode: ApiErrorCode | null = null;
  private dropResponseAfterUploadOnce = false;
  private dropResponseAfterSubmitOnce = false;

  private followups = new MockQuestionQueue(
    () => this.state,
    () => this.api,
    (e) => this.emitWsEvent(e),
    () => this.saveState(),
    (rid) => this.runVerbosityById[rid],
  );
  public readonly api: CurioApiClient;
  public readonly ws: CurioWsClient;

  constructor(options: MockServerOptions = {}) {
    this.branchSync = options.branchSync ?? true;
    this.speechInstalled = options.speechInstalled ?? (() => false);
    this.persistEnabled = options.persist ?? true;
    this.chunkIntervalMs = options.chunkIntervalMs ?? 70;
    this.prepareDelayMs = options.prepareDelayMs ?? 450;
    this.approvalTimeoutMs = options.approvalTimeoutMs ?? 30_000;
    this.uploadStepDelayMs = options.uploadStepDelayMs ?? 35;
    this.state = this.loadState();
    const session_id = generateUuid();
    const csrf_token = generateUuid();
    this.wsProof = options.wsProof ?? (() => ({
      session_id, csrf_token, library_id: directory(this.state).library,
    }));
    if (seedRecentOrder(this.state)) this.saveState();

    this.api = this.createApiClient();
    this.ws = this.createWsClient();
  }

  private loadState(): MockDbState {
    if (this.persistEnabled && typeof localStorage !== 'undefined') {
      try {
        const raw = localStorage.getItem(MOCK_STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw) as MockDbState;
          if (parsed?.settings?.preferences_version === 2 && parsed.branches && parsed.versions) {
            return parsed;
          }
        }
      } catch {
        // 忽略损坏缓存，回退至种子数据
      }
    }
    return createSeedState();
  }

  private saveState(): void {
    if (!this.persistEnabled || typeof localStorage === 'undefined') return;
    try {
      localStorage.setItem(MOCK_STORAGE_KEY, JSON.stringify(this.state));
    } catch {
      // 忽略存储空间不足
    }
  }

  public resetToSeed(): void {
    this.clearAllTimers();
    this.syncIndex.clear();
    this.idempotencyStore.clear();
    this.asyncRequests.clear();
    this.state = createSeedState();
    this.runVerbosityById = {};
    this.saveState();
  }

  public clearAllTimers(): void {
    for (const sim of this.simulations.values()) {
      if (sim.timer) clearTimeout(sim.timer);
      if (sim.approvalTimer) clearTimeout(sim.approvalTimer);
    }
    this.simulations.clear();
    for (const req of this.asyncRequests.values()) {
      if (req.timer) clearTimeout(req.timer);
    }
  }

  /**
   * 测试辅助：强制下次模拟丢弃 N 个任务事件以触发客户端序号缺口快照重拉
   */
  public dropNextWsTaskEvents(count: number): void {
    this.nextDropCount = count;
  }

  public setBlobAvailability(attachmentId: string, availability: AttachmentAvailability): void {
    const att = this.state.attachments[attachmentId];
    if (!att) return;
    const blob = this.state.blobs[att.blob_id];
    if (!blob) return;
    blob.availability = availability;
    this.saveState();
  }

  public setFilesCapability(files: FilesCapability | undefined): void {
    this.state.capabilities = {
      ...this.state.capabilities,
      files,
    };
    this.saveState();
  }

  public failNextUpload(code: ApiErrorCode): void {
    this.nextUploadFailCode = code;
  }

  public dropNextUploadResponseAfterReady(): void {
    this.dropResponseAfterUploadOnce = true;
  }

  public dropNextSubmitResponseAfterAccept(): void {
    this.dropResponseAfterSubmitOnce = true;
  }

  /**
   * 测试辅助：主动推送一条 WS 事件（如验证已删节点迟到事件、断线重连或外部 tree.changed）
   */
  public emitRawWsEvent(event: WsServerEvent): void {
    if (this.wsState !== 'connected' || !this.checkSocket()) return;
    for (const listener of this.eventListeners) {
      listener(event);
    }
  }

  /**
   * 测试辅助：模拟断线后重连
   */
  public simulateDisconnectAndReconnect(delayMs = 50): void {
    this.openSocket('reconnecting', delayMs);
  }

  private checkSocket(): boolean {
    const proof = this.wsProof();
    if (this.bound && proof?.session_id && proof.csrf_token &&
        this.bound.session_id === proof.session_id &&
        this.bound.csrf_token === proof.csrf_token &&
        this.bound.library_id === proof.library_id &&
        proof.library_id === directory(this.state).library) return true;
    this.ws.disconnect();
    return false;
  }

  private confirmSubscriptions(generation: number) {
    if (generation !== this.wsGeneration || !this.checkSocket()) return;
    for (const id of this.subscribedBranches) {
      try {
        this.visibleBranch(id);
      } catch {
        this.subscribedBranches.delete(id);
      }
    }
    this.emitRawWsEvent({ type: 'subscribed', branch_ids: [...this.subscribedBranches].sort() });
  }

  private openSocket(state: 'connecting' | 'reconnecting', delayMs?: number) {
    const proof = this.wsProof();
    if (!proof || (this.bound && !this.checkSocket())) return this.ws.disconnect();
    this.bound = { ...proof };
    const generation = ++this.wsGeneration;
    this.setWsState(state);
    const acknowledge = () => {
      if (generation !== this.wsGeneration || !this.checkSocket()) return;
      this.setWsState('connected');
      if (this.subscribedBranches.size > 0) this.confirmSubscriptions(generation);
    };
    if (delayMs === undefined) queueMicrotask(acknowledge);
    else setTimeout(acknowledge, delayMs);
  }

  private setWsState(next: WsConnectionState): void {
    if (this.wsState === next) return;
    this.wsState = next;
    if (next !== 'connected') this.viewing.clear();
    for (const listener of this.stateListeners) {
      listener(next);
    }
  }

  private emitWsEvent(event: WsServerEvent): void {
    if (event.type === 'tree.changed') {
      const cat = directory(this.state);
      cat.revision++;
      this.emitWsEvent({
        type: 'catalog.changed',
        library_id: cat.library,
        catalog_revision: cat.revision,
        project_ids: [],
        tree_ids: [event.tree_id],
      });
    }
    if (this.wsState !== 'connected' || !this.checkSocket()) return;
    if (
      event.type === 'run.delta' ||
      event.type === 'run.replace' ||
      event.type === 'run.status' ||
      event.type === 'approval.requested'
    ) {
      if (!this.subscribedBranches.has(event.branch_id)) return;
      if (this.nextDropCount > 0) {
        this.nextDropCount -= 1;
        return;
      }
    }
    if (event.type === 'usage.updated' && !this.subscribedBranches.has(event.branch_id)) {
      // 额度更新仍推送到已订阅分支
      return;
    }
    for (const listener of this.eventListeners) {
      listener(event);
    }
  }

  private createWsClient(): CurioWsClient {
    return {
      connect: () => {
        if (this.wsState === 'connected' && this.checkSocket()) return;
        this.openSocket('connecting');
      },
      disconnect: () => {
        this.wsGeneration++;
        this.bound = null;
        this.subscribedBranches.clear();
        this.setWsState('disconnected');
      },
      reconnect: () => this.openSocket('reconnecting'),
      subscribe: (branchIds: string[]) => {
        const added: string[] = [];
        for (const id of branchIds) {
          if (id && !this.subscribedBranches.has(id)) {
            this.subscribedBranches.add(id);
            added.push(id);
          }
        }
        if (added.length > 0 && this.wsState === 'connected') {
          const generation = this.wsGeneration;
          queueMicrotask(() => this.confirmSubscriptions(generation));
        }
      },
      unsubscribe: (branchIds: string[]) => {
        for (const id of branchIds) {
          this.subscribedBranches.delete(id);
        }
      },
      setViewing: (branchIds) => {
        this.viewing = new Set(branchIds);
      },
      setSubscriptions: (branchIds: string[]) => {
        const next = new Set(branchIds.filter(Boolean));
        const added: string[] = [];
        for (const id of Array.from(this.subscribedBranches)) {
          if (!next.has(id)) this.subscribedBranches.delete(id);
        }
        for (const id of next) {
          if (!this.subscribedBranches.has(id)) {
            this.subscribedBranches.add(id);
            added.push(id);
          }
        }
        if (added.length > 0 && this.wsState === 'connected') {
          const generation = this.wsGeneration;
          queueMicrotask(() => this.confirmSubscriptions(generation));
        }
      },
      onEvent: (listener: WsEventListener) => {
        this.eventListeners.add(listener);
        return () => this.eventListeners.delete(listener);
      },
      onStateChange: (listener: WsStateListener) => {
        this.stateListeners.add(listener);
        return () => this.stateListeners.delete(listener);
      },
      getState: () => this.wsState,
    };
  }

  private checkIdempotency<T>(key: string, fingerprint: string): T | null {
    if (!key) return null;
    const existing = this.idempotencyStore.get(key);
    if (!existing) return null;
    if (!existing.response) failure('OPERATION_CLOSED');
    if (existing.fingerprint !== fingerprint) {
      throw new ApiError(409, {
        code: 'KEY_CONFLICT',
        message: '相同的 Idempotency-Key 被用于不同内容的请求。',
        retryable: false,
      });
    }
    return structuredClone(existing.response) as T;
  }

  private saveIdempotency(
    key: string, operation: CommandOperation, branchId: string,
    fingerprint: string, response: CommandReceipt,
  ): void {
    if (!key) return;
    this.idempotencyStore.set(key, {
      operation, branchId, fingerprint,
      response: structuredClone(response),
    });
  }

  private validateChildAnchor(branch: MockBranchRecord, anchor: AnchorInput | null) {
    const version = anchor && this.state.versions[anchor.message_version_id];
    const invalid = () => new ApiError(422, {
      code: 'INVALID_ANCHOR',
      message: '分支来源无效，请回到已完成的回答重试。',
      retryable: false,
    });
    if (!version || version.branch_id !== branch.id || version.role !== 'assistant' ||
      version.status !== 'completed') throw invalid();
    if (!this.isVersionOnCurrentPath(branch, version.id)) {
      throw new ApiError(409, {
        code: 'HISTORICAL_VERSION_READ_ONLY',
        message: '来源回答属于历史只读版本。',
        retryable: false,
      });
    }
    if (anchor.kind === 'answer') {
      if (Object.keys(anchor).length !== 2) throw invalid();
    } else {
      const text = anchorTextFromMarkdown(version.raw_text);
      const { start_offset: start, end_offset: end, exact_text: quote } = anchor;
      if ((anchor.kind !== undefined && anchor.kind !== 'selection') ||
        typeof anchor.prefix !== 'string' || typeof anchor.suffix !== 'string' ||
        anchor.normalization_version !== NORMALIZATION_VERSION ||
        !Number.isInteger(start) || !Number.isInteger(end) ||
        start < 0 || end <= start || end > codePointLength(text) ||
        typeof quote !== 'string' || !quote.trim() || sliceByCodePoints(text, start, end) !== quote
      ) throw invalid();
    }
    return version;
  }

  private isVersionOnCurrentPath(branch: MockBranchRecord, versionId: string): boolean {
    return branch.turns.some((t) => t.active_answer_version_id === versionId);
  }

  /**
   * 按 PRD §5.3 判断问题是否允许重新生成：
   * 该问题任意回答版本或其后续问答路径存在仍存活的子分支锚点时禁止重新生成。
   */
  private evaluateCanRegenerate(
    branch: MockBranchRecord,
    turnIndex: number,
  ): { can: boolean; reason: string | null } {
    for (let i = turnIndex; i < branch.turns.length; i++) {
      const turn = branch.turns[i];
      for (const vid of turn.answer_version_ids) {
        const version = this.state.versions[vid];
        if (!version) continue;
        if (this.hasLivingChildAnchor(version.id)) {
          return {
            can: false,
            reason: '该轮或后续问答已有子分支，请继续提问',
          };
        }
        // 检查该版本独有历史后续问答是否存在存活子分支
        const histTurns = this.state.historical_subsequent[vid] ?? [];
        for (const ht of histTurns) {
          if (ht.answer_version && this.hasLivingChildAnchor(ht.answer_version.id)) {
            return {
              can: false,
              reason: '该轮或后续问答已有子分支，请继续提问',
            };
          }
        }
      }
    }
    return { can: true, reason: null };
  }

  private hasLivingChildAnchor(versionId: string): boolean {
    return Object.values(this.state.anchors).some(
      (a) => a.message_version_id === versionId && Boolean(this.state.branches[a.child_branch_id]),
    );
  }

  private getLivingAnchorsForVersion(versionId: string): AnchorRecord[] {
    return Object.values(this.state.anchors)
      .filter(
        (a) =>
          a.message_version_id === versionId && Boolean(this.state.branches[a.child_branch_id]),
      )
      .map((a) => ({
        ...a,
        child_branch_title: this.state.branches[a.child_branch_id]?.title ?? a.child_branch_title,
      }));
  }

  private reviseQuestion(turn: MockTurnRecord, edit: QuestionEdit) {
    const q = turn.question_version_id;
    const binding = this.state.question_files_by_qv[q];
    const removed = new Set(edit.removed_attachment_ids);
    if (!edit.question.trim()) failure('VALIDATION_ERROR');
    for (const aid of removed)
      if (!binding?.attachment_ids.includes(aid)) failure('INVALID_ATTACHMENT_INPUT');
    if (!removed.size && edit.question === turn.question_text) return;
    const previous = (turn.previous_questions ??= {});
    for (const id of turn.answer_version_ids) {
      previous[id] ??= {
        path_spans: turn.path_spans,
        question_text: turn.question_text,
        question_version_id: q,
        question_created_at: turn.question_created_at,
      };
    }
    const next = generateUuid();
    if (turn.question_text !== edit.question || edit.path_spans) turn.path_spans = edit.path_spans;
    turn.question_text = edit.question;
    turn.question_version_id = next;
    turn.question_created_at = nowIso();
    if (this.state.sharedSessions?.[q])
      this.state.sharedSessions[next] = structuredClone(this.state.sharedSessions[q]);
    if (binding) {
      const copies = new Map<string, string>();
      for (const id of binding.attachment_ids) {
        if (removed.has(id)) continue;
        const copy = generateUuid();
        copies.set(id, copy);
        this.state.attachments[copy] = { ...this.state.attachments[id], attachment_id: copy };
      }
      this.state.question_files_by_qv[next] = {
        attachment_ids: [...copies.values()],
        focus_attachment_ids: binding.focus_attachment_ids.filter(id => !removed.has(id))
          .map(id => copies.get(id) ?? id),
      };
    }
  }

  private buildBranchDetail(branchId: string): BranchDetail {
    if (this.state.branches[branchId]) getTree(this.state, this.state.branches[branchId].tree_id);
    const branch = this.state.branches[branchId];
    if (!branch) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '目标分支不存在或已被删除。',
        retryable: false,
      });
    }
    const tree = this.state.trees[branch.tree_id];
    const sourceAnchor = branch.source_anchor_id
      ? (this.state.anchors[branch.source_anchor_id] ?? null)
      : null;
    const parentBranch = branch.parent_branch_id
      ? (this.state.branches[branch.parent_branch_id] ?? null)
      : null;

    const turns: BranchTurn[] = branch.turns.map((t, idx) => {
      const regenCheck = this.evaluateCanRegenerate(branch, idx);
      const versions: MessageVersionDetail[] = t.answer_version_ids
        .map((vid) => this.state.versions[vid])
        .filter((v): v is MessageVersionDetail => Boolean(v))
        .map((v) => ({
          ...structuredClone(v),
          anchors: this.getLivingAnchorsForVersion(v.id),
        }));
      return {
        question_message_id: t.question_message_id,
        question_version_id: t.question_version_id,
        path_spans: t.path_spans,
        question_text: t.question_text,
        question_created_at: t.question_created_at,
        can_regenerate: regenCheck.can,
        regenerate_disabled_reason: regenCheck.reason,
        active_answer_version_id: t.active_answer_version_id,
        answer_versions: versions,
        ...(t.previous_questions && {
          versions: versions.map(({ id, version_index, run_id, status }) => ({
            id, version_index, run_id, status,
            question_version_id: t.previous_questions?.[id]?.question_version_id,
          })),
        }),
        question_files: buildQuestionFilesDto(this.state, t.question_version_id),
      };
    });

    const lastTurn = branch.turns[branch.turns.length - 1];
    const tipVersionId = lastTurn?.active_answer_version_id ?? null;
    const activeRun = branch.active_run_id ? (this.state.runs[branch.active_run_id] ?? null) : null;

    return {
      id: branch.id,
      tree_id: branch.tree_id,
      parent_branch_id: branch.parent_branch_id,
      title: branch.title,
      revision: tree?.summary.revision ?? 1,
      session_generation: branch.session_generation,
      harness_id: branch.harness_id === undefined ? this.state.capabilities.harness_id : branch.harness_id,
      next_model: branch.next_model,
      next_effort: branch.next_effort,
      preference_revision: branch.preference_revision ?? 1,
      current_tip_version_id: tipVersionId,
      ...this.followups.meta(branch.id),
      unread: branch.unread_kind ?? null,
      event_version: branch.event_version ?? 0,
      source:
        sourceAnchor && parentBranch
          ? {
              ...(branch.origin ? {origin:branch.origin,parent_harness_id:parentBranch.harness_id ?? undefined}:{}),
              parent_branch_id: parentBranch.id,
              parent_branch_title: parentBranch.title,
              anchor: structuredClone(sourceAnchor),
            }
          : null,
      turns,
      active_run:
        activeRun &&
        (activeRun.status === 'queued' ||
          activeRun.status === 'running' ||
          activeRun.status === 'cancelling')
          ? structuredClone(activeRun)
          : null,
    };
  }

  private checkHarness(harnessId?: string): void {
    if (harnessId != null && harnessId !== this.state.capabilities.harness_id) {
      throw new ApiError(422, {
        code: 'HARNESS_UNAVAILABLE',
        message: '所选 Harness 不可用，请刷新后重新选择。',
        retryable: false,
      });
    }
  }

  private validateModelAndEffort(
    model: string | null,
    effort: string | null,
    harnessId: string | null = this.state.capabilities.harness_id,
  ): {
    resolvedModel: string;
    resolvedEffort: string | null;
    searchEnabled: boolean;
  } {
    if (harnessId === null) failure('HARNESS_REQUIRED');
    this.checkHarness(harnessId);
    const caps = this.state.capabilities;
    if (caps.connection_status !== 'connected') {
      throw new ApiError(503, {
        code: 'CODEX_UNREACHABLE',
        message: '无法连接 Codex，请先在设置中检查连接状态。',
        retryable: true,
      });
    }

    const chosenModelId = model === '@native' ? caps.default_model : (model ?? caps.default_model);
    const modelCap = caps.models.find((m) => m.id === chosenModelId);
    if (!modelCap || !modelCap.available) {
      throw new ApiError(503, {
        code: 'MODEL_UNAVAILABLE',
        message: '当前连接无法使用所选模型，请检查连接或重新选择。',
        retryable: true,
      });
    }

    if (harnessId && this.state.settings.harness_preferences[harnessId]?.hidden_models.includes(modelCap.id)) failure('MODEL_UNAVAILABLE');
    // Freeze the model's search permission on submission, before any child preparation.
    const searchEnabled = this.state.settings.search_enabled && caps.search_available !== false;
    if (!modelCap.supports_effort) {
      return { resolvedModel: modelCap.id, resolvedEffort: null, searchEnabled };
    }

    const chosenEffort =
      effort ?? (modelCap.id === caps.default_model ? caps.default_effort : null);
    if (chosenEffort !== null && !modelCap.efforts.some((e) => e.value === chosenEffort)) {
      throw new ApiError(422, {
        code: 'UNSUPPORTED_EFFORT',
        message: `模型 ${modelCap.label} 不支持思考强度「${chosenEffort ?? '空'}」，请重新选择有效档位。`,
        retryable: false,
      });
    }

    return { resolvedModel: modelCap.id, resolvedEffort: chosenEffort, searchEnabled };
  }

  private ensureBranchIdle(branch: MockBranchRecord): void {
    getTree(this.state, branch.tree_id);
    if (!branch.active_run_id) return;
    const active = this.state.runs[branch.active_run_id];
    if (
      active &&
      (active.status === 'queued' || active.status === 'running' || active.status === 'cancelling')
    ) {
      throw new ApiError(409, {
        code: 'BRANCH_BUSY',
        message: '当前分支存在尚未结束的生成任务，请等待完成或先取消。',
        retryable: false,
      });
    }
  }

  private simulateTitle(branchId: string, question: string) {
    if (!this.state.settings.title_config) return;
    const branch = this.state.branches[branchId];
    const original = branch.title;
    setTimeout(() => {
      if (this.state.branches[branchId] !== branch || branch.title !== original) return;
      const tree = this.state.trees[branch.tree_id];
      if (!tree) return;
      void this.api
        .renameBranch(branchId, {
          title: sliceByCodePoints(question.trim().replace(/\s+/g, ' '), 0, 10),
          revision: tree.summary.revision,
        })
        .catch(() => {});
    }, this.prepareDelayMs);
  }

  private buildSimulatedAnswerChunks(
    question: string,
    branchTitle: string,
    sourceQuote?: string,
    citedAttachment?: { attachment_id: string; name: string; preview_kind: string } | null,
  ): string[] {
    const intro = sourceQuote
      ? `针对你在父分支选中的片段「**${sourceQuote}**」，结合问题「${question}」，我们在子分支「${branchTitle}」中展开深入拆解：\n\n`
      : `关于「${question}」，结合当前分支「${branchTitle}」的上下文脉络，可以从以下三个维度理解 💡：\n\n`;

    const body1 = citedAttachment
      ? `1. **核心机制**：结合参考资料 [${citedAttachment.name} 第 2-4 行](#ct-file/${citedAttachment.attachment_id}?line_start=2&line_end=4)，将复杂问题分解为可局部验证的子结构，每层只保留必要的前置语境。\n`
      : '1. **核心机制**：将复杂问题分解为可局部验证的子结构，每层只保留必要的前置语境，避免无关分支信息干扰推理。\n';
    const body2 =
      '2. **形式化表达**：常见递归关系可写作 $f(n) = f(n-1) + g(n)$，在树形展开中每条路径的时间与空间复杂度彼此独立。\n\n';
    const body3 =
      '```ts\nexport function traceDepth(node: { parent?: string; depth: number }): number {\n  return node.depth + 1;\n}\n```\n\n';
    const body4 =
      '3. **进一步探索建议**：你可以继续划选本段中的「**局部验证的子结构**」或「**树形展开**」，递归派生更深一层子分支进行验证。';

    return [intro, body1, body2, body3, body4];
  }

  private startRunSimulation(params: {
    branch: MockBranchRecord;
    questionMessageId: string;
    questionVersionId: string;
    questionText: string;
    answerVersion: MessageVersionDetail;
    isRegenerate: boolean;
    previousActiveVersionId: string | null;
    sourceQuote?: string;
    responseVerbosity?: ResponseVerbosity | null;
  }): RunSnapshot {
    const runId = `run-${generateUuid().slice(0, 8)}`;
    this.runVerbosityById[runId] =
      params.responseVerbosity ?? this.state.settings.response_verbosity ?? 'default';
    const questionFiles = buildQuestionFilesDto(this.state, params.questionVersionId);
    params.answerVersion.harness_id = params.branch.harness_id ?? this.state.capabilities.harness_id;
    const snapshot: RunSnapshot = {
      accepting_guidance: true,
      harness_id: params.answerVersion.harness_id,
      branch_id: params.branch.id,
      run_id: runId,
      message_id: params.questionMessageId,
      answer_version_id: params.answerVersion.id,
      seq: 1,
      status: 'running',
      visible_status: 'running',
      text: '',
      completed_version_id: null,
      pending_approval: null,
      error: null,
      model: params.answerVersion.model,
      effort: params.answerVersion.effort,
      updated_at: nowIso(),
      path_spans: params.branch.turns.find(t => t.question_version_id === params.questionVersionId)?.path_spans,
      question_files: questionFiles,
    };

    params.answerVersion.run_id = runId;
    params.answerVersion.status = 'running';
    params.branch.active_run_id = runId;
    params.branch.last_visible_status = 'running';
    params.branch.read_version = params.branch.event_version ?? 0;
    params.branch.unread_kind = null;
    this.state.runs[runId] = snapshot;
    this.saveState();
    this.emitBranchUnread(params.branch.id, {
      includeStatus: true,
      lastVisibleStatus: 'running',
      activeRun: {
        run_id: runId,
        status: 'running',
        visible_status: 'running',
        has_pending_approval: false,
      },
    });

    const q = params.questionText;
    const persistent = q.includes('[长期审批]');
    const needsApproval = params.answerVersion.search_enabled && (persistent ||
      (this.state.settings.approval_mode === 'manual' && (q.includes('[审批]') || q.includes('搜索审批'))));
    const failWithCode = params.answerVersion.search_enabled && q.includes('[断网]')
      ? 'SEARCH_UNAVAILABLE'
      : q.includes('[断连]')
        ? 'CODEX_UNREACHABLE'
        : q.includes('[权限]')
          ? 'PERMISSION_DENIED'
          : q.includes('[失败]')
            ? 'CODEX_UNREACHABLE'
            : null;
    const simulateCancelRace = q.includes('[取消竞争]');

    let citedAtt =
      questionFiles.attachments.find((a) => a.availability === 'available') ??
      (questionFiles.focus_attachment_ids.length > 0
        ? buildAttachmentDto(this.state, questionFiles.focus_attachment_ids[0])
        : null);

    // Explicit mock tool calls use this question's authorized path, including inherited files.
    const activities: ActiveSimulation['activities'] = [];
    if (q.includes('[读取]')) {
      citedAtt ??= computeAuthorizedMaterials(this.state, params.branch.id, {
        version_id: params.questionVersionId,
      }).items.find((a) => a.availability === 'available') ?? null;
      if (citedAtt?.availability === 'available') activities.push('attachment');
    }
    if (
      needsApproval ||
      failWithCode === 'SEARCH_UNAVAILABLE' ||
      (params.answerVersion.search_enabled && q.includes('[搜索]'))
    ) {
      activities.push('search');
    }

    const chunks = this.buildSimulatedAnswerChunks(
      q,
      params.branch.title,
      params.sourceQuote,
      citedAtt && citedAtt.availability === 'available' ? citedAtt : null,
    );

    const sim: ActiveSimulation = {
      runId,
      branchId: params.branch.id,
      answerVersionId: params.answerVersion.id,
      questionMessageId: params.questionMessageId,
      isRegenerate: params.isRegenerate,
      previousActiveVersionId: params.previousActiveVersionId,
      activities,
      chunks,
      chunkIndex: 0,
      timer: null,
      approvalTimer: null,
      persistent,
      pausedForApproval: false,
      cancelRequested: false,
      failWithCode,
      simulateCancelRace,
    };
    this.simulations.set(runId, sim);

    // 推送初始 running 状态
    queueMicrotask(() => {
      this.emitWsEvent({
        type: 'run.status',
        branch_id: snapshot.branch_id,
        run_id: snapshot.run_id,
        seq: snapshot.seq,
        status: 'running',
        visible_status: 'running',
      });
    });

    const scheduleNext = () => {
      sim.timer = setTimeout(() => {
        this.advanceSimulation(sim, needsApproval, scheduleNext);
      }, this.chunkIntervalMs);
    };

    scheduleNext();
    return snapshot;
  }

  private advanceSimulation(
    sim: ActiveSimulation,
    needsApproval: boolean,
    scheduleNext: () => void,
  ): void {
    const run = this.state.runs[sim.runId];
    const branch = this.state.branches[sim.branchId];
    const version = this.state.versions[sim.answerVersionId];
    if (!run || !branch || !version) {
      this.simulations.delete(sim.runId);
      this.followups.finished(run);
      return;
    }

    if (sim.cancelRequested) {
      this.finishRunAsCancelled(sim, run, branch, version);
      return;
    }

    // 触发工具审批卡片
    if (needsApproval && sim.chunkIndex === 1 && !sim.pausedForApproval && !run.pending_approval) {
      sim.pausedForApproval = true;
      run.seq += 1;
      const approvalId = `appr-${generateUuid().slice(0, 8)}`;
      const expiresAt = new Date(Date.now() + this.approvalTimeoutMs).toISOString();
      run.pending_approval = {
        approval_id: approvalId,
        run_id: run.run_id,
        branch_id: run.branch_id,
        capability: 'web_search',
        persistent: sim.persistent,
        description: sim.persistent ? '允许后，Harness 可能记住该选择，今后不再询问。' : '请求单次联网搜索以核验最新参考资料。',
        expires_at: expiresAt,
      };
      run.updated_at = nowIso();
      this.saveState();

      this.emitWsEvent({
        type: 'approval.requested',
        branch_id: run.branch_id,
        run_id: run.run_id,
        seq: run.seq,
        approval_id: approvalId,
        capability: run.pending_approval.capability,
        persistent: sim.persistent,
        description: run.pending_approval.description,
        expires_at: expiresAt,
      });

      sim.approvalTimer = setTimeout(() => {
        if (run.pending_approval?.approval_id === approvalId) {
          run.pending_approval = null;
          sim.pausedForApproval = false;
          this.finishRunAsFailed(sim, run, branch, version, {
            code: 'PERMISSION_DENIED',
            message: '操作确认已超时，已自动拒绝这次搜索。',
            retryable: true,
          });
        }
      }, this.approvalTimeoutMs);
      return;
    }

    if (sim.chunkIndex === 1 && (sim.activities.length || run.tool_activity)) {
      run.tool_activity = sim.activities.shift() ?? null;
      run.seq += 1;
      run.updated_at = nowIso();
      this.saveState();
      this.emitWsEvent({
        type: 'run.status',
        branch_id: run.branch_id,
        run_id: run.run_id,
        seq: run.seq,
        status: run.status,
        visible_status: run.visible_status,
        tool_activity: run.tool_activity,
      });
      if (run.tool_activity) {
        scheduleNext();
        return;
      }
    }

    // 触发中途失败场景（搜索不可用 / Codex 不可达 / 权限拒绝）
    if (sim.failWithCode && sim.chunkIndex === 1) {
      const messages: Record<NonNullable<ActiveSimulation['failWithCode']>, string> = {
        SEARCH_UNAVAILABLE: '联网搜索不可用，本轮已结束，请稍后手动重试。',
        CODEX_UNREACHABLE: '无法连接 Codex，本轮已结束，保留已生成部分并等待手动重试。',
        PERMISSION_DENIED: '问答模式禁止执行未授权工具，已中止该操作。',
      };
      this.finishRunAsFailed(sim, run, branch, version, {
        code: sim.failWithCode,
        message: messages[sim.failWithCode],
        retryable: sim.failWithCode !== 'PERMISSION_DENIED',
      });
      return;
    }

    // 推送下一段流式 delta
    if (sim.chunkIndex < sim.chunks.length) {
      let delta = sim.chunks[sim.chunkIndex];
      sim.chunkIndex += 1;
      if (this.followups.consumeBreak(run.run_id) && delta && run.text) {
        const trailing = run.text.length - run.text.replace(/\n+$/, '').length;
        const leading = delta.length - delta.replace(/^\n+/, '').length;
        if (trailing + leading < 2) {
          delta = '\n'.repeat(2 - trailing - leading) + delta;
        }
      }
      run.seq += 1;
      run.text += delta;
      run.updated_at = nowIso();
      version.raw_text = run.text;
      version.normalized_text = anchorTextFromMarkdown(run.text);
      this.saveState();

      this.emitWsEvent({
        type: 'run.delta',
        branch_id: run.branch_id,
        run_id: run.run_id,
        seq: run.seq,
        delta,
      });

      // 实时扣减余量并推送 usage.updated
      this.bumpUsageAfterStep(branch.id, 1);

      if (sim.chunkIndex < sim.chunks.length) {
        scheduleNext();
      } else {
        // 完成任务
        sim.timer = setTimeout(
          () => {
            this.finishRunAsCompleted(sim, run, branch, version);
          },
          sim.simulateCancelRace ? 350 : this.chunkIntervalMs,
        );
      }
    }
  }

  private bumpUsageAfterStep(branchId: string, deltaPercent: number): void {
    const branch = this.state.branches[branchId];
    if (!branch) return;
    const ctx = this.state.usage_by_branch[branchId] ?? {
      generation: branch.session_generation,
      seq: 0,
      remaining_percent: 95,
    };
    ctx.seq += 1;
    if (ctx.remaining_percent !== null) {
      ctx.remaining_percent = Math.max(0, ctx.remaining_percent - deltaPercent);
    }
    this.state.usage_by_branch[branchId] = ctx;

    if (branch.harness_id !== 'opencode' && branch.harness_id !== 'antigravity' && branch.harness_id !== 'dsh') {
      this.state.quota.seq += 1;
      if (this.state.quota.five_hour_percent !== null) {
        this.state.quota.five_hour_percent = Math.max(0, this.state.quota.five_hour_percent - 1);
      }
    }
    this.emitWsEvent({ type: 'usage.updated', ...buildUsageSnapshot(this.state, branchId) });
  }

  private finishRunAsCompleted(
    sim: ActiveSimulation,
    run: RunSnapshot,
    branch: MockBranchRecord,
    version: MessageVersionDetail,
  ): void {
    if (sim.cancelRequested) {
      this.finishRunAsCancelled(sim, run, branch, version);
      return;
    }

    run.seq += 1;
    run.status = 'completed';
    run.visible_status = 'completed';
    run.completed_version_id = version.id;
    run.pending_approval = null;
    run.updated_at = nowIso();

    version.status = 'completed';
    version.raw_text = run.text;
    version.normalized_text = anchorTextFromMarkdown(run.text);

    // 若是重新生成，原回答及其独有后续问答转为只读，当前路径原子切换至新版本
    if (sim.isRegenerate) {
      const turnIdx = branch.turns.findIndex(
        (t) => t.question_message_id === sim.questionMessageId,
      );
      if (turnIdx >= 0) {
        const prevVersionId = sim.previousActiveVersionId;
        const removedSubsequent = branch.turns.slice(turnIdx + 1);
        if (prevVersionId && removedSubsequent.length > 0) {
          this.state.historical_subsequent[prevVersionId] = removedSubsequent.map((st) => ({
            question_message_id: st.question_message_id,
            path_spans: st.path_spans,
            question_text: st.question_text,
            question_created_at: st.question_created_at,
            answer_version: st.active_answer_version_id
              ? structuredClone(this.state.versions[st.active_answer_version_id] ?? null)
              : null,
            question_files: buildQuestionFilesDto(this.state, st.question_version_id),
          }));
        }
        branch.turns[turnIdx].active_answer_version_id = version.id;
        branch.turns = branch.turns.slice(0, turnIdx + 1);
      }
    }

    branch.active_run_id = null;
    branch.last_visible_status = 'completed';
    branch.event_version = (branch.event_version ?? 0) + 1;
    branch.unread_kind = 'completed';
    if (!this.viewing.has(branch.id) || !this.subscribedBranches.has(branch.id))
      this.markTreeUsed(branch.id);
    branch.updated_at = nowIso();
    this.simulations.delete(sim.runId);
    this.followups.finished(run);
    this.saveState();

    this.emitBranchUnread(branch.id, {
      includeStatus: true,
      lastVisibleStatus: 'completed',
      activeRun: null,
    });
    this.emitWsEvent({
      type: 'run.status',
      branch_id: run.branch_id,
      run_id: run.run_id,
      seq: run.seq,
      status: 'completed',
      visible_status: 'completed',
      completed_version_id: version.id,
    });
  }

  private finishRunAsCancelled(
    sim: ActiveSimulation,
    run: RunSnapshot,
    branch: MockBranchRecord,
    version: MessageVersionDetail,
  ): void {
    if (sim.timer) clearTimeout(sim.timer);
    if (sim.approvalTimer) clearTimeout(sim.approvalTimer);

    run.seq += 1;
    run.status = 'cancelled';
    run.visible_status = 'cancelled';
    run.tool_activity = null;
    run.pending_approval = null;
    run.updated_at = nowIso();

    version.status = 'cancelled';
    version.raw_text = run.text;
    version.normalized_text = anchorTextFromMarkdown(run.text);

    // 重新生成被取消时保留原有效路径
    if (sim.isRegenerate && sim.previousActiveVersionId) {
      const turn = branch.turns.find((t) => t.question_message_id === sim.questionMessageId);
      if (turn) {
        turn.active_answer_version_id = sim.previousActiveVersionId;
      }
    }

    branch.active_run_id = null;
    branch.last_visible_status = 'cancelled';
    branch.updated_at = nowIso();
    this.simulations.delete(sim.runId);
    this.followups.finished(run);
    this.saveState();

    this.emitBranchUnread(branch.id, {
      includeStatus: true,
      lastVisibleStatus: 'cancelled',
      activeRun: null,
    });
    this.emitWsEvent({
      type: 'run.status',
      branch_id: run.branch_id,
      run_id: run.run_id,
      seq: run.seq,
      status: 'cancelled',
      visible_status: 'cancelled',
    });
  }

  private finishRunAsFailed(
    sim: ActiveSimulation,
    run: RunSnapshot,
    branch: MockBranchRecord,
    version: MessageVersionDetail,
    error: NonNullable<RunSnapshot['error']>,
  ): void {
    if (sim.timer) clearTimeout(sim.timer);
    if (sim.approvalTimer) clearTimeout(sim.approvalTimer);

    run.seq += 1;
    run.status = 'failed';
    run.visible_status = 'failed';
    run.pending_approval = null;
    run.error = error;
    run.updated_at = nowIso();

    version.status = 'failed';
    version.error = error;
    version.raw_text = run.text;
    version.normalized_text = anchorTextFromMarkdown(run.text);

    if (sim.isRegenerate && sim.previousActiveVersionId) {
      const turn = branch.turns.find((t) => t.question_message_id === sim.questionMessageId);
      if (turn) {
        turn.active_answer_version_id = sim.previousActiveVersionId;
      }
    }

    branch.active_run_id = null;
    branch.last_visible_status = 'failed';
    branch.event_version = (branch.event_version ?? 0) + 1;
    branch.unread_kind = 'danger';
    branch.updated_at = nowIso();
    this.simulations.delete(sim.runId);
    this.saveState();

    this.emitBranchUnread(branch.id, {
      includeStatus: true,
      lastVisibleStatus: 'failed',
      activeRun: null,
    });
    this.emitWsEvent({
      type: 'run.status',
      branch_id: run.branch_id,
      run_id: run.run_id,
      seq: run.seq,
      status: 'failed',
      visible_status: 'failed',
      error,
    });
  }

  private emitBranchUnread(
    branchId: string,
    opts?: {
      includeStatus?: boolean;
      lastVisibleStatus?: RunSnapshot['visible_status'] | null;
      activeRun?: import('@/types/api').ActiveRunBrief | null;
      deleted?: boolean;
      treeId?: string;
    },
  ): void {
    const cat = directory(this.state);
    const branch = opts?.deleted ? undefined : this.state.branches[branchId];
    const treeId = opts?.treeId ?? branch?.tree_id;
    if (!treeId) return;
    const tree = this.state.trees[treeId];
    if (!tree) return;
    const pid = tree.summary.project_id;
    if (pid === ARCHIVED_CHATS) return;
    if (pid !== CHATS) {
      const proj = cat.projects.find((p) => p.id === pid);
      if (!proj || proj.state !== 'active') return;
    }
    const projectTrees = roots(this.state, pid);
    let projectDanger = 0;
    let projectCompleted = 0;
    for (const t of projectTrees) {
      projectDanger += (t.root.unread === 'danger' ? 1 : 0) + (t.unread_descendant_danger ?? 0);
      projectCompleted +=
        (t.root.unread === 'completed' ? 1 : 0) + (t.unread_descendant_completed ?? 0);
    }
    const thisTree = projectTrees.find((t) => t.id === treeId);
    this.emitWsEvent({
      type: 'branch.unread',
      library_id: cat.library,
      project_id: pid,
      tree_id: treeId,
      branch_id: branchId,
      event_version: branch?.event_version ?? 0,
      unread: branch?.unread_kind ?? null,
      project_unread_danger: projectDanger,
      project_unread_completed: projectCompleted,
      tree_unread_descendant_danger: thisTree?.unread_descendant_danger ?? 0,
      tree_unread_descendant_completed: thisTree?.unread_descendant_completed ?? 0,
      ...(opts?.includeStatus
        ? {
            last_visible_status: opts.lastVisibleStatus ?? null,
            active_run: opts.activeRun ?? null,
          }
        : {}),
    });
  }

  private collectSubtreeBranchIds(rootBranchId: string): string[] {
    const result: string[] = [];
    const queue = [rootBranchId];
    while (queue.length > 0) {
      const id = queue.shift()!;
      if (!this.state.branches[id]) continue;
      result.push(id);
      for (const b of Object.values(this.state.branches)) {
        if (b.parent_branch_id === id) {
          queue.push(b.id);
        }
      }
    }
    return result;
  }

  private validateAndPrepareDraftSubmission(params: {
    branchId: string;
    kind: 'question' | 'child';
    draft_id?: string;
    draft_revision?: number;
    attachment_ids?: string[];
    focus_attachment_ids?: string[];
    forkVersionId?: string;
  }): { draft: DraftRecord | null; attachmentIds: string[]; focusIds: string[] } {
    const providedCount = [
      params.draft_id !== undefined,
      params.draft_revision !== undefined,
      params.attachment_ids !== undefined,
      params.focus_attachment_ids !== undefined,
    ].filter(Boolean).length;

    if (providedCount === 0) {
      return { draft: null, attachmentIds: [], focusIds: [] };
    }
    if (providedCount !== 4) {
      throw new ApiError(422, {
        code: 'INVALID_ATTACHMENT_INPUT',
        message:
          '提交草稿附件时必须同时提供 draft_id、draft_revision、attachment_ids 与 focus_attachment_ids。',
        retryable: false,
      });
    }

    const draft = this.state.drafts[params.draft_id!];
    if (!draft || draft.branch_id !== params.branchId || draft.kind !== params.kind) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '目标草稿不存在或归属不匹配。',
        retryable: false,
      });
    }
    reconcileDraftState(this.state, draft);

    if (draft.is_stale) {
      throw new ApiError(409, {
        code: 'HISTORICAL_VERSION_READ_ONLY',
        message: '这条分支引用的回答已经不是最新版本，这段草稿只能查看或丢弃。',
        retryable: false,
      });
    }
    if (draft.preparing_request_id) {
      throw new ApiError(409, {
        code: 'DRAFT_LOCKED',
        message: '当前草稿正在准备提交中，请稍候。',
        retryable: false,
      });
    }
    if (draft.draft_revision !== params.draft_revision) {
      throw new ApiError(409, {
        code: 'DRAFT_CONFLICT',
        message: '草稿版本已更新，请重新同步后再提交。',
        retryable: true,
      });
    }

    const notReady = draft.uploads.some((u) => u.state !== 'ready');
    if (notReady) {
      throw new ApiError(409, {
        code: 'ATTACHMENT_NOT_READY',
        message: '草稿中仍有未就绪或失败的附件，请等待完成或先处理。',
        retryable: false,
      });
    }

    const readyIds = draft.uploads
      .map((u) => u.attachment?.attachment_id)
      .filter((id): id is string => Boolean(id));
    const reqAttIds = params.attachment_ids!;
    const reqFocusIds = params.focus_attachment_ids!;

    if (
      new Set(reqAttIds).size !== reqAttIds.length ||
      new Set(reqFocusIds).size !== reqFocusIds.length
    ) {
      throw new ApiError(422, {
        code: 'INVALID_ATTACHMENT_INPUT',
        message: '附件或引用列表包含重复 ID。',
        retryable: false,
      });
    }

    if (reqAttIds.length !== readyIds.length || !reqAttIds.every((id) => readyIds.includes(id))) {
      throw new ApiError(422, {
        code: 'INVALID_ATTACHMENT_INPUT',
        message: 'attachment_ids 必须恰好等于当前草稿的全部就绪附件。',
        retryable: false,
      });
    }

    // 检查新增附件均无缺失
    for (const id of reqAttIds) {
      const dto = buildAttachmentDto(this.state, id);
      if (!dto || dto.availability === 'missing') {
        throw new ApiError(410, {
          code: 'ATTACHMENT_MISSING',
          message: '草稿中有文件已丢失的附件，请移除后再发送。',
          retryable: false,
        });
      }
    }

    const inherited = computeAuthorizedMaterials(
      this.state,
      params.branchId,
      params.forkVersionId
        ? { fork_version_id: params.forkVersionId }
        : { draft_id: draft.draft_id },
    );
    const allowedFocusSet = new Set<string>([
      ...reqAttIds,
      ...inherited.items.map((i) => i.attachment_id),
    ]);
    for (const fid of reqFocusIds) {
      if (!allowedFocusSet.has(fid)) {
        throw new ApiError(422, {
          code: 'INVALID_ATTACHMENT_INPUT',
          message: '部分附件无法引用。',
          retryable: false,
        });
      }
      const dto = buildAttachmentDto(this.state, fid);
      if (!dto || dto.availability === 'missing') {
        throw new ApiError(410, {
          code: 'ATTACHMENT_MISSING',
          message: '引用的文件已丢失，请取消引用后再发送。',
          retryable: false,
        });
      }
    }

    return { draft, attachmentIds: [...reqAttIds], focusIds: [...reqFocusIds] };
  }

  private cancelActiveRunInBranch(branchId: string): void {
    const branch = this.state.branches[branchId];
    if (!branch?.active_run_id) return;
    const sim = this.simulations.get(branch.active_run_id);
    const run = this.state.runs[branch.active_run_id];
    const version = run ? this.state.versions[run.answer_version_id] : null;
    if (sim && run && version) {
      sim.cancelRequested = true;
      this.finishRunAsCancelled(sim, run, branch, version);
    }
  }

  private visibleBranch(id: string) {
    const branch = this.state.branches[id];
    if (!branch) failure('NOT_FOUND');
    getTree(this.state, branch.tree_id);
    return branch;
  }

  private activityTime() {
    const c = directory(this.state);
    return (c.lastActivity = Math.max(Date.now(), (c.lastActivity ?? 0) + 1));
  }

  private touchRow(id: string) {
    const c = directory(this.state);
    c.activity ??= {};
    const changed = !c.lastActivity || c.activity[id] !== c.lastActivity;
    c.activity[id] = this.activityTime();
    return changed;
  }

  private markTreeUsed(branchId: string, renamed = false, item: string | null = branchId) {
    const treeId = this.state.branches[branchId].tree_id;
    const pid = this.state.trees[treeId].summary.project_id;
    const catalog = directory(this.state);
    const promoted = promoteProject(catalog, pid);
    const moved = reorderVisibleTrees(catalog, pid, (ids) => {
      const index = ids.indexOf(treeId);
      if (index > 0) ids.unshift(...ids.splice(index, 1));
    });
    const changed = item && this.touchRow(item);
    const used_at = new Date(item ? catalog.lastActivity! : this.activityTime()).toISOString();
    const project = catalog.projects.find(p=>p.id===pid);
    if (project) project.used_at = used_at;
    this.state.trees[treeId].summary.used_at = used_at;
    if (!promoted && !moved && !renamed && !changed) {
      this.emitWsEvent({type:'sidebar.used', project_id:pid,tree_id:treeId,item_id:item,used_at});
      return;
    }
    this.emitWsEvent({
      type: 'catalog.changed',
      library_id: catalog.library,
      catalog_revision: ++catalog.revision,
      project_ids: [pid],
      tree_ids: moved || renamed || changed ? [treeId] : [],
    });
  }

  private markDraftUsed(draft: DraftRecord) {
    const child = draft.kind === 'child';
    this.markTreeUsed(draft.branch_id, child && !visibleChild(draft), child ? draft.draft_id : draft.branch_id);
  }

  private notifyDraftRemoval(draft: DraftRecord) {
    const c = directory(this.state);
    const tree = this.state.branches[draft.branch_id].tree_id;
    if (c.activity) delete c.activity[draft.draft_id];
    this.emitWsEvent({
      type: 'catalog.changed', library_id: c.library, catalog_revision: ++c.revision,
      project_ids: [this.state.trees[tree].summary.project_id], tree_ids: [tree],
    });
  }

  private freezeTree(id: string, remove: boolean) {
    for (const [key, pending] of this.asyncRequests) {
      if (pending.treeId === id && pending.status.status === 'preparing')
        void this.api.cancelPreparation(key);
    }
    for (const draft of Object.values(this.state.drafts)) {
      if (this.state.branches[draft.branch_id]?.tree_id !== id) continue;
      for (const upload of draft.uploads) {
        if (upload.state !== 'reserved' && upload.state !== 'uploading') continue;
        upload.state = 'failed';
        upload.error = { code: 'UPLOAD_INTERRUPTED', message: '上传已中断', retryable: false };
        draft.draft_revision++;
      }
    }
    if (remove)
      for (const bid of this.state.trees[id].branch_ids) this.cancelActiveRunInBranch(bid);
  }

  private rememberQuestion(
    pid: string, id: string, model: string, effort: string | null,
    admitted: number, root = false, updateAccount = true,
  ) {
    const { settings, capabilities } = this.state;
    const pref = settings.harness_preferences[id];
    const unconfirmed = capabilities.models.find((m) => m.id === model)?.catalog_status === 'unconfirmed';
    const choice = unconfirmed ? null : { model, effort };
    const catalog = directory(this.state);
    const project = catalog.projects.find((p) => p.id === pid);
    let changed = false;
    if (project && choice) {
      const times = this.choiceTimes.get(pid) ?? new Map<string, number>();
      if (admitted > (times.get(id) ?? 0)) {
        const saved = project.question_choices;
        const last = saved && admitted < (times.get(saved.last_harness_id) ?? 0)
          ? saved.last_harness_id : id;
        times.set(id, admitted);
        this.choiceTimes.set(pid, times);
        changed = last !== saved?.last_harness_id || !sameChoice(saved.by_harness[id], choice);
        project.question_choices = {
          last_harness_id: last,
          by_harness: { ...saved?.by_harness, [id]: choice },
        };
      }
    }
    if (project?.development || !updateAccount) return changed;
    const update = choice && pref && !pref.hidden_models.includes(model) && !sameChoice(pref.default, choice);
    const updateRoot = root &&
      (settings.last_root_harness_id !== id || !sameChoice(settings.last_root_combo, choice));
    if (updateRoot) {
      settings.last_root_harness_id = id;
      settings.last_root_combo = choice;
    }
    if (update) pref.default = choice;
    if (update || updateRoot || !settings.first_use_confirmed) settings.settings_revision++;
    settings.first_use_confirmed = true;
    return changed;
  }

  private newTree(req: CreateTreeRequest) {
    if (req.harness_id === undefined) failure('VALIDATION_ERROR');
    if (req.harness_id === null && !req.reuse_blank) failure('HARNESS_REQUIRED');
    this.checkHarness(req.harness_id ?? undefined);
    const title = req.title.trim();
    if (!title) failure('VALIDATION_ERROR');
    const now = nowIso();
    const treeId = generateUuid();
    const rootBranchId = generateUuid();

    const harness = req.harness_id;
    const settings = this.state.settings;
    const last =
      req.reuse_blank && harness === settings.last_root_harness_id
        ? settings.last_root_combo
        : null;
    const project = directory(this.state).projects.find((item) => item.id === req.project_id);
    const defaults = harness
      ? project?.question_choices?.by_harness[harness] ?? settings.harness_preferences[harness]?.default ?? last
      : null;
    const rootBranch: MockBranchRecord = {
      harness_id: harness,
      next_model: req.harness_id === null ? null : defaults?.model ?? this.state.capabilities.default_model,
      next_effort: req.harness_id === null ? null : defaults?.model ? defaults.effort : this.state.capabilities.default_effort,
      id: rootBranchId,
      tree_id: treeId,
      parent_branch_id: null,
      source_anchor_id: null,
      title,
      depth: 0,
      session_generation: 1,
      created_at: now,
      updated_at: now,
      turns: [],
      active_run_id: null,
      last_visible_status: null,
    };

    const summary: TreeSummary = {
      project_id: req.project_id,
      root: buildBranchNodeSummary(rootBranch, this.state),
      id: treeId,
      title,
      root_branch_id: rootBranchId,
      revision: 1,
      branch_count: 1,
      created_at: now,
      updated_at: now,
    };

    this.state.branches[rootBranchId] = rootBranch;
    this.touchRow(rootBranchId);
    this.state.trees[treeId] = { summary, branch_ids: [rootBranchId] };
    this.state.usage_by_branch[rootBranchId] = {
      generation: 1,
      seq: 1,
      remaining_percent: 100,
    };
    return summary;
  }
  private purge(treeId: string) {
    this.syncIndex.clear();
    const tree = this.state.trees[treeId];
    if (!tree) return;
    const c = directory(this.state);
    c.order[tree.summary.project_id] = c.order[tree.summary.project_id].filter(
      (id) => id !== treeId,
    );
    for (const bid of tree.branch_ids) {
      for (const turn of this.state.branches[bid].turns) {
        delete this.state.question_files_by_qv[turn.question_version_id];
        for (const av of turn.answer_version_ids) {
          delete this.state.versions[av];
          delete this.state.historical_subsequent[av];
        }
      }
    }
    for (const bid of tree.branch_ids) {
      this.cancelActiveRunInBranch(bid);
      delete c.activity?.[bid];
      delete this.state.branches[bid];
      delete this.state.usage_by_branch[bid];
      for (const [did, d] of Object.entries(this.state.drafts)) {
        if (d.branch_id === bid) {
          delete directory(this.state).activity?.[did];
          delete this.state.drafts[did];
        }
      }
    }
    for (const [aid, anchor] of Object.entries(this.state.anchors)) {
      if (tree.branch_ids.includes(anchor.child_branch_id)) {
        delete this.state.anchors[aid];
      }
    }
    delete this.state.trees[treeId];
    cleanupOrphanAttachmentsAndBlobs(this.state);
  }
  private sweepCatalog() {
    const c = directory(this.state);
    for (const op of [...c.ops]) {
      if (Date.parse(op.expires_at) > Date.now()) continue;
      c.ops = c.ops.filter((o) => o.id !== op.id);
      if (op.kind === 'delete_tree') this.purge(op.target_id);
      if (op.kind === 'delete_project') {
        for (const id of c.order[op.project_id]) this.purge(id);
        delete c.order[op.project_id];
        c.projects = c.projects.filter((p) => p.id !== op.project_id);
      }
      c.revision++;
      this.saveState();
    }
    return c;
  }
  private createApiClient(): CurioApiClient {
    const results = new Map<string, { hash: string; value: CatalogResult }>();
    let library = '';
    const readLibrary = (required = true) => {
      if (required && !library) failure('VALIDATION_ERROR');
      const current = directory(this.state).library;
      if (library && library !== current) failure('LIBRARY_CHANGED');
      return current;
    };
    const treeList = (pid: string, limit: number, target?: string) => {
      if (pid !== CHATS) getProject(this.state, pid);
      const trees = roots(this.state, pid);
      const blank = pid === CHATS
        ? trees.findIndex((tree) => !this.state.branches[tree.root_branch_id].turns.length)
        : -1;
      const chat_draft = blank < 0 ? null : trees.splice(blank, 1)[0];
      const parents = new Set(Object.values(this.state.drafts).filter(visibleChild).map((d) => d.branch_id));
      return {
        ...snapshot(this.state), project_id: pid, trees, chat_draft,
        flat: limit ? flatPage(this.state, trees, limit, target) : null,
        root_child_draft_tree_ids: trees.filter((t) => parents.has(t.root_branch_id)).map((t) => t.id),
      };
    };
    return {
      setLibrary: (value) => {
        library = value;
      },
      listProjects: async (state = 'active', hint) => {
        const c = this.sweepCatalog();
        const projects = c.projects
          .filter(
            (p) =>
              p.state === state &&
              !c.ops.some((o) => o.target_id === p.id && o.kind === 'delete_project'),
          )
          .map((p) => count(this.state, p));
        const [mode, ...opened] = (hint ?? '').split(',');
        const groups = projects
          .filter((p, i) => opened.includes(p.id) || (!i && opened.includes('first')))
          .slice(0, pageSize())
          .map((p) => p.id);
        const hasChats = roots(this.state, CHATS).length > 0;
        if (hasChats) groups.push(CHATS);
        const sidebar = hint && state === 'active' ? groups.map((pid) => {
          const size = pageSize(pid);
          const group = treeList(pid, mode === 'tree' ? 0 : size);
          const partial = group.trees.length > size;
          if (partial) {
            const visible = new Set(group.flat?.rows.map((r) => r.tree_id));
            group.trees = group.flat
              ? group.trees.filter((t) => visible.has(t.id))
              : group.trees.slice(0, size);
            const members = new Set(group.trees.map((t) => t.id));
            group.root_child_draft_tree_ids = group.root_child_draft_tree_ids.filter((id) => members.has(id));
          }
          return { ...group, partial };
        }) : undefined;
        return {
          ...snapshot(this.state),
          ...(sidebar && { sidebar }),
          branchSync: this.branchSync && state === 'active',
          voice: state === 'active' ? {
            settings_revision: this.state.settings.settings_revision,
            ready: this.speechInstalled(),
            enabled: this.state.settings.voice_input !== false && this.speechInstalled(),
            downloading: false,
          } : null,
          projects,
          has_chats: hasChats,
          archived_chats: state === 'archived'
            ? (c.order[ARCHIVED_CHATS] ?? []).map((tid) => {
                const { id, title, revision } = this.state.trees[tid].summary;
                return { id, title, revision };
              })
            : [],
          operations: structuredClone(c.ops),
          pending_delete_count: c.ops.filter((o) => o.kind !== 'archive_project').length,
        };
      },
      listTrees: async (pid, limit = 0, target) => {
        this.sweepCatalog();
        return treeList(pid, limit, target);
      },
      legacyTitles: async (id) => {
        getTree(this.state, id);
        return directory(this.state).legacy[id] ?? { tree_title: null, root_title: null };
      },
      impact: async (kind, id) => preview(this.state, kind, id),
      exportProject: async (pid) => {
        const { id, title } = getProject(this.state, pid);
        return {
          kind: 'project',
          export_version: 4,
          exported_at: nowIso(),
          project: { id, title },
          trees: roots(this.state, pid).map((t) => exportTreeData(this.state, t)),
        };
      },
      development: async <T>(path: string, payload: object) => {
        const data = payload as { path?: string; name?: string; action?: string; text?: string };
        const directory = data.path || '/workspace';
        if (path.endsWith('/working-directory')) {
          const p = getProject(this.state, path.split('/')[2]);
          p.development = data.path
            ? { id: generateUuid(), path: data.path, environment: 'Mock' }
            : undefined;
          this.sweepCatalog().revision++;
          return { development: p.development } as T;
        }
        if (path === '/development/sessions/list') return { sessions: [], unavailable: [] } as T;
        if (path === '/development/sessions/preview') return failure('NOT_FOUND');
        if (path === '/development/sessions/import')
          return { imported: [], skipped: [], failed: (payload as { session_ids: string[] }).session_ids } as T;
        if (path === '/development/directories/imports') {
          const used = new Set(this.sweepCatalog().projects.map((p) => p.development?.path));
          return [
            { import_id: '1'.repeat(64), path: '/workspace/site', named_by: ['opencode'], names: { codex: 'site', opencode: '官网' } },
            { import_id: '2'.repeat(64), path: '/workspace/api', named_by: [], names: { codex: 'api', dsh: 'api' } },
          ].filter((item) => !used.has(item.path)) as T;
        }
        if (path.startsWith('/development/directories'))
          return {
            path: data.name ? directory + '/' + data.name : directory,
            parent: '/',
            environment: 'Mock',
            entries: [{ name: 'demo', folder: true }],
            next_offset: null,
          } as T;
        if (path.endsWith('/events'))
          return { done: true, data: '', questions: [], cursor: 0 } as T;
        if (path.endsWith('/terminals') && data.action === 'list') return [] as T;
        if (
          path.endsWith('/files') &&
          ['status', 'tree_status', 'diff', 'history', 'worktrees'].includes(data.action ?? '')
        ) {
          const { mockGitStatus, mockGitTreeStatus, mockGitHistory, mockGitPatch } = await import(
            './gitPanel'
          );
          const { project_id, scope, revision } = payload as { project_id: string; scope?: string; revision?: string };
          if (data.action === 'history') return mockGitHistory() as T;
          if (data.action === 'diff') return mockGitPatch(data.path ?? '', scope) as T;
          const root = getProject(this.state, project_id).development?.path ?? directory;
          if (data.action === 'tree_status') {
            const tree = mockGitTreeStatus(root);
            return (revision === tree.revision ? { unchanged: true } : tree) as T;
          }
          const status = mockGitStatus(root);
          if (data.action === 'worktrees') {
            return { views: status.worktrees } as T;
          }
          return (revision === status.revision ? { unchanged: true } : status) as T;
        }
        if (path.endsWith('/files') && (data.action === 'list' || data.action === 'search')) {
          const mockEntries: Record<string, { name: string; folder: boolean }[]> = {
            '': [
              { name: 'dist', folder: true },
              { name: 'docs', folder: true },
              { name: 'src', folder: true },
              { name: '.env', folder: false },
              { name: 'notes.md', folder: false },
              { name: 'sample.txt', folder: false },
            ],
            docs: [{ name: '指南.md', folder: false }],
            src: [
              { name: 'main.ts', folder: false },
              { name: 'theme.css', folder: false },
            ],
            dist: [{ name: 'bundle.js', folder: false }],
          };
          if (data.action === 'search') {
            const query = (payload as { query: string }).query.toLowerCase();
            const items = Object.entries(mockEntries).flatMap(([folder, rows]) =>
              !query && folder ? [] : rows.map(row => ({
                path: (folder ? folder + '/' : '') + row.name + (row.folder ? '/' : ''),
                kind: row.folder ? 'directory' : 'file',
              })),
            ).filter(item => {
              let pos = 0;
              for (const char of item.path.toLowerCase()) if (query[pos] === char) pos++;
              return pos === query.length;
            });
            return {items, complete: true} as T;
          }
          return { entries: mockEntries[data.path ?? ''] ?? [], next_offset: null } as T;
        }
        if (data.action === 'read') return { text: 'Mock', revision: '1' } as T;
        throw new Error('模拟工作区不执行部署机操作。');
      },
      catalog: async (action, cond) => {
        const c = this.sweepCatalog(),
          s = this.state;
        if (cond.library !== c.library) failure('LIBRARY_CHANGED');
        if (action.kind === 'project_order') {
          const known = new Set(c.projects.map(p => p.id));
          if (action.ids.some(id => !known.has(id)) ||
              (action.moved_project_id != null && !known.has(action.moved_project_id)))
            failure('NOT_FOUND');
        }
        const old = results.get(cond.key),
          hash = JSON.stringify([action, cond]);
        if (old) {
          if (old.hash !== hash) failure('KEY_CONFLICT');
          const prev = old.value;
          const owner =
            c.projects.find((x) => x.id === prev.project?.id && x.state === 'active') ?? null;
          const pid = s.trees[prev.target_id]?.summary.project_id;
          const tree =
            pid && (pid === CHATS || c.projects.some((x) => x.id === pid && x.state === 'active'))
              ? (roots(s, pid).find((x) => x.id === prev.target_id) ?? null)
              : null;
          const operation =
            prev.operation &&
            (c.ops.find((o) => o.id === prev.operation?.id) ?? {
              ...prev.operation,
              state:
                prev.operation.state === 'undone' ? ('undone' as const) : ('superseded' as const),
            });
          return {
            ...prev,
            ...snapshot(s),
            project: owner ? count(s, owner) : null,
            tree,
            root_branch: tree?.root ?? null,
            operation,
            replayed: true,
          };
        }
        if (
          !['rename_tree', 'confirm', 'undo'].includes(action.kind) &&
          cond.revision !== c.revision
        )
          failure('CATALOG_CONFLICT');
        const imported: string[] = [];
        let reused = false;
        let unchanged = false;
        let t: TreeSummary | null = null,
          p: Project | null = null,
          op: CatalogOperation | null = null;
        const now = nowIso();
        const active = c.projects.filter((x) => x.state === 'active').map((x) => x.id);
        switch (action.kind) {
          case 'color_project': {
            p = getProject(s, action.id);
            const color =
              action.icon_color === 'random'
                ? mockProjectColor(c.projects)
                : action.icon_color.toUpperCase();
            if (!/^#[0-9A-F]{6}$/.test(color)) failure('VALIDATION_ERROR');
            if (color !== p.icon_color) {
              p.icon_color = color;
              p.updated_at = now;
            } else unchanged = true;
            break;
          }
          case 'import_projects': {
            const paths = new Set(c.projects.map((item) => item.development?.path));
            for (const item of action.imports) {
              if (paths.has(item.working_directory)) failure('CATALOG_CONFLICT');
              paths.add(item.working_directory);
              if (!item.title.trim()) failure('VALIDATION_ERROR');
            }
            for (const item of action.imports) {
              const title = item.title.trim();
              p = project(title, generateUuid(), c.projects);
              p.development = { id: generateUuid(), path: item.working_directory, environment: 'Mock' };
              c.projects.unshift(p);
              c.order[p.id] = [];
              imported.push(p.id);
            }
            break;
          }
          case 'create_project':
          case 'rename_project': {
            const title = action.title.trim();
            if (!title) failure('VALIDATION_ERROR');
            if (action.kind === 'create_project') {
              if (action.import_id && c.projects.some((x) => x.development?.path === action.working_directory))
                failure('CATALOG_CONFLICT');
              p = project(title, generateUuid(), c.projects);
              if (action.working_directory)
                p.development = {
                  id: generateUuid(),
                  path: action.working_directory,
                  environment: 'Mock',
                };
              c.projects.unshift(p);
              c.order[p.id] = [];
            } else {
              p = getProject(s, action.id);
              p.title = title;
            }
            break;
          }
          case 'create_tree':
            if (action.body.project_id === CHATS) {
              if (!action.body.reuse_blank) failure('VALIDATION_ERROR');
              c.order[CHATS] ??= [];
            } else getProject(s, action.body.project_id);
            if (action.body.reuse_blank) {
              if (!['新建对话', '新建会话'].includes(action.body.title)) failure('VALIDATION_ERROR');
              const blank = roots(s, action.body.project_id).find(
                (tree) => (tree.project_id === CHATS || ['新建对话', '新建会话'].includes(tree.title)) &&
                  !s.branches[tree.root_branch_id].turns.length,
              );
              if (blank) {
                t = blank;
                reused = true;
                break;
              }
            }
            t = this.newTree(action.body);
            c.order[t.project_id].unshift(t.id);
            promoteProject(c, t.project_id);
            break;
          case 'rename_tree':
          case 'move_tree': {
            if (action.kind === 'move_tree' && action.from === ARCHIVED_CHATS && action.to === CHATS) {
              t = s.trees[action.id]?.summary;
              if (!t || t.project_id !== ARCHIVED_CHATS) failure('NOT_FOUND');
            } else t = getTree(s, action.id).summary;
            if (
              t.revision !== (action.kind === 'move_tree' ? action.revision : action.body.revision)
            )
              failure('REVISION_CONFLICT');
            if (action.kind === 'rename_tree') {
              s.branches[t.root_branch_id].title = t.title = action.body.title.trim();
            } else {
              if (t.project_id !== action.from || action.from === action.to)
                failure('INVALID_PROJECT_STATE');
              if (action.from === CHATS && !s.branches[t.root_branch_id].turns.length)
                failure('INVALID_PROJECT_STATE');
              if (action.from === CHATS && action.to === ARCHIVED_CHATS) {
                c.order[ARCHIVED_CHATS] ??= [];
                this.freezeTree(action.id, false);
              } else if (action.from !== ARCHIVED_CHATS) getProject(s, action.to);
              c.order[action.from] = c.order[action.from].filter((id) => id !== action.id);
              c.order[action.to].unshift(action.id);
              t.project_id = action.to;
            }
            t.revision++;
            break;
          }
          case 'project_order': {
            const next = ordered(c.projects, active, action.ids, (x) => x.id);
            const moved = action.moved_project_id;
            if (moved == null) failure('PROJECT_ORDER_MANAGED');
            const others = active.filter(id => id !== moved);
            if (!active.includes(moved) ||
                action.ids.filter(id => id !== moved).some((id, i) => id !== others[i]))
              failure('INVALID_ORDER');
            unchanged = active.indexOf(moved) === action.ids.indexOf(moved);
            c.projects = next;
            break;
          }
          case 'restore_project': {
            p = getProject(s, action.id, true);
            if (p.state !== 'archived') failure('INVALID_PROJECT_STATE');
            p.state = 'active';
            p.archived_at = null;
            c.ops = c.ops.filter((o) => o.target_id !== action.id);
            break;
          }
          case 'undo': {
            const known = c.ops.find((o) => o.id === action.id);
            if (!known) failure('OPERATION_CLOSED');
            c.ops = c.ops.filter((o) => o.id !== action.id);
            op = { ...known, state: 'undone' };
            if (op.kind === 'archive_project') {
              const owner = getProject(s, op.project_id, true);
              owner.state = 'active';
              owner.archived_at = null;
            }
            if (op.kind === 'delete_tree') s.trees[op.target_id].summary.revision++;
            break;
          }
          case 'confirm': {
            const v = action.impact,
              id = v.tree_id ?? v.project_id;
            if (preview(s, v.action, id).impact_digest !== v.impact_digest)
              failure('IMPACT_CHANGED');
            if (v.action === 'archive_project') {
              if (active.length === 1) failure('LAST_ACTIVE_PROJECT');
              if (c.ops.some((o) => o.project_id === id && o.kind === 'delete_tree'))
                failure('PENDING_DELETIONS');
              const owner = getProject(s, id);
              owner.state = 'archived';
              owner.archived_at = now;
            } else {
              if (v.tree_id) s.trees[v.tree_id].summary.revision++;
            }
            for (const tid of v.tree_id ? [v.tree_id] : c.order[id])
              this.freezeTree(tid, v.action !== 'archive_project');
            c.ops = c.ops.filter((o) => o.target_id !== id);
            op = {
              kind: v.action,
              id: generateUuid(),
              target_id: id,
              target_title: v.tree_title ?? v.project_title,
              project_id: v.project_id,
              state: 'open',
              created_at: now,
              expires_at: new Date(Date.now() + 5000).toISOString(),
            };
            c.ops.push(op);
          }
        }
        if (!reused && !unchanged) {
          c.revision++;
          this.saveState();
          this.emitWsEvent({
            type: 'catalog.changed',
            library_id: c.library,
            catalog_revision: c.revision,
            project_ids: action.kind === 'project_order' ? [action.moved_project_id!]
              : imported.length ? imported : action.kind === 'move_tree' ? [action.from, action.to]
              : [t?.project_id ?? p?.id ?? op!.project_id],
            tree_ids: t ? [t.id] : op?.kind === 'delete_tree' ? [op.target_id] : [],
          });
        }
        const tree = t && t.project_id !== ARCHIVED_CHATS
          ? (roots(s, t.project_id).find((x) => x.id === t?.id) ?? null) : null;
        const value = {
          ...snapshot(s),
          replayed: false,
          reused,
          tree,
          root_branch: tree?.root ?? null,
          project: p ? count(s, p) : null,
          operation: op,
          target_id: t?.id ?? p?.id ?? op?.target_id ?? ('id' in action ? action.id : c.library),
        };
        results.set(cond.key, { hash, value: structuredClone(value) });
        return value;
      },
      getTree: async (treeId: string): Promise<TreeDetail> => {
        const tree = getTree(this.state, treeId);
        if (!tree) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标对话不存在。',
            retryable: false,
          });
        }
        const branches = tree.branch_ids
          .map((id) => this.state.branches[id])
          .filter((b): b is MockBranchRecord => Boolean(b))
          .map((b) => buildBranchNodeSummary(b, this.state));
        return {
          ...snapshot(this.state),
          project_id: tree.summary.project_id,
          id: tree.summary.id,
          title: tree.summary.title,
          root_branch_id: tree.summary.root_branch_id,
          revision: tree.summary.revision,
          created_at: tree.summary.created_at,
          updated_at: tree.summary.updated_at,
          branches,
        };
      },

      renameBranch: async (branchId: string, req: RenameRequest): Promise<RenameBranchResponse> => {
        const branch = this.visibleBranch(branchId);
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        const tree = this.state.trees[branch.tree_id];
        if (tree && tree.summary.revision !== req.revision) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '树版本冲突，已刷新最新结构，请重新确认重命名。',
            retryable: true,
          });
        }
        const now = nowIso();
        branch.title = req.title.trim() || branch.title;
        if (!branch.parent_branch_id) tree.summary.title = branch.title;
        branch.updated_at = now;
        if (branch.source_anchor_id && this.state.anchors[branch.source_anchor_id]) {
          this.state.anchors[branch.source_anchor_id].child_branch_title = branch.title;
        }
        if (tree) {
          tree.summary.revision += 1;
          tree.summary.updated_at = now;
        }
        this.saveState();

        if (tree) {
          this.emitWsEvent({
            type: 'tree.changed',
            tree_id: tree.summary.id,
            revision: tree.summary.revision,
            reason: 'branch_renamed',
          });
        }

        return {
          id: branch.id,
          tree_id: branch.tree_id,
          title: branch.title,
          revision: tree?.summary.revision ?? 1,
          updated_at: now,
        };
      },

      setBranchTodo: async (branchId, todo) => {
        const branch = this.visibleBranch(branchId);
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        const tree = this.state.trees[branch.tree_id].summary;
        if (Boolean(branch.todo) !== todo) {
          branch.todo = todo;
          tree.revision++;
          directory(this.state).revision++;
          this.saveState();
          this.emitWsEvent({
            type: 'catalog.changed',
            ...snapshot(this.state),
            project_ids: [tree.project_id],
            tree_ids: [tree.id],
          });
        }
        return { ...snapshot(this.state), todo, project_id: tree.project_id, tree_id: tree.id };
      },

      markBranchRead: async (
        branchId: string,
        eventVersion: number,
      ): Promise<MarkBranchReadResponse> => {
        const branch = this.visibleBranch(branchId);
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        const currentEvent = branch.event_version ?? 0;
        const currentRead = branch.read_version ?? 0;
        const target = Math.min(Math.max(0, Math.floor(eventVersion)), currentEvent);
        if (target > currentRead) {
          branch.read_version = target;
          branch.unread_kind = target === currentEvent ? null : (branch.unread_kind ?? null);
          this.saveState();
          this.emitBranchUnread(branchId);
        }
        return {
          branch_id: branchId,
          event_version: currentEvent,
          read_version: branch.read_version ?? 0,
          unread: branch.unread_kind ?? null,
        };
      },

      deleteBranch: async (branchId: string, revision: number): Promise<void> => {
        const branch = this.visibleBranch(branchId);
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        if (branch.parent_branch_id === null) {
          throw new ApiError(403, {
            code: 'PERMISSION_DENIED',
            message: '主对话请通过「删除对话」操作删除。',
            retryable: false,
          });
        }
        const tree = this.state.trees[branch.tree_id];
        if (tree && tree.summary.revision !== revision) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '对话内容已变化，请刷新后再次确认删除。',
            retryable: true,
          });
        }

        const subtreeIds = this.collectSubtreeBranchIds(branchId);
        const subtreeSet = new Set(subtreeIds);
        const hadUnread = subtreeIds.some((id) => Boolean(this.state.branches[id]?.unread_kind));

        for (const id of subtreeIds) {
          this.cancelActiveRunInBranch(id);
          delete directory(this.state).activity?.[id];
          delete this.state.branches[id];
          delete this.state.usage_by_branch[id];
          for (const [did, d] of Object.entries(this.state.drafts)) {
            if (d.branch_id === id) {
              delete directory(this.state).activity?.[did];
              delete this.state.drafts[did];
            }
          }
        }
        for (const [aid, anchor] of Object.entries(this.state.anchors)) {
          if (subtreeSet.has(anchor.child_branch_id)) {
            delete this.state.anchors[aid];
          }
        }
        cleanupOrphanAttachmentsAndBlobs(this.state);

        if (tree) {
          tree.branch_ids = tree.branch_ids.filter((id) => !subtreeSet.has(id));
          tree.summary.branch_count = tree.branch_ids.length;
          tree.summary.revision += 1;
          tree.summary.updated_at = nowIso();
          this.saveState();

          this.emitWsEvent({
            type: 'tree.changed',
            tree_id: tree.summary.id,
            revision: tree.summary.revision,
            reason: 'branch_deleted',
          });
          if (hadUnread) {
            this.emitBranchUnread(branchId, { deleted: true, treeId: tree.summary.id });
          }
        }
      },

      sideChat: mockSideChats(),
      getBranch: async (branchId: string): Promise<BranchDetail> => {
        return this.buildBranchDetail(branchId);
      },

      getSwitchHistory: async (branchId, params = {}) => {
        const items: import('@/types/api').SwitchTurn[] = [];
        let child = this.buildBranchDetail(branchId);
        const revision = child.revision;
        const seen = new Set<string>();
        while (child.source?.origin === 'harness_switch' && !seen.has(child.id)) {
          seen.add(child.id);
          const parent = this.buildBranchDetail(child.source.parent_branch_id);
          const anchor = child.source.anchor.message_version_id;
          const end = parent.turns.findIndex((t) => t.active_answer_version_id === anchor);
          if (end < 0) failure('NOT_FOUND');
          const block: typeof items = [];
          for (const t of parent.turns.slice(0, end + 1)) {
            const answer = t.answer_versions.find(
              (a) => a.id === t.active_answer_version_id && a.status === 'completed',
            );
            if (answer)
              block.push({
                branch_id: parent.id,
                harness_id: parent.harness_id!,
                question_version_id: t.question_version_id,
                question_message_id: t.question_message_id,
                question_created_at: t.question_created_at,
                question_files: t.question_files,
                path_spans: t.path_spans,
                question_text: t.question_text,
                answer: { ...answer, anchors: [] },
                source: block.length ? null : parent.source,
              });
          }
          items.unshift(...block);
          child = parent;
        }
        const cursor = params.before ?? params.after ?? params.at;
        const index = cursor
          ? items.findIndex((t) => t.question_version_id === cursor)
          : items.length;
        if (!items.length || index < 0) failure('NOT_FOUND');
        const end = params.after
          ? Math.min(items.length, index + 21)
          : index + Number(!!params.at);
        const start = params.after ? index + 1 : Math.max(0, end - 20);
        return {
          library_id: readLibrary(),
          branch_id: branchId,
          revision,
          items: items.slice(start, end),
          has_before: start > 0,
          has_after: end < items.length,
        };
      },

      syncBranch: async (branchId, read, base) => {
        const scope = readLibrary();
        const detail = this.buildBranchDetail(branchId);
        const at = read.mode === 'tail' ? null : read.at;
        const history = at ? historicalLocation(this.state, at) : undefined;
        const question = history?.branch === branchId ? history.question : undefined;
        const result = {
          ...this.syncIndex.read(scope, detail, read, base, question),
          ...this.followups.meta(branchId),
        };
        if (read.mode !== 'tail' && read.mode !== 'locate') return result;
        const empty = !Object.values(this.state.drafts).some((d) => d.branch_id === branchId);
        return { ...result, drafts_empty: empty };
      },
      getBranchActivity: async (branchId) => {
        const library_id = readLibrary();
        const branch = this.visibleBranch(branchId);
        if (!branch) failure('NOT_FOUND');
        const run = branch.active_run_id && this.state.runs[branch.active_run_id];
        return {
          library_id,
          branch_id: branchId,
          active_run:
            run && ['running', 'queued', 'cancelling'].includes(run.status)
              ? structuredClone(run)
              : null,
        };
      },
      getBranchPreview: async (branchId: string) => {
        const detail = this.buildBranchDetail(branchId);
        return projectBranchPreview(detail, detail.active_run);
      },

      getVersion: async (versionId: string): Promise<VersionLookupResponse> => {
        readLibrary(false);
        const history = historicalLocation(this.state, versionId);
        const answer = this.state.versions[versionId] ?? history?.turn.answer_version;
        const owner =
          answer?.branch_id ??
          history?.branch ??
          Object.values(this.state.branches).find((b) =>
            b.turns.some((t) => t.question_version_id === versionId),
          )?.id;
        if (!owner) failure('NOT_FOUND');
        const branch = this.visibleBranch(owner);
        const current = branch.turns.find(
          (t) => t.question_version_id === versionId || t.answer_version_ids.includes(versionId),
        );
        const prior = current?.previous_questions?.[versionId];
        const turn = current ? { ...current, ...prior } : history?.turn;
        const question = prior?.question_version_id ?? current?.question_version_id ?? history?.question;
        if (!turn || !question) failure('NOT_FOUND');
        const version: MessageVersionDetail | undefined | null =
          versionId === question
            ? {
                id: question,
                branch_id: owner,
                role: 'user',
                message_id: turn.question_message_id,
                raw_text: turn.question_text,
                normalized_text: turn.question_text,
                normalization_version: NORMALIZATION_VERSION,
                version_index: 1,
                model: null,
                effort: null,
                search_enabled: false,
                status: 'completed',
                error: null,
                run_id: null,
                created_at: turn.question_created_at,
                anchors: [],
              }
            : answer;
        if (!version) failure('NOT_FOUND');
        const run = library && branch.active_run_id && this.state.runs[branch.active_run_id];
        const display =
          run && run.message_id === turn.question_message_id
            ? run.answer_version_id
            : current?.active_answer_version_id;
        const isHistorical = !current || (versionId !== question && versionId !== display);
        const subsequentTurns = structuredClone(
          this.state.historical_subsequent[versionId] ?? history?.later ?? [],
        ).map((st) => ({
          ...st,
          question_files:
            st.question_files ??
            buildQuestionFilesDto(this.state, `qv-hist-${st.question_message_id}`),
        }));
        const qFiles = history?.turn.question_files
          ? structuredClone(history.turn.question_files)
          : buildQuestionFilesDto(this.state, question);
        return {
          version: {
            ...structuredClone(version),
            anchors: this.getLivingAnchorsForVersion(versionId),
          },
          branch_id: branch.id,
          tree_id: branch.tree_id,
          is_historical: isHistorical,
          question_message_id: turn.question_message_id,
          path_spans: turn.path_spans,
          question_text: turn.question_text,
          question_created_at: turn.question_created_at,
          subsequent_turns: subsequentTurns,
          question_files: qFiles,
        };
      },

      createChildBranch: async (
        branchId: string,
        req: CreateChildBranchRequest,
        idempotencyKey: string,
      ): Promise<CreateChildBranchAccepted> => {
        this.checkHarness(req.harness_id);
        const normalizedReq = {
          ...req,
          anchor: req.anchor?.kind === 'selection' ? { ...req.anchor, kind: undefined } : req.anchor,
          focus_attachment_ids: req.focus_attachment_ids
            ? [...req.focus_attachment_ids].sort()
            : undefined,
        };
        const fingerprint = JSON.stringify({ branchId, req: normalizedReq });
        const cached = this.checkIdempotency<CreateChildBranchAccepted>(
          idempotencyKey,
          fingerprint,
        );
        if (cached) return cached;

        const parent = this.visibleBranch(branchId);
        if (!parent) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '父分支不存在。',
            retryable: false,
          });
        }
        const tree = this.state.trees[parent.tree_id];
        if (!tree || tree.summary.revision !== req.revision || req.question.includes('[冲突]')) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '树结构版本冲突，请刷新后再试。',
            retryable: true,
          });
        }

        const sourceVersion = this.validateChildAnchor(parent, req.anchor);
        if (!req.question.trim()) {
          throw new ApiError(422, { code: 'VALIDATION_ERROR', message: '请输入问题。', retryable: false });
        }
        const { draft, attachmentIds, focusIds } = this.validateAndPrepareDraftSubmission({
          branchId,
          kind: req.origin ? 'question':'child',
          draft_id: req.draft_id,
          draft_revision: req.draft_revision,
          attachment_ids: req.attachment_ids,
          focus_attachment_ids: req.focus_attachment_ids,
          forkVersionId: sourceVersion.id,
        });

        if (
          req.origin &&
          (!draft ||
            req.anchor.kind !== 'answer' ||
            !req.harness_id ||
            parent.harness_id === req.harness_id ||
            draft.harness_id !== req.harness_id ||
            draft.question !== req.question ||
            draft.model !== req.model ||
            draft.effort !== req.effort ||
            parent.active_run_id ||
            sourceVersion.id !== this.buildBranchDetail(branchId).current_tip_version_id)
        )
          failure('INVALID_ANCHOR');
        if (
          !req.origin &&
          draft &&
          findDraftByScope(this.state, branchId, 'child', req.anchor) !== draft
        ) {
          throw new ApiError(422, {
            code: 'INVALID_ANCHOR',
            message: '分支来源与草稿不符。',
            retryable: false,
          });
        }
        const sourceQuote = req.anchor.kind === 'answer' ? undefined : req.anchor.exact_text;
        // 校验超限
        if (req.question.includes('[超限]')) {
          throw new ApiError(422, {
            code: 'INPUT_TOO_LONG',
            message: '输入超出当前模型上下文窗口上限，请缩短问题或切换模型。',
            retryable: false,
          });
        }

        // 校验模型与档位
        const { resolvedModel, resolvedEffort, searchEnabled } = this.validateModelAndEffort(
          req.model,
          req.effort,
          req.harness_id,
        );

        const inherited = computeAuthorizedMaterials(this.state, branchId, {
          fork_version_id: sourceVersion.id,
        }).items;
        const caps = this.state.capabilities;
        const summaryTurns = mockSummaryTurns(
          this.state, parent, req, caps.models.find((m) => m.id === resolvedModel)!,
          [...attachmentIds, ...inherited.map((m) => m.attachment_id)],
        );
        const summary = summaryTurns ? this.state.settings.branch_summary : null;
        const harness = req.harness_id ?? caps.harness_id;
        const previous = this.state.settings.harness_preferences[harness]?.default;
        const requestId = `req-${generateUuid().slice(0, 8)}`;
        const accepted: CreateChildBranchAccepted = {
          request_id: requestId,
          status: 'preparing',
        };
        if (draft) {
          draft.preparing_request_id = requestId;
          draft.draft_revision += 1;
          draft.updated_at = nowIso();
        }
        this.markTreeUsed(branchId, false, draft?.draft_id ?? null);
        const admittedAt = draft ? directory(this.state).lastActivity! : this.activityTime();
        this.saveState();
        this.saveIdempotency(idempotencyKey, 'children', branchId, fingerprint, accepted);

        const pending: PendingAsyncRequest = {
          treeId: tree.summary.id,
          status: {
            request_id: requestId,
            status: 'preparing',
            stage_message: '正在创建独立会话…',
            compression: summary
              ? { phase: 'batch', completed_batches: 0, total_batches: 1, calls_used: 1, elapsed_ms: 0, progress: 0 }
              : null,
          },
          timer: null,
        };
        this.asyncRequests.set(requestId, pending);

        pending.timer = setTimeout(() => {
          const unlockDraft = () => {
            if (draft && this.state.drafts[draft.draft_id]) {
              this.state.drafts[draft.draft_id].preparing_request_id = null;
              this.state.drafts[draft.draft_id].draft_revision += 1;
              this.state.drafts[draft.draft_id].updated_at = nowIso();
              this.saveState();
            }
          };

          // 模拟摘要失败或准备期间版本过期
          if (summaryTurns && (!summary || req.question.includes('[摘要失败]'))) {
            const code = summary ? 'SUMMARY_FAILED' : 'SUMMARY_NOT_CONFIGURED';
            unlockDraft();
            pending.status = {
              request_id: requestId,
              status: 'failed',
              error: {
                code,
                message: DEFAULT_ERROR_MESSAGES[code],
                retryable: true,
              },
            };
            return;
          }
          if (
            !this.state.branches[branchId] ||
            (req.origin && (parent.active_run_id || tree.summary.revision !== req.revision ||
              sourceVersion.id !== this.buildBranchDetail(branchId).current_tip_version_id)) ||
            this.state.versions[sourceVersion.id]?.status !== 'completed' ||
            !this.isVersionOnCurrentPath(parent, sourceVersion.id)
          ) {
            unlockDraft();
            pending.status = {
              request_id: requestId,
              status: 'failed',
              error: {
                code: 'HISTORICAL_VERSION_READ_ONLY',
                message: '准备期间来源回答已转为历史只读版本，已取消创建。',
                retryable: false,
              },
            };
            return;
          }

          const now = nowIso();
          const newBranchId = generateUuid();
          const newAnchorId = `anc-${generateUuid().slice(0, 8)}`;
          const qMsgId = `m-${generateUuid().slice(0, 8)}`;
          const qVerId = `vq-${generateUuid().slice(0, 8)}`;
          const aVerId = `va-${generateUuid().slice(0, 8)}`;

          const branchTitle = req.title?.trim() || fallbackTitle(sourceQuote ?? req.question);

          const anchorRecord: AnchorRecord = {
            ...(req.anchor.kind === 'answer' ? req.anchor : { ...req.anchor, kind: 'selection' }),
            id: newAnchorId,
            child_branch_id: newBranchId,
            child_branch_title: branchTitle,
            created_at: now,
          };

          const answerVersion: MessageVersionDetail = {
            id: aVerId,
            message_id: qMsgId,
            branch_id: newBranchId,
            role: 'assistant',
            version_index: 1,
            raw_text: '',
            normalized_text: '',
            normalization_version: NORMALIZATION_VERSION,
            model: resolvedModel,
            effort: resolvedEffort,
            search_enabled: searchEnabled,
            status: 'running',
            error: null,
            run_id: null,
            created_at: now,
            anchors: [],
          };

          const newBranch: MockBranchRecord = {
            origin:req.origin,
            summary_turns: summaryTurns,
            harness_id: harness,
            next_model: resolvedModel,
            next_effort: resolvedEffort,
            id: newBranchId,
            tree_id: parent.tree_id,
            parent_branch_id: parent.id,
            source_anchor_id: newAnchorId,
            title: branchTitle,
            depth: parent.depth + 1,
            session_generation: 1,
            created_at: now,
            updated_at: now,
            active_run_id: null,
            last_visible_status: 'running',
            turns: [
              {
                question_message_id: qMsgId,
                question_version_id: qVerId,
                question_text: req.question,
                path_spans: req.path_spans,
                question_created_at: now,
                active_answer_version_id: aVerId,
                answer_version_ids: [aVerId],
              },
            ],
          };

          this.state.anchors[newAnchorId] = anchorRecord;
          this.state.versions[aVerId] = answerVersion;
          this.state.branches[newBranchId] = newBranch;
          const activity = (directory(this.state).activity ??= {});
          if (draft) delete activity[draft.draft_id];
          activity[newBranchId] = admittedAt;
          const pid = tree.summary.project_id;
          if (this.rememberQuestion(
            pid, harness, resolvedModel, resolvedEffort, admittedAt, false,
            sameChoice(previous, this.state.settings.harness_preferences[harness]?.default),
          )) {
            const catalog = directory(this.state);
            this.emitWsEvent({
              type: 'catalog.changed', library_id: catalog.library, catalog_revision: ++catalog.revision,
              project_ids: [pid], tree_ids: [],
            });
          }
          if (attachmentIds.length > 0 || focusIds.length > 0) {
            this.state.question_files_by_qv[qVerId] = {
              attachment_ids: attachmentIds,
              focus_attachment_ids: focusIds,
            };
          }
          if (draft) {
            delete this.state.drafts[draft.draft_id];
          }
          if (!req.title?.trim()) this.simulateTitle(newBranchId, req.question);
          this.state.usage_by_branch[newBranchId] = {
            generation: 1,
            seq: 1,
            remaining_percent: 94,
          };

          tree.branch_ids.push(newBranchId);
          tree.summary.branch_count = tree.branch_ids.length;
          tree.summary.revision += 1;
          tree.summary.updated_at = now;

          const run = this.startRunSimulation({
            branch: newBranch,
            questionMessageId: qMsgId,
            questionVersionId: qVerId,
            questionText: req.question.trim(),
            answerVersion,
            isRegenerate: false,
            previousActiveVersionId: null,
            sourceQuote,
            responseVerbosity: req.response_verbosity ?? null,
          });

          pending.status = {
            request_id: requestId,
            status: 'ready',
            tree_id: tree.summary.id,
            branch_id: newBranchId,
            run_id: run.run_id,
            revision: tree.summary.revision,
          };

          this.emitWsEvent({
            type: 'tree.changed',
            tree_id: tree.summary.id,
            revision: tree.summary.revision,
            reason: 'child_branch_created',
          });
        }, this.prepareDelayMs);

        return accepted;
      },

      savePreference: async (id, req) => {
        const branch = this.visibleBranch(id);
        const owner = branch.harness_id ?? this.state.capabilities.harness_id;
        const harness = req.harness_id ?? owner;
        if (owner !== harness && (branch.parent_branch_id || branch.turns.length))
          failure('HARNESS_MISMATCH');
        if ((branch.preference_revision ?? 1) !== req.preference_revision)
          throw new ApiError(409, {
            code: 'PREFERENCE_CONFLICT',
            message: '请刷新节点',
            retryable: false,
          });
        this.validateModelAndEffort(req.model, req.effort, harness);
        branch.harness_id = harness;
        branch.preference_revision = req.preference_revision + 1;
        branch.next_model = req.model;
        branch.next_effort = req.effort;
        this.saveState();
        return { ...req, harness_id: harness, preference_revision: branch.preference_revision };
      },
      cancelPreparation: async (id) => {
        const pending = this.asyncRequests.get(id);
        if (!pending) throw new Error('未知请求');
        if (pending.status.status === 'preparing') {
          if (pending.timer) clearTimeout(pending.timer);
          for (const draft of Object.values(this.state.drafts)) {
            if (draft.preparing_request_id === id) {
              draft.preparing_request_id = null;
              draft.draft_revision++;
            }
          }
          pending.status = {
            request_id: id,
            status: 'failed',
            error: { code: 'SUMMARY_CANCELLED', message: '已取消压缩', retryable: true },
          };
          this.saveState();
        }
        return structuredClone(pending.status);
      },
      sessionCandidates: async () => this.sessionCandidates(),
      sessionReferences: async (branch) => this.sessionCandidates()
        .filter(b=>this.state.references?.[branch]?.includes(b.address))
        .map(b=>({...b,reference:b.address})),
      revokeReference: async (branch, ref) => {
        if (this.state.references?.[branch]) this.state.references[branch]=this.state.references[branch].filter(x=>x!==ref);
      },
      questionQueue: async (id) => this.followups.snapshot(id),
      queueCommand: async (id, cmd, rev, key) => this.followups.command(id, cmd, rev, key),
      queueReceipt: async (id, op, key) => this.followups.lookup(key, id, op),
      resolveReceipt: async (branchId, operation, key, closeIfMissing) => {
        if (!this.visibleBranch(branchId)) failure('NOT_FOUND');
        const entry = this.idempotencyStore.get(key);
        if (entry) {
          if (entry.operation !== operation || entry.branchId !== branchId) failure('KEY_CONFLICT');
          return entry.response
            ? { status: 'accepted', receipt: structuredClone(entry.response) }
            : { status: 'closed' };
        }
        if (!closeIfMissing) return { status: 'missing' };
        this.idempotencyStore.set(key, { operation, branchId, fingerprint: '', response: null });
        return { status: 'closed' };
      },

      getRequest: async (requestId: string): Promise<AsyncRequestStatus> => {
        const entry = this.asyncRequests.get(requestId);
        if (!entry) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '未找到对应的异步准备请求。',
            retryable: false,
          });
        }
        return structuredClone(entry.status);
      },

      submitQuestion: async (
        branchId: string,
        req: SubmitQuestionRequest,
        idempotencyKey: string,
      ): Promise<SubmitQuestionAccepted> => {
        const normalizedReq = {
          ...req,
          focus_attachment_ids: req.focus_attachment_ids
            ? [...req.focus_attachment_ids].sort()
            : undefined,
        };
        const fingerprint = JSON.stringify({ branchId, req: normalizedReq });
        const cached = this.checkIdempotency<SubmitQuestionAccepted>(idempotencyKey, fingerprint);
        if (cached) return cached;

        const branch = this.visibleBranch(branchId);
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        this.ensureBranchIdle(branch);
        const owner = branch.harness_id === undefined ? this.state.capabilities.harness_id : branch.harness_id;
        if (!owner || (!branch.parent_branch_id && !branch.turns.length && !req.harness_id)) {
          failure('HARNESS_REQUIRED');
        }
        if (req.harness_id && req.harness_id !== owner) failure('HARNESS_MISMATCH');
        if (req.draft_id && this.state.drafts[req.draft_id]?.harness_id) failure('HARNESS_MISMATCH');

        const lastTurn = branch.turns[branch.turns.length - 1];
        const currentTip = lastTurn?.active_answer_version_id ?? null;
        if (
          req.tip_version_id !== currentTip &&
          !(req.tip_version_id && this.isVersionOnCurrentPath(branch, req.tip_version_id))
        ) {
          failure('QUESTION_CONTEXT_CHANGED');
        }

        const { draft, attachmentIds, focusIds } = this.validateAndPrepareDraftSubmission({
          branchId,
          kind: 'question',
          draft_id: req.draft_id,
          draft_revision: req.draft_revision,
          attachment_ids: req.attachment_ids,
          focus_attachment_ids: req.focus_attachment_ids,
        });

        if (req.question.includes('[超限]') || req.question.length > 4000) {
          throw new ApiError(422, {
            code: 'INPUT_TOO_LONG',
            message: '问题内容超出模型上下文上限，请缩短输入后再试。',
            retryable: false,
          });
        }

        if (req.question.includes('[模型不可用]')) {
          throw new ApiError(503, {
            code: 'MODEL_UNAVAILABLE',
            message: '当前连接无法使用所选模型，请检查连接或重新选择。',
            retryable: true,
          });
        }

        const { resolvedModel, resolvedEffort, searchEnabled } = this.validateModelAndEffort(
          req.model,
          req.effort,
          branch.harness_id,
        );

        const now = nowIso();
        const qMsgId = `m-${generateUuid().slice(0, 8)}`;
        const qVerId = `vq-${generateUuid().slice(0, 8)}`;
        const aVerId = `va-${generateUuid().slice(0, 8)}`;

        const answerVersion: MessageVersionDetail = {
          id: aVerId,
          message_id: qMsgId,
          branch_id: branchId,
          role: 'assistant',
          version_index: 1,
          raw_text: '',
          normalized_text: '',
          normalization_version: NORMALIZATION_VERSION,
          model: resolvedModel,
          effort: resolvedEffort,
          search_enabled: searchEnabled,
          status: 'running',
          error: null,
          run_id: null,
          created_at: now,
          anchors: [],
        };

        if (req.references?.length) {
          const selected = new Set(req.references);
          const sessions = this.sessionCandidates()
            .filter((row) => selected.has(row.address))
            .map(sessionLabel);
          (this.state.sharedSessions ??= {})[qVerId] = sessions;
          const held = (this.state.references ??= {});
          held[branchId] = [...new Set([...(held[branchId] ?? []), ...req.references])];
        }
        this.state.versions[aVerId] = answerVersion;
        if (attachmentIds.length > 0 || focusIds.length > 0) {
          this.state.question_files_by_qv[qVerId] = {
            attachment_ids: attachmentIds,
            focus_attachment_ids: focusIds,
          };
        }
        if (draft) {
          delete this.state.drafts[draft.draft_id];
        }
        let renamed = false;
        const firstRoot = !branch.turns.length && !branch.parent_branch_id;
        const choiceChanged = this.rememberQuestion(
          this.state.trees[branch.tree_id].summary.project_id, owner, resolvedModel, resolvedEffort,
          (directory(this.state).lastActivity ?? 0) + 1, firstRoot,
        );
        if (firstRoot) {
          if (['新建对话', '新建会话'].includes(branch.title)) {
            const tree = this.state.trees[branch.tree_id].summary;
            const title = fallbackTitle(req.question);
            if (title && title !== branch.title) {
              tree.title = branch.title = title;
              tree.updated_at = branch.updated_at = now;
              tree.revision++;
              renamed = true;
            }
            this.simulateTitle(branch.id, req.question);
          }
        }
        branch.turns.push({
          question_message_id: qMsgId,
          question_version_id: qVerId,
          question_text: req.question,
          path_spans: req.path_spans,
          question_created_at: now,
          active_answer_version_id: aVerId,
          answer_version_ids: [aVerId],
        });
        this.markTreeUsed(branch.id, choiceChanged || renamed || (firstRoot && this.state.trees[branch.tree_id].summary.project_id === CHATS));

        const run = this.startRunSimulation({
          branch,
          questionMessageId: qMsgId,
          questionVersionId: qVerId,
          questionText: req.question.trim(),
          answerVersion,
          isRegenerate: false,
          previousActiveVersionId: null,
          responseVerbosity: req.response_verbosity ?? null,
        });

        const accepted: SubmitQuestionAccepted = {
          run_id: run.run_id,
          branch_id: branchId,
          question_message_id: qMsgId,
          question_version_id: qVerId,
          answer_version_id: aVerId,
        };
        this.saveIdempotency(idempotencyKey, 'questions', branchId, fingerprint, accepted);
        if (this.dropResponseAfterSubmitOnce) {
          this.dropResponseAfterSubmitOnce = false;
          throw new ApiError(0, {
            code: 'NETWORK_ERROR',
            message: '网络响应丢失，请重试（不会重复发送同一条问题）。',
            retryable: true,
          });
        }
        return accepted;
      },

      regenerateMessage: async (
        messageId: string,
        req: RegenerateMessageRequest,
        idempotencyKey: string,
      ): Promise<RegenerateAccepted> => {
        const fingerprint = JSON.stringify({ messageId, req });
        const cached = this.checkIdempotency<RegenerateAccepted>(idempotencyKey, fingerprint);
        if (cached) return cached;

        const targetBranch = Object.values(this.state.branches).find((b) =>
          b.turns.some((t) => t.question_message_id === messageId),
        );
        if (!targetBranch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标问题不存在。',
            retryable: false,
          });
        }
        this.ensureBranchIdle(targetBranch);

        const turnIdx = targetBranch.turns.findIndex((t) => t.question_message_id === messageId);
        const turn = targetBranch.turns[turnIdx];
        if (turn.active_answer_version_id !== req.answer_version_id) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '历史只读版本不支持重新生成。',
            retryable: false,
          });
        }

        const regenCheck = this.evaluateCanRegenerate(targetBranch, turnIdx);
        if (!regenCheck.can) {
          throw new ApiError(409, {
            code: 'HAS_DESCENDANT_ANCHOR',
            message: regenCheck.reason ?? '该轮或后续问答已有子分支，请继续提问',
            retryable: false,
          });
        }

        const { resolvedModel, resolvedEffort, searchEnabled } = this.validateModelAndEffort(
          req.model ?? targetBranch.next_model ?? this.state.capabilities.default_model,
          req.model ? req.effort ?? null : targetBranch.next_effort ?? null,
          targetBranch.harness_id,
        );

        const now = nowIso();
        const aVerId = `va-${generateUuid().slice(0, 8)}`;
        const answerVersion: MessageVersionDetail = {
          id: aVerId,
          message_id: messageId,
          branch_id: targetBranch.id,
          role: 'assistant',
          version_index: turn.answer_version_ids.length + 1,
          raw_text: '',
          normalized_text: '',
          normalization_version: NORMALIZATION_VERSION,
          model: resolvedModel,
          effort: resolvedEffort,
          search_enabled: searchEnabled,
          status: 'running',
          error: null,
          run_id: null,
          created_at: now,
          anchors: [],
        };

        const prevActiveId = turn.active_answer_version_id;
        this.state.versions[aVerId] = answerVersion;
        turn.answer_version_ids.push(aVerId);

        this.markTreeUsed(targetBranch.id);
        const run = this.startRunSimulation({
          branch: targetBranch,
          questionMessageId: messageId,
          questionVersionId: turn.question_version_id,
          questionText: turn.question_text,
          answerVersion,
          isRegenerate: true,
          previousActiveVersionId: prevActiveId,
          responseVerbosity: req.response_verbosity ?? null,
        });

        const accepted: RegenerateAccepted = {
          run_id: run.run_id,
          branch_id: targetBranch.id,
          answer_version_id: aVerId,
        };
        this.saveIdempotency(idempotencyKey, 'regenerate', targetBranch.id, fingerprint, accepted);
        return accepted;
      },

      retryRun: async (runId, idempotencyKey, _developmentId, edit) => {
        const fingerprint = JSON.stringify({ runId, edit });
        const cached = this.checkIdempotency<RetryRunAccepted>(idempotencyKey, fingerprint);
        if (cached) return cached;

        const oldRun = this.state.runs[runId];
        if (!oldRun) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标执行任务不存在。',
            retryable: false,
          });
        }
        const branch = this.state.branches[oldRun.branch_id];
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        this.ensureBranchIdle(branch);

        const turn = branch.turns.at(-1);
        if (
          !turn ||
          turn.question_message_id !== oldRun.message_id ||
          turn.active_answer_version_id !== oldRun.answer_version_id ||
          !['failed', 'cancelled', 'interrupted'].includes(oldRun.visible_status)
        ) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '仅可重试当前分支最近一次失败、取消或中断的回答。',
            retryable: false,
          });
        }

        const { resolvedModel, resolvedEffort, searchEnabled } = this.validateModelAndEffort(
          oldRun.model ?? this.state.capabilities.default_model,
          oldRun.effort ?? null,
          branch.harness_id,
        );

        if (edit) this.reviseQuestion(turn, edit);
        // 与服务端一致，同一问题追加一次尝试，保留旧版本的残文与状态。
        const previous = this.state.versions[oldRun.answer_version_id];
        const version: MessageVersionDetail = {
          ...previous,
          id: `va-${generateUuid().slice(0, 8)}`,
          version_index: turn.answer_version_ids.length + 1,
          raw_text: '',
          normalized_text: '',
          status: 'running',
          error: null,
          model: resolvedModel,
          effort: resolvedEffort,
          search_enabled: previous.search_enabled && searchEnabled,
          run_id: null,
          created_at: nowIso(),
          anchors: [],
        };
        this.state.versions[version.id] = version;
        turn.answer_version_ids.push(version.id);
        turn.active_answer_version_id = version.id;

        // 去掉失败触发关键字以便重试时正常完成
        const cleanQuestion =
          turn.question_text.replace(/\[(?:失败|断网|断连|权限)\]/g, '').trim() ||
          turn.question_text;

        this.markTreeUsed(branch.id);
        const newRun = this.startRunSimulation({
          branch,
          questionMessageId: turn.question_message_id,
          questionVersionId: turn.question_version_id,
          questionText: cleanQuestion,
          answerVersion: version,
          isRegenerate: false,
          previousActiveVersionId: null,
          responseVerbosity: this.runVerbosityById[runId] ?? null,
        });

        const accepted: RetryRunAccepted = {
          run_id: newRun.run_id,
          branch_id: branch.id,
          answer_version_id: version.id,
        };
        this.saveIdempotency(idempotencyKey, 'retry', branch.id, fingerprint, accepted);
        return accepted;
      },

      cancelRun: async (runId: string, req: CancelRunRequest): Promise<RunSnapshot> => {
        const run = this.state.runs[runId];
        if (!run) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '任务不存在。', retryable: false });
        }
        const branch = this.state.branches[run.branch_id];
        const version = this.state.versions[run.answer_version_id];
        const sim = this.simulations.get(runId);

        // 严格实现 PRD §5.4 取消与完成竞争规则：
        // 若后端已完成但用户点击取消时界面尚未显示完成（displayed_seq < run.seq），
        // 保持执行终态记录，但持久化 visible_status = 'cancelled' 并禁止锚点创建！
        if (run.status === 'completed') {
          if (req.displayed_seq < run.seq) {
            run.visible_status = 'cancelled';
            if (version) {
              version.status = 'cancelled';
            }
            if (branch) {
              branch.last_visible_status = 'cancelled';
            }
            this.saveState();
          }
          return structuredClone(run);
        }

        if (run.status === 'cancelled' || run.status === 'failed' || run.status === 'interrupted') {
          return structuredClone(run);
        }

        if (sim && branch && version) {
          sim.cancelRequested = true;
          this.finishRunAsCancelled(sim, run, branch, version);
        } else {
          run.status = 'cancelled';
          run.visible_status = 'cancelled';
          run.tool_activity = null;
          run.pending_approval = null;
          if (version) version.status = 'cancelled';
          if (branch) {
            branch.active_run_id = null;
            branch.last_visible_status = 'cancelled';
          }
          this.saveState();
        }
        return structuredClone(run);
      },

      getRun: async (runId: string): Promise<RunSnapshot> => {
        const run = this.state.runs[runId];
        if (!run) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '任务不存在。', retryable: false });
        }
        return structuredClone(run);
      },

      replyApproval: async (
        approvalId: string,
        req: ApprovalReplyRequest,
      ): Promise<ApprovalReplyResponse> => {
        const run = Object.values(this.state.runs).find(
          (r) => r.pending_approval?.approval_id === approvalId,
        );
        if (!run || !run.pending_approval) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '审批请求不存在或已失效。',
            retryable: false,
          });
        }

        const allow = run.pending_approval.persistent ? 'allow_always' : 'allow_once';
        if (req.decision !== 'deny' && req.decision !== allow)
          throw new ApiError(403, { code: 'PERMISSION_DENIED', message: '授权范围不匹配', retryable: false });
        if (Date.now() > new Date(run.pending_approval.expires_at).getTime()) {
          throw new ApiError(403, {
            code: 'PERMISSION_DENIED',
            message: '该审批请求已过期，已自动拒绝。',
            retryable: false,
          });
        }

        const sim = this.simulations.get(run.run_id);
        const branch = this.state.branches[run.branch_id];
        const version = this.state.versions[run.answer_version_id];
        run.pending_approval = null;

        if (sim) {
          if (sim.approvalTimer) {
            clearTimeout(sim.approvalTimer);
            sim.approvalTimer = null;
          }
          sim.pausedForApproval = false;

          if (req.decision !== 'deny') {
            const scheduleNext = () => {
              sim.timer = setTimeout(() => {
                this.advanceSimulation(sim, false, scheduleNext);
              }, this.chunkIntervalMs);
            };
            scheduleNext();
          } else if (branch && version) {
            this.finishRunAsFailed(sim, run, branch, version, {
              code: 'PERMISSION_DENIED',
              message: '您已拒绝本次工具调用授权，本轮已停止。',
              retryable: true,
            });
          }
        }

        this.saveState();
        return {
          approval_id: approvalId,
          decision: req.decision,
          resolved_at: nowIso(),
        };
      },

      getAccountCapabilities: async (firstUse) => this.accountModels().getAccountCapabilities(firstUse),
      queryModels: async (id, query) => this.accountModels().queryModels(id, query),
      getPersonalSettings: async () => structuredClone(this.state.settings),
      patchPersonalSettings: async (patch, revision) => {
        const account = mockAccount([], this.state.settings);
        if (patch.composer_choice) {
          const { project_id, harness_id, model, effort } = patch.composer_choice;
          const project = directory(this.state).projects.find((p) => p.id === project_id);
          const choice = model ? { model, effort } : null;
          const result = await account.patchPersonalSettings(project?.development ? {} : patch, revision);
          if (project) {
            const by_harness = { ...project.question_choices?.by_harness };
            if (choice) by_harness[harness_id] = choice;
            project.question_choices = { last_harness_id: harness_id, by_harness };
          }
          this.saveState();
          return result;
        }
        const result = await account.patchPersonalSettings(patch, revision);
        this.saveState();
        return result;
      },

      getQuota: async (harnessId, model) => {
        const { capabilities, quota } = this.state;
        const selected = capabilities.models.find((m) => m.id === model && m.available);
        if (harnessId !== capabilities.harness_id || !selected) throw new Error('MODEL_UNAVAILABLE');
        const pool = selected.pool_id ?? (harnessId === 'codex' ? quota.pool_id : null);
        return mockQuota(this.state, pool ?? '');
      },
      getBranchUsage: async (branchId: string): Promise<UsageSnapshot> => {
        return buildUsageSnapshot(this.state, branchId);
      },

      listBackups: async (): Promise<BackupRecord[]> => {
        return this.state.backups
          .map((b) => structuredClone(b.record))
          .sort((a, b) => b.created_at.localeCompare(a.created_at));
      },

      createBackup: async (): Promise<BackupRecord> => {
        if (this.sweepCatalog().ops.some((o) => o.kind !== 'archive_project'))
          failure('PENDING_DELETIONS');
        const { backups: _existing, ...snapshot } = this.state;
        const clonedSnapshot = structuredClone(snapshot);
        if (clonedSnapshot.catalog) clonedSnapshot.catalog.ops = [];
        // 未完成上传不复制，快照内占位恢复为失败
        for (const draft of Object.values(clonedSnapshot.drafts)) {
          for (const up of draft.uploads) {
            if (up.state === 'reserved' || up.state === 'uploading') {
              up.state = 'failed';
              up.error = {
                code: 'UPLOAD_INTERRUPTED',
                message: '备份时上传尚未完成，请重新选择或移除。',
                retryable: false,
              };
            }
          }
        }
        const counts = countBackupAttachments(clonedSnapshot);
        const blobBytes = Object.values(clonedSnapshot.blobs).reduce(
          (sum, b) => sum + (b.availability === 'available' ? b.size_bytes : 0),
          0,
        );
        const serializedSize = new Blob([JSON.stringify(clonedSnapshot)]).size + blobBytes;
        const record: BackupRecord = {
          id: `backup-${generateUuid().slice(0, 8)}`,
          created_at: nowIso(),
          schema_version: '0014',
          compatible: true,
          tree_count: Object.keys(clonedSnapshot.trees).length,
          branch_count: Object.keys(clonedSnapshot.branches).length,
          size_bytes: serializedSize,
          format: 'bundle_v2',
          attachment_count: counts.attachment_count,
          missing_count: counts.missing_count,
          note: `完整备份（${Object.keys(clonedSnapshot.trees).length} 个对话 / ${counts.attachment_count} 份附件）`,
        };
        this.state.backups.unshift({ record, snapshot: clonedSnapshot });
        this.saveState();
        return structuredClone(record);
      },

      restoreBackup: async (
        backupId: string,
        req: RestoreBackupRequest,
      ): Promise<RestoreBackupResponse> => {
        if (!req.confirm) {
          throw new ApiError(403, {
            code: 'PERMISSION_DENIED',
            message: '恢复备份必须经过用户显式确认。',
            retryable: false,
          });
        }
        if (this.sweepCatalog().ops.some((o) => o.kind !== 'archive_project'))
          failure('PENDING_DELETIONS');
        const found = this.state.backups.find((b) => b.record.id === backupId);
        if (!found) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标备份记录不存在。',
            retryable: false,
          });
        }
        this.clearAllTimers();
        const existingBackups = this.state.backups;
        const restoredSnapshot = structuredClone(found.snapshot);
        this.state = {
          ...restoredSnapshot,
          backups: existingBackups,
        };
        directory(this.state).library = generateUuid();
        this.syncIndex.clear();
        seedRecentOrder(this.state);
        results.clear();
        this.saveState();
        const counts = countBackupAttachments(restoredSnapshot);
        return {
          restored_backup_id: backupId,
          restored_at: nowIso(),
          tree_count: Object.keys(this.state.trees).length,
          attachment_count: counts.attachment_count,
          missing_count: counts.missing_count,
        };
      },

      listChildDrafts: async (treeId: string) => {
        getTree(this.state, treeId);
        return Object.values(this.state.drafts)
          .filter(
            (d) =>
              visibleChild(d) && this.state.branches[d.branch_id]?.tree_id === treeId,
          )
          .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
          .map(({ draft_id, branch_id, draft_revision, updated_at }) => ({
            draft_id,
            branch_id,
            draft_revision,
            updated_at,
          }));
      },

      listBranchDrafts: async (branchId: string): Promise<DraftRecord[]> => {
        this.visibleBranch(branchId);
        const list = Object.values(this.state.drafts)
          .filter((d) => d.branch_id === branchId)
          .map((d) => structuredClone(reconcileDraftState(this.state, d)))
          .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
        this.saveState();
        return list;
      },

      createBranchDraft: async (
        branchId: string,
        req: CreateDraftRequest,
      ): Promise<DraftRecord> => {
        const branch = this.visibleBranch(branchId);
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标分支不存在。',
            retryable: false,
          });
        }
        if (req.kind === 'child') this.validateChildAnchor(branch, req.anchor);
        const existing = findDraftByScope(this.state, branchId, req.kind, req.anchor);
        if (existing) {
          reconcileDraftState(this.state, existing);
          this.saveState();
          return structuredClone(existing);
        }

        const now = nowIso();
        const draft: DraftRecord = {
          draft_id: generateUuid(),
          branch_id: branchId,
          kind: req.kind,
          anchor: req.kind === 'child' && req.anchor
            ? req.anchor.kind === 'answer' ? { ...req.anchor } : { ...req.anchor, kind: 'selection' }
            : null,
          question: '',
          title: '',
          model: null,
          effort: null,
          focus_attachment_ids: [],
          uploads: [],
          draft_revision: 1,
          updated_at: now,
          preparing_request_id: null,
          is_stale: false,
        };
        this.state.drafts[draft.draft_id] = draft;
        this.saveState();
        return structuredClone(draft);
      },

      getDraft: async (draftId: string): Promise<DraftRecord> => {
        const draft = this.state.drafts[draftId];
        if (draft) this.visibleBranch(draft.branch_id);
        if (!draft) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标草稿不存在。',
            retryable: false,
          });
        }
        reconcileDraftState(this.state, draft);
        this.saveState();
        return structuredClone(draft);
      },

      patchDraft: async (
        draftId: string,
        req: PatchDraftRequest,
        draftRevision: number,
      ): Promise<DraftRecord> => {
        const draft = this.state.drafts[draftId];
        if (draft) this.visibleBranch(draft.branch_id);
        if (!draft) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标草稿不存在。',
            retryable: false,
          });
        }
        reconcileDraftState(this.state, draft);
        if (draft.is_stale) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '草稿引用的回答已经不是最新版本，只能查看或丢弃。',
            retryable: false,
          });
        }
        if (draft.preparing_request_id) {
          throw new ApiError(409, {
            code: 'DRAFT_LOCKED',
            message: '当前草稿正在准备提交中，无法编辑。',
            retryable: false,
          });
        }
        if (draft.draft_revision !== draftRevision) {
          throw new ApiError(409, {
            code: 'DRAFT_CONFLICT',
            message: '草稿版本已更新，请重新同步。',
            retryable: true,
          });
        }

        const wasVisible = visibleChild(draft);
        let edited = !!req.question?.trim() && req.question !== draft.question;
        if (req.focus_attachment_ids !== undefined) {
          const uniqueFocus = Array.from(new Set(req.focus_attachment_ids));
          const inherited = computeAuthorizedMaterials(this.state, draft.branch_id, {
            draft_id: draft.draft_id,
          });
          const allowed = new Set<string>(
            inherited.items
              .filter((i) => i.availability === 'available')
              .map((i) => i.attachment_id),
          );
          for (const up of draft.uploads) {
            if (
              up.state === 'ready' &&
              up.attachment &&
              up.attachment.availability === 'available'
            ) {
              allowed.add(up.attachment.attachment_id);
            }
          }
          for (const fid of uniqueFocus) {
            if (!allowed.has(fid)) {
              const rawDto = buildAttachmentDto(this.state, fid);
              if (rawDto && rawDto.availability === 'missing') {
                throw new ApiError(410, {
                  code: 'ATTACHMENT_MISSING',
                  message: '文件已丢失，无法引用。',
                  retryable: false,
                });
              }
              throw new ApiError(422, {
                code: 'INVALID_ATTACHMENT_INPUT',
                message: '部分附件无法引用。',
                retryable: false,
              });
            }
          }
          edited ||=
            uniqueFocus.length !== draft.focus_attachment_ids.length ||
            uniqueFocus.some((id) => !draft.focus_attachment_ids.includes(id));
          draft.focus_attachment_ids = uniqueFocus;
        }

        if (req.question !== undefined) draft.question = req.question;
        if (req.question !== undefined || req.path_spans !== undefined)
          draft.path_spans = req.path_spans?.map(s => ({...s}));
        if (req.title !== undefined) draft.title = draft.kind === 'child' ? req.title : '';
        if (req.harness_id !== undefined) draft.harness_id = req.harness_id;
        if (req.model !== undefined) draft.model = req.model;
        if (req.effort !== undefined) draft.effort = req.effort;

        if (edited) this.markDraftUsed(draft);
        else if (wasVisible && !visibleChild(draft)) this.notifyDraftRemoval(draft);
        draft.draft_revision += 1;
        draft.updated_at = nowIso();
        this.saveState();
        return structuredClone(draft);
      },

      deleteDraft: async (draftId: string, draftRevision: number): Promise<void> => {
        const draft = this.state.drafts[draftId];
        if (draft) this.visibleBranch(draft.branch_id);
        if (!draft) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标草稿不存在。',
            retryable: false,
          });
        }
        if (draft.preparing_request_id) {
          throw new ApiError(409, {
            code: 'DRAFT_LOCKED',
            message: '当前草稿正在准备提交中，无法取消删除。',
            retryable: false,
          });
        }
        if (draft.draft_revision !== draftRevision) {
          throw new ApiError(409, {
            code: 'DRAFT_CONFLICT',
            message: '草稿版本已更新，请重新同步后再取消。',
            retryable: true,
          });
        }
        delete this.state.drafts[draftId];
        if (visibleChild(draft)) this.notifyDraftRemoval(draft);
        cleanupOrphanAttachmentsAndBlobs(this.state);
        this.saveState();
      },

      reserveDraftUpload: async (
        draftId: string,
        uploadId: string,
        req: ReserveUploadRequest,
      ): Promise<UploadMutationResult> => {
        const filesCap = this.state.capabilities.files;
        if (!filesCap || !filesCap.enabled) {
          throw new ApiError(415, {
            code: 'UNSUPPORTED_FILE_TYPE',
            message: '当前环境未启用文件处理能力。',
            retryable: false,
          });
        }
        const draft = this.state.drafts[draftId];
        if (draft) this.visibleBranch(draft.branch_id);
        if (!draft) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标草稿不存在。',
            retryable: false,
          });
        }
        reconcileDraftState(this.state, draft);
        if (draft.is_stale) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '草稿来源已失效，无法上传附件。',
            retryable: false,
          });
        }
        if (draft.preparing_request_id) {
          throw new ApiError(409, {
            code: 'DRAFT_LOCKED',
            message: '草稿准备提交中，已冻结上传。',
            retryable: false,
          });
        }

        // 同 upload_id 幂等检查
        const existing = draft.uploads.find((u) => u.upload_id === uploadId);
        if (existing) {
          if (existing.name === req.name && existing.size_bytes === req.size_bytes) {
            return {
              upload: structuredClone(existing),
              draftRevision: draft.draft_revision,
            };
          }
          throw new ApiError(409, {
            code: 'KEY_CONFLICT',
            message: '上传 ID 冲突且参数不同。',
            retryable: false,
          });
        }

        const cleanName = req.name.trim();
        const hasCtrl = Array.from(cleanName).some((ch) => ch.charCodeAt(0) < 32);
        if (!cleanName || /[\\/]/.test(cleanName) || hasCtrl) {
          throw new ApiError(422, {
            code: 'INVALID_FILE',
            message: '文件名不合法，不能包含路径分隔符或控制字符。',
            retryable: false,
          });
        }
        if (req.size_bytes <= 0) {
          throw new ApiError(422, {
            code: 'EMPTY_FILE',
            message: '不支持上传 0 字节空文件。',
            retryable: false,
          });
        }
        const maxBytes = filesCap.max_file_bytes ?? DEFAULT_MAX_FILE_BYTES;
        if (req.size_bytes > maxBytes) {
          throw new ApiError(413, {
            code: 'FILE_TOO_LARGE',
            message: `单个文件不能超过 ${Math.round(maxBytes / (1024 * 1024))} MB。`,
            retryable: false,
          });
        }
        const ext = normalizeMockExtension(cleanName);
        if (!ext || !filesCap.extensions.includes(ext)) {
          throw new ApiError(415, {
            code: 'UNSUPPORTED_FILE_TYPE',
            message: `当前不支持上传 .${ext || '未知'} 格式文件。`,
            retryable: false,
          });
        }

        const maxFiles = filesCap.max_new_files ?? DEFAULT_MAX_NEW_FILES;
        const activeSlots = draft.uploads.filter(
          (u) => u.state === 'reserved' || u.state === 'uploading' || u.state === 'ready',
        ).length;
        if (activeSlots >= maxFiles) {
          throw new ApiError(422, {
            code: 'TOO_MANY_FILES',
            message: `单轮最多新增 ${maxFiles} 份资料。`,
            retryable: false,
          });
        }

        const upload: UploadRecord = {
          upload_id: uploadId,
          name: cleanName,
          size_bytes: req.size_bytes,
          state: 'reserved',
          attachment: null,
          error: null,
        };
        draft.uploads.push(upload);
        this.markDraftUsed(draft);
        draft.draft_revision += 1;
        draft.updated_at = nowIso();
        this.saveState();
        return {
          upload: structuredClone(upload),
          draftRevision: draft.draft_revision,
        };
      },

      uploadDraftContent: async (
        draftId: string,
        uploadId: string,
        file: Blob,
        options: UploadContentOptions = {},
      ): Promise<UploadMutationResult> => {
        const draft = this.state.drafts[draftId];
        if (draft) this.visibleBranch(draft.branch_id);
        if (!draft) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标草稿不存在。',
            retryable: false,
          });
        }
        const upload = draft.uploads.find((u) => u.upload_id === uploadId);
        if (!upload) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标上传占位不存在。',
            retryable: false,
          });
        }
        if (upload.state !== 'reserved') {
          throw new ApiError(409, {
            code: 'UPLOAD_CONFLICT',
            message: '该上传占位已非待传输状态。',
            retryable: false,
          });
        }

        upload.state = 'uploading';
        const total = file.size || upload.size_bytes;

        const waitStep = (ms: number) =>
          new Promise<void>((resolve, reject) => {
            if (options.signal?.aborted) {
              reject(
                new ApiError(0, {
                  code: 'UPLOAD_INTERRUPTED',
                  message: '上传已取消',
                  retryable: false,
                }),
              );
              return;
            }
            const timer = setTimeout(() => {
              options.signal?.removeEventListener('abort', onAbort);
              resolve();
            }, ms);
            const onAbort = () => {
              clearTimeout(timer);
              reject(
                new ApiError(0, {
                  code: 'UPLOAD_INTERRUPTED',
                  message: '上传已取消',
                  retryable: false,
                }),
              );
            };
            options.signal?.addEventListener('abort', onAbort, { once: true });
          });

        try {
          for (const ratio of [0.35, 0.72, 1]) {
            await waitStep(this.uploadStepDelayMs);
            options.onProgress?.(Math.round(total * ratio), total);
          }
        } catch (err) {
          // 取消时若占位还在且未 ready，标为 failed(UPLOAD_INTERRUPTED)，由调用方 DELETE 清理
          if (draft.uploads.includes(upload) && upload.state === 'uploading') {
            upload.state = 'failed';
            upload.error = {
              code: 'UPLOAD_INTERRUPTED',
              message: '上传已取消',
              retryable: false,
            };
            draft.draft_revision += 1;
            this.saveState();
          }
          throw err;
        }

        // 并发取消先完成时，迟到写入绝不复活已删占位
        if (
          !this.state.drafts[draftId] ||
          !draft.uploads.includes(upload) ||
          upload.state !== 'uploading'
        ) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '该上传占位已被取消移除。',
            retryable: false,
          });
        }

        if (file.size !== upload.size_bytes) {
          upload.state = 'failed';
          upload.error = {
            code: 'SIZE_MISMATCH',
            message: '实际上传字节数与预留声明不符。',
            retryable: false,
          };
          draft.draft_revision += 1;
          this.saveState();
          throw new ApiError(422, upload.error);
        }

        const forcedFail =
          this.nextUploadFailCode ??
          (upload.name.includes('[损坏]')
            ? 'INVALID_FILE'
            : upload.name.includes('[加密]')
              ? 'ENCRYPTED_FILE'
              : upload.name.includes('[失败]')
                ? 'STORAGE_FULL'
                : null);
        if (this.nextUploadFailCode) {
          this.nextUploadFailCode = null;
        }
        if (forcedFail) {
          const statusMap: Partial<Record<ApiErrorCode, number>> = {
            STORAGE_FULL: 507,
            INVALID_FILE: 422,
            ENCRYPTED_FILE: 422,
            FILE_TOO_LARGE: 413,
            UNSUPPORTED_FILE_TYPE: 415,
          };
          const errPayload = {
            code: forcedFail,
            message:
              forcedFail === 'ENCRYPTED_FILE'
                ? '文件已加密或受密码保护，无法读取。'
                : forcedFail === 'INVALID_FILE'
                  ? '文件头或内容损坏，校验未通过。'
                  : '上传保存失败，可点击重试或移除。',
            retryable: forcedFail === 'STORAGE_FULL',
          };
          upload.state = 'failed';
          upload.error = errPayload;
          draft.draft_revision += 1;
          draft.updated_at = nowIso();
          this.saveState();
          throw new ApiError(statusMap[forcedFail] ?? 422, errPayload);
        }

        const ext = normalizeMockExtension(upload.name);
        const { media_type, preview_kind } = resolveMediaAndPreview(ext);
        const blobId = `blob-${generateUuid()}`;
        const attachmentId = generateUuid();

        // 仅对小于 2 MiB 的真实文本/小图片读入内容，避免大模拟 File（如 100 MiB）占用内存
        let textContent: string | undefined;
        let base64Content: string | undefined;
        if (file.size <= 2 * 1024 * 1024 && typeof file.arrayBuffer === 'function') {
          try {
            if (preview_kind === 'text') {
              textContent = await file.text();
            } else if (preview_kind === 'image' || preview_kind === 'pdf') {
              const buf = await file.arrayBuffer();
              const bytes = new Uint8Array(buf);
              let binary = '';
              for (let i = 0; i < bytes.length; i += 1) {
                binary += String.fromCharCode(bytes[i]);
              }
              if (typeof btoa === 'function') {
                base64Content = btoa(binary);
              }
            }
          } catch {
            // 测试中模拟的大对象或无实际字节的 File 保持空正文即可
          }
        } else if (preview_kind === 'text') {
          textContent = `[模拟大文本文件 ${upload.name}，大小 ${upload.size_bytes} 字节]`;
        }

        this.state.blobs[blobId] = {
          id: blobId,
          size_bytes: upload.size_bytes,
          media_type,
          availability: 'available',
          text_content: textContent,
          base64_content: base64Content,
        };
        this.state.attachments[attachmentId] = {
          attachment_id: attachmentId,
          blob_id: blobId,
          name: upload.name,
          extension: ext,
          media_type,
          size_bytes: upload.size_bytes,
          preview_kind,
          created_at: nowIso(),
        };

        const dto = buildAttachmentDto(this.state, attachmentId)!;
        upload.state = 'ready';
        upload.attachment = dto;
        upload.error = null;
        draft.draft_revision += 1;
        draft.updated_at = nowIso();
        this.saveState();

        if (this.dropResponseAfterUploadOnce) {
          this.dropResponseAfterUploadOnce = false;
          throw new ApiError(0, {
            code: 'NETWORK_ERROR',
            message: '上传响应丢失，正在核对草稿状态。',
            retryable: true,
          });
        }

        return {
          upload: structuredClone(upload),
          draftRevision: draft.draft_revision,
        };
      },

      deleteDraftUpload: async (draftId: string, uploadId: string): Promise<UploadDeleteResult> => {
        const draft = this.state.drafts[draftId];
        if (draft) this.visibleBranch(draft.branch_id);
        if (!draft) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标草稿不存在。',
            retryable: false,
          });
        }
        if (draft.preparing_request_id) {
          throw new ApiError(409, {
            code: 'DRAFT_LOCKED',
            message: '草稿准备提交中，无法移除附件。',
            retryable: false,
          });
        }
        const idx = draft.uploads.findIndex((u) => u.upload_id === uploadId);
        if (idx >= 0) {
          const [removed] = draft.uploads.splice(idx, 1);
          if (removed.attachment) {
            draft.focus_attachment_ids = draft.focus_attachment_ids.filter(
              (id) => id !== removed.attachment?.attachment_id,
            );
          }
          this.markDraftUsed(draft);
          draft.draft_revision += 1;
          draft.updated_at = nowIso();
          cleanupOrphanAttachmentsAndBlobs(this.state);
          this.saveState();
        }
        return { draftRevision: draft.draft_revision };
      },

      getBranchAttachments: async (
        branchId: string,
        query?: AttachmentContextQuery,
      ): Promise<BranchAttachmentsResponse> => {
        return computeAuthorizedMaterials(this.state, branchId, query);
      },

      getAttachmentContent: async (
        branchId: string,
        attachmentId: string,
        query?: AttachmentContextQuery,
        signal?: AbortSignal,
        download = false,
      ): Promise<AttachmentContentResult> => {
        if (signal?.aborted) {
          throw new ApiError(0, {
            code: 'NETWORK_ERROR',
            message: '预览请求已取消',
            retryable: false,
          });
        }
        const authList = computeAuthorizedMaterials(this.state, branchId, query);
        const pending =
          query && 'queue_item_id' in query
            ? (this.state.queues?.[branchId]?.items.find(
                (item) => item.item_id === query.queue_item_id,
              )?.question_files.attachments ?? [])
            : authList.items;
        const allowedIds = new Set<string>(pending.map((i) => i.attachment_id));

        // 仅 draft_id 模式额外允许该草稿自身的 ready 原件
        if (query && 'draft_id' in query && query.draft_id) {
          const draft = this.state.drafts[query.draft_id];
          if (draft && draft.branch_id === branchId) {
            for (const up of draft.uploads) {
              if (up.state === 'ready' && up.attachment) {
                allowedIds.add(up.attachment.attachment_id);
              }
            }
          }
        }

        if (!allowedIds.has(attachmentId)) {
          throw new ApiError(403, {
            code: 'PERMISSION_DENIED',
            message: '当前对话或版本无权访问这个附件。',
            retryable: false,
          });
        }

        const att = this.state.attachments[attachmentId];
        const blobRec = att ? this.state.blobs[att.blob_id] : null;
        if (!att || !blobRec || blobRec.availability === 'missing') {
          throw new ApiError(410, {
            code: 'ATTACHMENT_MISSING',
            message: '这个附件的文件已丢失，无法打开预览。',
            retryable: false,
          });
        }

        if (download && authList.items.some((i) => i.attachment_id === attachmentId && i.origin === 'generated')) {
          const data = blobRec.base64_content
            ? Uint8Array.from(atob(blobRec.base64_content), (c) => c.charCodeAt(0))
            : blobRec.text_content ?? '';
          return { blob: new Blob([data]), contentType: 'application/octet-stream' };
        }
        if (att.preview_kind === 'none') {
          throw new ApiError(415, {
            code: 'PREVIEW_UNAVAILABLE',
            message: '当前格式不支持站内直接预览，可点击「引用文件」让 AI 帮你读。',
            retryable: false,
          });
        }

        if (att.preview_kind === 'text') {
          const text = blobRec.text_content ?? `[${att.name}]`;
          return {
            blob: new Blob([text], { type: 'text/plain;charset=utf-8' }),
            contentType: 'text/plain',
          };
        }

        if (blobRec.base64_content && typeof atob === 'function') {
          const binary = atob(blobRec.base64_content);
          const bytes = new Uint8Array(binary.length);
          for (let i = 0; i < binary.length; i += 1) {
            bytes[i] = binary.charCodeAt(i);
          }
          return {
            blob: new Blob([bytes], { type: att.media_type }),
            contentType: att.media_type,
          };
        }

        // 兜底合成安全可读样例字节
        if (att.preview_kind === 'pdf') {
          const minimalPdf = '%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF';
          return {
            blob: new Blob([minimalPdf], { type: 'application/pdf' }),
            contentType: 'application/pdf',
          };
        }

        return {
          blob: new Blob([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], {
            type: att.media_type,
          }),
          contentType: att.media_type,
        };
      },
    };
  }
}
