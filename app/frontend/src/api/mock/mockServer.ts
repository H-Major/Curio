import { ApiError } from '@/api/errors';
import type { CurioApiClient } from '@/api/http';
import type { CurioWsClient, WsEventListener, WsStateListener } from '@/api/ws';
import {
  NORMALIZATION_VERSION,
  codePointLength,
  extractPlainTextFromMarkdown,
  sliceByCodePoints,
} from '@/engine/textModel';
import { projectBranchPreview } from '@/lib/branchPreview';
import { generateUuid } from '@/lib/utils';
import type {
  AnchorRecord,
  ApprovalReplyRequest,
  ApprovalReplyResponse,
  AsyncRequestStatus,
  BackupRecord,
  BranchDetail,
  BranchTurn,
  CancelRunRequest,
  CapabilitiesResponse,
  CreateChildBranchAccepted,
  CreateChildBranchRequest,
  CreateTreeRequest,
  CreateTreeResponse,
  GlobalSettings,
  MessageVersionDetail,
  PatchGlobalSettingsRequest,
  RegenerateAccepted,
  RegenerateMessageRequest,
  RenameBranchResponse,
  RenameRequest,
  RenameTreeResponse,
  RestoreBackupRequest,
  RestoreBackupResponse,
  RetryRunAccepted,
  RunSnapshot,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
  TreeDetail,
  TreeExportPayload,
  TreeSummary,
  UsageSnapshot,
  VersionLookupResponse,
} from '@/types/api';
import type { WsConnectionState, WsServerEvent } from '@/types/ws';
import {
  type MockBranchRecord,
  type MockDbState,
  buildBranchNodeSummary,
  buildUsageSnapshot,
  createSeedState,
} from './seedData';

const MOCK_STORAGE_KEY = 'curiotree.mock.db.v1';

interface IdempotencyEntry {
  fingerprint: string;
  response: unknown;
}

interface ActiveSimulation {
  runId: string;
  branchId: string;
  answerVersionId: string;
  questionMessageId: string;
  isRegenerate: boolean;
  previousActiveVersionId: string | null;
  chunks: string[];
  chunkIndex: number;
  timer: ReturnType<typeof setTimeout> | null;
  approvalTimer: ReturnType<typeof setTimeout> | null;
  pausedForApproval: boolean;
  cancelRequested: boolean;
  failWithCode: 'SEARCH_UNAVAILABLE' | 'CODEX_UNREACHABLE' | 'PERMISSION_DENIED' | null;
  simulateCancelRace: boolean;
}

interface PendingAsyncRequest {
  status: AsyncRequestStatus;
  timer: ReturnType<typeof setTimeout> | null;
}

export interface MockServerOptions {
  persist?: boolean;
  chunkIntervalMs?: number;
  prepareDelayMs?: number;
  approvalTimeoutMs?: number;
}

function nowIso(): string {
  return new Date().toISOString();
}

export class MockCurioServer {
  public state: MockDbState;
  private readonly persistEnabled: boolean;
  private readonly chunkIntervalMs: number;
  private readonly prepareDelayMs: number;
  private readonly approvalTimeoutMs: number;

  private readonly idempotencyStore = new Map<string, IdempotencyEntry>();
  private readonly asyncRequests = new Map<string, PendingAsyncRequest>();
  private readonly simulations = new Map<string, ActiveSimulation>();
  private readonly subscribedBranches = new Set<string>();
  private readonly eventListeners = new Set<WsEventListener>();
  private readonly stateListeners = new Set<WsStateListener>();
  private wsState: WsConnectionState = 'disconnected';
  private nextDropCount = 0;

  public readonly api: CurioApiClient;
  public readonly ws: CurioWsClient;

  constructor(options: MockServerOptions = {}) {
    this.persistEnabled = options.persist ?? true;
    this.chunkIntervalMs = options.chunkIntervalMs ?? 70;
    this.prepareDelayMs = options.prepareDelayMs ?? 450;
    this.approvalTimeoutMs = options.approvalTimeoutMs ?? 30_000;
    this.state = this.loadState();

    this.api = this.createApiClient();
    this.ws = this.createWsClient();
  }

  private loadState(): MockDbState {
    if (this.persistEnabled && typeof localStorage !== 'undefined') {
      try {
        const raw = localStorage.getItem(MOCK_STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw) as MockDbState;
          if (parsed && parsed.trees && parsed.branches && parsed.versions) {
            parsed.settings.auxiliary_model ??= null;
            parsed.settings.auxiliary_effort ??= null;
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
    this.idempotencyStore.clear();
    this.asyncRequests.clear();
    this.state = createSeedState();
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

  /**
   * 测试辅助：主动推送一条 WS 事件（如验证已删节点迟到事件、断线重连或外部 tree.changed）
   */
  public emitRawWsEvent(event: WsServerEvent): void {
    if (this.wsState !== 'connected') return;
    for (const listener of this.eventListeners) {
      listener(event);
    }
  }

  /**
   * 测试辅助：模拟断线后重连
   */
  public simulateDisconnectAndReconnect(delayMs = 50): void {
    this.setWsState('reconnecting');
    setTimeout(() => {
      this.setWsState('connected');
      if (this.subscribedBranches.size > 0) {
        this.emitRawWsEvent({
          type: 'subscribed',
          branch_ids: Array.from(this.subscribedBranches),
        });
      }
    }, delayMs);
  }

  private setWsState(next: WsConnectionState): void {
    if (this.wsState === next) return;
    this.wsState = next;
    for (const listener of this.stateListeners) {
      listener(next);
    }
  }

  private emitWsEvent(event: WsServerEvent): void {
    if (this.wsState !== 'connected') return;
    if (
      event.type === 'run.delta' ||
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
        if (this.wsState === 'connected') return;
        this.setWsState('connecting');
        queueMicrotask(() => {
          this.setWsState('connected');
          if (this.subscribedBranches.size > 0) {
            this.emitRawWsEvent({
              type: 'subscribed',
              branch_ids: Array.from(this.subscribedBranches),
            });
          }
        });
      },
      disconnect: () => {
        this.setWsState('disconnected');
      },
      reconnect: () => {
        this.setWsState('reconnecting');
        queueMicrotask(() => {
          this.setWsState('connected');
          if (this.subscribedBranches.size > 0) {
            this.emitRawWsEvent({
              type: 'subscribed',
              branch_ids: Array.from(this.subscribedBranches),
            });
          }
        });
      },
      subscribe: (branchIds: string[]) => {
        const added: string[] = [];
        for (const id of branchIds) {
          if (id && !this.subscribedBranches.has(id)) {
            this.subscribedBranches.add(id);
            added.push(id);
          }
        }
        if (added.length > 0 && this.wsState === 'connected') {
          queueMicrotask(() => {
            this.emitRawWsEvent({ type: 'subscribed', branch_ids: added });
          });
        }
      },
      unsubscribe: (branchIds: string[]) => {
        for (const id of branchIds) {
          this.subscribedBranches.delete(id);
        }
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
          queueMicrotask(() => {
            this.emitRawWsEvent({ type: 'subscribed', branch_ids: added });
          });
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
    if (existing.fingerprint !== fingerprint) {
      throw new ApiError(409, {
        code: 'KEY_CONFLICT',
        message: '相同的 Idempotency-Key 被用于不同内容的请求。',
        retryable: false,
      });
    }
    return structuredClone(existing.response) as T;
  }

  private saveIdempotency(key: string, fingerprint: string, response: unknown): void {
    if (!key) return;
    this.idempotencyStore.set(key, {
      fingerprint,
      response: structuredClone(response),
    });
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
      .filter((a) => a.message_version_id === versionId && Boolean(this.state.branches[a.child_branch_id]))
      .map((a) => ({
        ...a,
        child_branch_title: this.state.branches[a.child_branch_id]?.title ?? a.child_branch_title,
      }));
  }

  private buildBranchDetail(branchId: string): BranchDetail {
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
      ? this.state.anchors[branch.source_anchor_id] ?? null
      : null;
    const parentBranch = branch.parent_branch_id
      ? this.state.branches[branch.parent_branch_id] ?? null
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
        question_text: t.question_text,
        question_created_at: t.question_created_at,
        can_regenerate: regenCheck.can,
        regenerate_disabled_reason: regenCheck.reason,
        active_answer_version_id: t.active_answer_version_id,
        answer_versions: versions,
      };
    });

    const lastTurn = branch.turns[branch.turns.length - 1];
    const tipVersionId = lastTurn?.active_answer_version_id ?? null;
    const activeRun = branch.active_run_id ? this.state.runs[branch.active_run_id] ?? null : null;

    return {
      id: branch.id,
      tree_id: branch.tree_id,
      parent_branch_id: branch.parent_branch_id,
      title: branch.title,
      revision: tree?.summary.revision ?? 1,
      session_generation: branch.session_generation,
      current_tip_version_id: tipVersionId,
      source:
        sourceAnchor && parentBranch
          ? {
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

  private validateModelAndEffort(model: string | null, effort: string | null): {
    resolvedModel: string;
    resolvedEffort: string | null;
  } {
    const caps = this.state.capabilities;
    if (caps.connection_status !== 'connected') {
      throw new ApiError(503, {
        code: 'CODEX_UNREACHABLE',
        message: '无法连接 Codex，请先在设置中检查连接状态。',
        retryable: true,
      });
    }

    const chosenModelId = model ?? caps.default_model;
    const modelCap = caps.models.find((m) => m.id === chosenModelId);
    if (!modelCap || !modelCap.available) {
      throw new ApiError(503, {
        code: 'MODEL_UNAVAILABLE',
        message: `模型 ${chosenModelId ?? '未指定'} 当前不可用或被 Harness 拒绝，请重新选择、重试连接或确认改用默认组合。`,
        retryable: true,
      });
    }

    if (!modelCap.supports_effort) {
      return { resolvedModel: modelCap.id, resolvedEffort: null };
    }

    const chosenEffort = effort ?? (modelCap.id === caps.default_model ? caps.default_effort : null);
    if (!chosenEffort || !modelCap.efforts.some((e) => e.value === chosenEffort)) {
      throw new ApiError(422, {
        code: 'UNSUPPORTED_EFFORT',
        message: `模型 ${modelCap.label} 不支持思考强度「${chosenEffort ?? '空'}」，请重新选择有效档位。`,
        retryable: false,
      });
    }

    return { resolvedModel: modelCap.id, resolvedEffort: chosenEffort };
  }

  private ensureBranchIdle(branch: MockBranchRecord): void {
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
    if (!this.state.settings.auxiliary_model) return;
    const branch = this.state.branches[branchId];
    const original = branch.title;
    setTimeout(() => {
      if (this.state.branches[branchId] !== branch || branch.title !== original) return;
      const tree = this.state.trees[branch.tree_id];
      if (!tree) return;
      void this.api.renameBranch(branchId, {
        title: sliceByCodePoints(question.trim(), 0, 10),
        revision: tree.summary.revision,
      });
    }, this.prepareDelayMs);
  }

  private buildSimulatedAnswerChunks(question: string, branchTitle: string, sourceQuote?: string): string[] {
    const intro = sourceQuote
      ? `针对你在父分支选中的片段「**${sourceQuote}**」，结合问题「${question}」，我们在子分支「${branchTitle}」中展开深入拆解：\n\n`
      : `关于「${question}」，结合当前分支「${branchTitle}」的上下文脉络，可以从以下三个维度理解 💡：\n\n`;

    const body1 =
      '1. **核心机制**：将复杂问题分解为可局部验证的子结构，每层只保留必要的前置语境，避免无关分支信息干扰推理。\n';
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
    questionText: string;
    answerVersion: MessageVersionDetail;
    isRegenerate: boolean;
    previousActiveVersionId: string | null;
    sourceQuote?: string;
  }): RunSnapshot {
    const runId = `run-${generateUuid().slice(0, 8)}`;
    const snapshot: RunSnapshot = {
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
    };

    params.answerVersion.run_id = runId;
    params.answerVersion.status = 'running';
    params.branch.active_run_id = runId;
    params.branch.last_visible_status = 'running';
    this.state.runs[runId] = snapshot;
    this.saveState();

    const q = params.questionText;
    const needsApproval = q.includes('[审批]') || q.includes('搜索审批');
    const failWithCode = q.includes('[断网]')
      ? 'SEARCH_UNAVAILABLE'
      : q.includes('[断连]')
        ? 'CODEX_UNREACHABLE'
        : q.includes('[权限]')
          ? 'PERMISSION_DENIED'
          : q.includes('[失败]')
            ? 'CODEX_UNREACHABLE'
            : null;
    const simulateCancelRace = q.includes('[取消竞争]');

    const chunks = this.buildSimulatedAnswerChunks(q, params.branch.title, params.sourceQuote);

    const sim: ActiveSimulation = {
      runId,
      branchId: params.branch.id,
      answerVersionId: params.answerVersion.id,
      questionMessageId: params.questionMessageId,
      isRegenerate: params.isRegenerate,
      previousActiveVersionId: params.previousActiveVersionId,
      chunks,
      chunkIndex: 0,
      timer: null,
      approvalTimer: null,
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
        description: '请求单次联网搜索以核验最新参考资料（学习模式仅开放受控搜索）。',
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
        description: run.pending_approval.description,
        expires_at: expiresAt,
      });

      sim.approvalTimer = setTimeout(() => {
        if (run.pending_approval?.approval_id === approvalId) {
          run.pending_approval = null;
          sim.pausedForApproval = false;
          this.finishRunAsFailed(sim, run, branch, version, {
            code: 'PERMISSION_DENIED',
            message: '工具审批已超时，默认拒绝该次搜索调用。',
            retryable: true,
          });
        }
      }, this.approvalTimeoutMs);
      return;
    }

    // 触发中途失败场景（搜索不可用 / Codex 不可达 / 权限拒绝）
    if (sim.failWithCode && sim.chunkIndex === 1) {
      const messages: Record<NonNullable<ActiveSimulation['failWithCode']>, string> = {
        SEARCH_UNAVAILABLE: '联网搜索不可用，本轮已结束，请稍后手动重试。',
        CODEX_UNREACHABLE: '无法连接 Codex，本轮已结束，保留已生成部分并等待手动重试。',
        PERMISSION_DENIED: '学习模式禁止执行未授权工具，已中止该操作。',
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
      const delta = sim.chunks[sim.chunkIndex];
      sim.chunkIndex += 1;
      run.seq += 1;
      run.text += delta;
      run.updated_at = nowIso();
      version.raw_text = run.text;
      version.normalized_text = extractPlainTextFromMarkdown(run.text);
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
        sim.timer = setTimeout(() => {
          this.finishRunAsCompleted(sim, run, branch, version);
        }, sim.simulateCancelRace ? 350 : this.chunkIntervalMs);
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

    this.state.quota.seq += 1;
    if (this.state.quota.five_hour_percent !== null) {
      this.state.quota.five_hour_percent = Math.max(0, this.state.quota.five_hour_percent - 1);
    }

    this.emitWsEvent({
      type: 'usage.updated',
      branch_id: branchId,
      generation: ctx.generation,
      context: {
        seq: ctx.seq,
        remaining_percent: ctx.remaining_percent,
      },
      quota: {
        pool_id: this.state.quota.pool_id,
        seq: this.state.quota.seq,
        five_hour_percent: this.state.quota.five_hour_percent,
        week_percent: this.state.quota.week_percent,
      },
    });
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
    version.normalized_text = extractPlainTextFromMarkdown(run.text);

    // 若是重新生成，原回答及其独有后续问答转为只读，当前路径原子切换至新版本
    if (sim.isRegenerate) {
      const turnIdx = branch.turns.findIndex((t) => t.question_message_id === sim.questionMessageId);
      if (turnIdx >= 0) {
        const prevVersionId = sim.previousActiveVersionId;
        const removedSubsequent = branch.turns.slice(turnIdx + 1);
        if (prevVersionId && removedSubsequent.length > 0) {
          this.state.historical_subsequent[prevVersionId] = removedSubsequent.map((st) => ({
            question_message_id: st.question_message_id,
            question_text: st.question_text,
            question_created_at: st.question_created_at,
            answer_version: st.active_answer_version_id
              ? structuredClone(this.state.versions[st.active_answer_version_id] ?? null)
              : null,
          }));
        }
        branch.turns[turnIdx].active_answer_version_id = version.id;
        branch.turns = branch.turns.slice(0, turnIdx + 1);
      }
    }

    branch.active_run_id = null;
    branch.last_visible_status = 'completed';
    branch.updated_at = nowIso();
    this.simulations.delete(sim.runId);
    this.saveState();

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
    run.pending_approval = null;
    run.updated_at = nowIso();

    version.status = 'cancelled';
    version.raw_text = run.text;
    version.normalized_text = extractPlainTextFromMarkdown(run.text);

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
    this.saveState();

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
    version.normalized_text = extractPlainTextFromMarkdown(run.text);

    if (sim.isRegenerate && sim.previousActiveVersionId) {
      const turn = branch.turns.find((t) => t.question_message_id === sim.questionMessageId);
      if (turn) {
        turn.active_answer_version_id = sim.previousActiveVersionId;
      }
    }

    branch.active_run_id = null;
    branch.last_visible_status = 'failed';
    branch.updated_at = nowIso();
    this.simulations.delete(sim.runId);
    this.saveState();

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

  private createApiClient(): CurioApiClient {
    return {
      listTrees: async (): Promise<TreeSummary[]> => {
        return Object.values(this.state.trees)
          .map((t) => ({
            ...structuredClone(t.summary),
            branch_count: t.branch_ids.filter((id) => Boolean(this.state.branches[id])).length,
          }))
          .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
      },

      createTree: async (req: CreateTreeRequest): Promise<CreateTreeResponse> => {
        const title = req.title.trim() || '新学习树';
        const now = nowIso();
        const treeId = `tree-${generateUuid().slice(0, 8)}`;
        const rootBranchId = `b-${generateUuid().slice(0, 8)}`;

        const rootBranch: MockBranchRecord = {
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
          id: treeId,
          title,
          root_branch_id: rootBranchId,
          revision: 1,
          branch_count: 1,
          created_at: now,
          updated_at: now,
        };

        this.state.branches[rootBranchId] = rootBranch;
        this.state.trees[treeId] = { summary, branch_ids: [rootBranchId] };
        this.state.usage_by_branch[rootBranchId] = {
          generation: 1,
          seq: 1,
          remaining_percent: 100,
        };
        this.saveState();

        return {
          tree: structuredClone(summary),
          root_branch: buildBranchNodeSummary(rootBranch, this.state.runs, this.state.anchors),
        };
      },

      getTree: async (treeId: string): Promise<TreeDetail> => {
        const tree = this.state.trees[treeId];
        if (!tree) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标学习树不存在。',
            retryable: false,
          });
        }
        const branches = tree.branch_ids
          .map((id) => this.state.branches[id])
          .filter((b): b is MockBranchRecord => Boolean(b))
          .map((b) => buildBranchNodeSummary(b, this.state.runs, this.state.anchors));
        return {
          id: tree.summary.id,
          title: tree.summary.title,
          root_branch_id: tree.summary.root_branch_id,
          revision: tree.summary.revision,
          created_at: tree.summary.created_at,
          updated_at: tree.summary.updated_at,
          branches,
        };
      },

      renameTree: async (treeId: string, req: RenameRequest): Promise<RenameTreeResponse> => {
        const tree = this.state.trees[treeId];
        if (!tree) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标学习树不存在。', retryable: false });
        }
        if (tree.summary.revision !== req.revision) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '树版本已更新，请刷新后重试重命名。',
            retryable: true,
          });
        }
        const now = nowIso();
        tree.summary.title = req.title.trim() || tree.summary.title;
        tree.summary.revision += 1;
        tree.summary.updated_at = now;
        this.saveState();

        this.emitWsEvent({
          type: 'tree.changed',
          tree_id: treeId,
          revision: tree.summary.revision,
          reason: 'tree_renamed',
        });

        return {
          id: treeId,
          title: tree.summary.title,
          revision: tree.summary.revision,
          updated_at: now,
        };
      },

      deleteTree: async (treeId: string, revision: number): Promise<void> => {
        const tree = this.state.trees[treeId];
        if (!tree) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标学习树不存在。', retryable: false });
        }
        if (tree.summary.revision !== revision) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '学习树版本已变更，已刷新状态，请再次确认删除。',
            retryable: true,
          });
        }

        for (const bid of tree.branch_ids) {
          this.cancelActiveRunInBranch(bid);
          delete this.state.branches[bid];
          delete this.state.usage_by_branch[bid];
        }
        for (const [aid, anchor] of Object.entries(this.state.anchors)) {
          if (tree.branch_ids.includes(anchor.child_branch_id)) {
            delete this.state.anchors[aid];
          }
        }
        delete this.state.trees[treeId];
        this.saveState();
      },

      renameBranch: async (branchId: string, req: RenameRequest): Promise<RenameBranchResponse> => {
        const branch = this.state.branches[branchId];
        if (!branch) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标分支不存在。', retryable: false });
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

      deleteBranch: async (branchId: string, revision: number): Promise<void> => {
        const branch = this.state.branches[branchId];
        if (!branch) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标分支不存在。', retryable: false });
        }
        if (branch.parent_branch_id === null) {
          throw new ApiError(403, {
            code: 'PERMISSION_DENIED',
            message: '根分支仅允许通过学习树删除入口删除。',
            retryable: false,
          });
        }
        const tree = this.state.trees[branch.tree_id];
        if (tree && tree.summary.revision !== revision) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '学习树版本已变化，请刷新后再次确认删除。',
            retryable: true,
          });
        }

        const subtreeIds = this.collectSubtreeBranchIds(branchId);
        const subtreeSet = new Set(subtreeIds);

        for (const id of subtreeIds) {
          this.cancelActiveRunInBranch(id);
          delete this.state.branches[id];
          delete this.state.usage_by_branch[id];
        }
        for (const [aid, anchor] of Object.entries(this.state.anchors)) {
          if (subtreeSet.has(anchor.child_branch_id)) {
            delete this.state.anchors[aid];
          }
        }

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
        }
      },

      getBranch: async (branchId: string): Promise<BranchDetail> => {
        return this.buildBranchDetail(branchId);
      },

      getBranchPreview: async (branchId: string) => {
        const detail = this.buildBranchDetail(branchId);
        return projectBranchPreview(detail, detail.active_run);
      },

      getVersion: async (versionId: string): Promise<VersionLookupResponse> => {
        const version = this.state.versions[versionId];
        if (!version) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标消息版本不存在。',
            retryable: false,
          });
        }
        const branch = this.state.branches[version.branch_id];
        if (!branch) {
          throw new ApiError(404, {
            code: 'NOT_FOUND',
            message: '目标消息所属分支已被删除。',
            retryable: false,
          });
        }
        const turn = branch.turns.find((t) => t.answer_version_ids.includes(versionId));
        const isHistorical = !this.isVersionOnCurrentPath(branch, versionId);
        const subsequentTurns = structuredClone(this.state.historical_subsequent[versionId] ?? []);
        return {
          version: {
            ...structuredClone(version),
            anchors: this.getLivingAnchorsForVersion(versionId),
          },
          branch_id: branch.id,
          tree_id: branch.tree_id,
          is_historical: isHistorical,
          question_message_id: turn?.question_message_id ?? null,
          question_text: turn?.question_text ?? null,
          question_created_at: turn?.question_created_at ?? null,
          subsequent_turns: subsequentTurns,
        };
      },

      createChildBranch: async (
        branchId: string,
        req: CreateChildBranchRequest,
        idempotencyKey: string,
      ): Promise<CreateChildBranchAccepted> => {
        const fingerprint = JSON.stringify({ branchId, req });
        const cached = this.checkIdempotency<CreateChildBranchAccepted>(idempotencyKey, fingerprint);
        if (cached) return cached;

        const parent = this.state.branches[branchId];
        if (!parent) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '父分支不存在。', retryable: false });
        }
        const tree = this.state.trees[parent.tree_id];
        if (!tree || tree.summary.revision !== req.revision || req.question.includes('[冲突]')) {
          throw new ApiError(409, {
            code: 'REVISION_CONFLICT',
            message: '树结构版本冲突，请刷新后再试。',
            retryable: true,
          });
        }

        const sourceVersion = this.state.versions[req.anchor.message_version_id];
        if (!sourceVersion || sourceVersion.branch_id !== branchId) {
          throw new ApiError(422, {
            code: 'INVALID_ANCHOR',
            message: '来源消息版本不属于该父分支。',
            retryable: false,
          });
        }
        if (!this.isVersionOnCurrentPath(parent, sourceVersion.id)) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '来源回答属于只读历史版本，不能创建子分支。',
            retryable: false,
          });
        }
        if (sourceVersion.status !== 'completed') {
          throw new ApiError(422, {
            code: 'INVALID_ANCHOR',
            message: '仅当前路径已完成且未取消的回答允许创建子分支。',
            retryable: false,
          });
        }

        // 校验 Unicode 码点区间与原文
        const sliced = sliceByCodePoints(
          sourceVersion.normalized_text,
          req.anchor.start_offset,
          req.anchor.end_offset,
        );
        if (
          req.anchor.start_offset < 0 ||
          req.anchor.end_offset <= req.anchor.start_offset ||
          req.anchor.end_offset > codePointLength(sourceVersion.normalized_text) ||
          sliced !== req.anchor.exact_text
        ) {
          // 放宽对换行空白差异的校验，仅当 exact_text 根本不存在时判 INVALID_ANCHOR
          if (!sourceVersion.normalized_text.includes(req.anchor.exact_text)) {
            throw new ApiError(422, {
              code: 'INVALID_ANCHOR',
              message: '所选锚点区间与父回答规范化文本不匹配。',
              retryable: false,
            });
          }
        }

        // 校验超限
        if (req.question.includes('[超限]') || req.question.length > 4000) {
          throw new ApiError(422, {
            code: 'INPUT_TOO_LONG',
            message: '问题与选文超出当前模型上下文窗口上限，请缩短输入后再试。',
            retryable: false,
          });
        }

        // 校验模型与档位
        const { resolvedModel, resolvedEffort } = this.validateModelAndEffort(req.model, req.effort);

        const requestId = `req-${generateUuid().slice(0, 8)}`;
        const accepted: CreateChildBranchAccepted = {
          request_id: requestId,
          status: 'preparing',
        };
        this.saveIdempotency(idempotencyKey, fingerprint, accepted);

        const pending: PendingAsyncRequest = {
          status: {
            request_id: requestId,
            status: 'preparing',
            stage_message: '正在压缩父分支截至分叉点的历史并创建独立会话…',
          },
          timer: null,
        };
        this.asyncRequests.set(requestId, pending);

        pending.timer = setTimeout(() => {
          // 模拟摘要失败或准备期间版本过期
          if (req.question.includes('[摘要失败]')) {
            pending.status = {
              request_id: requestId,
              status: 'failed',
              error: {
                code: 'SUMMARY_FAILED',
                message: '父分支历史摘要生成失败，已停止创建并保留草稿，请重试。',
                retryable: true,
              },
            };
            return;
          }
          if (!this.state.branches[branchId] || !this.isVersionOnCurrentPath(parent, sourceVersion.id)) {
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
          const newBranchId = `b-${generateUuid().slice(0, 8)}`;
          const newAnchorId = `anc-${generateUuid().slice(0, 8)}`;
          const qMsgId = `m-${generateUuid().slice(0, 8)}`;
          const qVerId = `vq-${generateUuid().slice(0, 8)}`;
          const aVerId = `va-${generateUuid().slice(0, 8)}`;

          const branchTitle =
            req.title.trim() ||
            sliceByCodePoints(req.anchor.exact_text, 0, 18) + '…';

          const anchorRecord: AnchorRecord = {
            ...req.anchor,
            normalization_version: NORMALIZATION_VERSION,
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
            search_enabled: this.state.settings.search_enabled,
            status: 'running',
            error: null,
            run_id: null,
            created_at: now,
            anchors: [],
          };

          const newBranch: MockBranchRecord = {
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
                question_text: req.question.trim(),
                question_created_at: now,
                active_answer_version_id: aVerId,
                answer_version_ids: [aVerId],
              },
            ],
          };

          this.state.anchors[newAnchorId] = anchorRecord;
          this.state.versions[aVerId] = answerVersion;
          this.state.branches[newBranchId] = newBranch;
          if (!req.title.trim()) this.simulateTitle(newBranchId, req.question);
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
            questionText: req.question.trim(),
            answerVersion,
            isRegenerate: false,
            previousActiveVersionId: null,
            sourceQuote: req.anchor.exact_text,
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
        const fingerprint = JSON.stringify({ branchId, req });
        const cached = this.checkIdempotency<SubmitQuestionAccepted>(idempotencyKey, fingerprint);
        if (cached) return cached;

        const branch = this.state.branches[branchId];
        if (!branch) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标分支不存在。', retryable: false });
        }
        this.ensureBranchIdle(branch);

        const lastTurn = branch.turns[branch.turns.length - 1];
        const currentTip = lastTurn?.active_answer_version_id ?? null;
        if (req.tip_version_id !== currentTip) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '当前路径已变化或正在查看历史只读版本，请返回当前路径后再提交。',
            retryable: false,
          });
        }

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
            message: '当前模型暂不可用或被 Harness 拒绝，请重新选择、重试连接或确认改用默认组合。',
            retryable: true,
          });
        }

        const { resolvedModel, resolvedEffort } = this.validateModelAndEffort(req.model, req.effort);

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
          search_enabled: this.state.settings.search_enabled,
          status: 'running',
          error: null,
          run_id: null,
          created_at: now,
          anchors: [],
        };

        this.state.versions[aVerId] = answerVersion;
        if (!branch.turns.length && branch.updated_at === branch.created_at) {
          this.simulateTitle(branch.id, req.question);
        }
        branch.turns.push({
          question_message_id: qMsgId,
          question_version_id: qVerId,
          question_text: req.question.trim(),
          question_created_at: now,
          active_answer_version_id: aVerId,
          answer_version_ids: [aVerId],
        });

        const run = this.startRunSimulation({
          branch,
          questionMessageId: qMsgId,
          questionText: req.question.trim(),
          answerVersion,
          isRegenerate: false,
          previousActiveVersionId: null,
        });

        const accepted: SubmitQuestionAccepted = {
          run_id: run.run_id,
          branch_id: branchId,
          question_message_id: qMsgId,
          question_version_id: qVerId,
          answer_version_id: aVerId,
        };
        this.saveIdempotency(idempotencyKey, fingerprint, accepted);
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
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标问题不存在。', retryable: false });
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

        const { resolvedModel, resolvedEffort } = this.validateModelAndEffort(
          req.model ?? this.state.settings.model,
          req.effort ?? this.state.settings.effort,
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
          search_enabled: this.state.settings.search_enabled,
          status: 'running',
          error: null,
          run_id: null,
          created_at: now,
          anchors: [],
        };

        const prevActiveId = turn.active_answer_version_id;
        this.state.versions[aVerId] = answerVersion;
        turn.answer_version_ids.push(aVerId);

        const run = this.startRunSimulation({
          branch: targetBranch,
          questionMessageId: messageId,
          questionText: turn.question_text,
          answerVersion,
          isRegenerate: true,
          previousActiveVersionId: prevActiveId,
        });

        const accepted: RegenerateAccepted = {
          run_id: run.run_id,
          branch_id: targetBranch.id,
          answer_version_id: aVerId,
        };
        this.saveIdempotency(idempotencyKey, fingerprint, accepted);
        return accepted;
      },

      retryRun: async (runId: string, idempotencyKey: string): Promise<RetryRunAccepted> => {
        const fingerprint = JSON.stringify({ runId });
        const cached = this.checkIdempotency<RetryRunAccepted>(idempotencyKey, fingerprint);
        if (cached) return cached;

        const oldRun = this.state.runs[runId];
        if (!oldRun) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标执行任务不存在。', retryable: false });
        }
        const branch = this.state.branches[oldRun.branch_id];
        if (!branch) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标分支不存在。', retryable: false });
        }
        this.ensureBranchIdle(branch);

        const turn = branch.turns.find((t) => t.question_message_id === oldRun.message_id);
        if (!turn || turn.active_answer_version_id !== oldRun.answer_version_id) {
          throw new ApiError(409, {
            code: 'HISTORICAL_VERSION_READ_ONLY',
            message: '仅当前路径上失败的任务允许原样重试。',
            retryable: false,
          });
        }

        const { resolvedModel, resolvedEffort } = this.validateModelAndEffort(
          oldRun.model ?? this.state.settings.model,
          oldRun.effort ?? this.state.settings.effort,
        );

        // 原样重试：复写或替换为同一问题的最新尝试，不重复建分支或首问
        const version = this.state.versions[oldRun.answer_version_id];
        version.raw_text = '';
        version.normalized_text = '';
        version.status = 'running';
        version.error = null;
        version.model = resolvedModel;
        version.effort = resolvedEffort;

        // 去掉失败触发关键字以便重试时正常完成
        const cleanQuestion = turn.question_text
          .replace(/\[(?:失败|断网|断连|权限)\]/g, '')
          .trim() || turn.question_text;

        const newRun = this.startRunSimulation({
          branch,
          questionMessageId: turn.question_message_id,
          questionText: cleanQuestion,
          answerVersion: version,
          isRegenerate: false,
          previousActiveVersionId: null,
        });

        const accepted: RetryRunAccepted = {
          run_id: newRun.run_id,
          branch_id: branch.id,
          answer_version_id: version.id,
        };
        this.saveIdempotency(idempotencyKey, fingerprint, accepted);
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

          if (req.decision === 'allow_once') {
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

      getSettings: async (): Promise<GlobalSettings> => {
        return structuredClone(this.state.settings);
      },

      patchSettings: async (req: PatchGlobalSettingsRequest): Promise<GlobalSettings> => {
        const next: GlobalSettings = {
          ...this.state.settings,
          ...req,
        };
        if (req.auxiliary_model !== undefined || req.auxiliary_effort !== undefined) {
          const { auxiliary_model: model, auxiliary_effort: effort } = next;
          const resolved = model === null ? null : this.validateModelAndEffort(model, effort);
          if ((resolved?.resolvedEffort ?? null) !== effort) {
            throw new ApiError(422, {
              code: 'UNSUPPORTED_EFFORT',
              message: '请选择匹配的辅助模型与思考强度',
              retryable: false,
            });
          }
        }
        // 若更新了 model / effort，仅在两者同时确定且模型可用时检查档位兼容性
        if (req.model !== undefined || req.effort !== undefined) {
          const modelCap = this.state.capabilities.models.find((m) => m.id === next.model);
          if (modelCap && !modelCap.supports_effort) {
            next.effort = null;
          }
        }
        this.state.settings = next;
        this.saveState();
        return structuredClone(next);
      },

      getCapabilities: async (): Promise<CapabilitiesResponse> => {
        return structuredClone(this.state.capabilities);
      },

      checkConnection: async (): Promise<CapabilitiesResponse> => {
        const codexPath = this.state.settings.codex_path.trim();
        const unreachable = codexPath.includes('invalid') || codexPath.includes('missing');
        this.state.capabilities = {
          ...this.state.capabilities,
          connection_status: unreachable ? 'disconnected' : 'connected',
          connection_message: unreachable
            ? '未在指定路径找到可执行的 Codex 程序，请核对路径设置。'
            : '本地 Codex ACP 适配器检测通过，可正常收发问答与受控搜索。',
          auth_status: unreachable ? 'unauthenticated' : 'authenticated',
          checked_at: nowIso(),
        };
        this.saveState();
        return structuredClone(this.state.capabilities);
      },

      getBranchUsage: async (branchId: string): Promise<UsageSnapshot> => {
        return buildUsageSnapshot(this.state, branchId);
      },

      exportTree: async (treeId: string): Promise<TreeExportPayload> => {
        const tree = this.state.trees[treeId];
        if (!tree) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标学习树不存在。', retryable: false });
        }
        const branches = tree.branch_ids
          .map((id) => this.state.branches[id])
          .filter((b): b is MockBranchRecord => Boolean(b))
          .map((b) => {
            const detail = this.buildBranchDetail(b.id);
            return {
              id: b.id,
              parent_branch_id: b.parent_branch_id,
              title: b.title,
              source_anchor: detail.source?.anchor ?? null,
              turns: detail.turns,
            };
          });
        return {
          export_version: 1,
          exported_at: nowIso(),
          tree: structuredClone(tree.summary),
          branches,
        };
      },

      listBackups: async (): Promise<BackupRecord[]> => {
        return this.state.backups
          .map((b) => structuredClone(b.record))
          .sort((a, b) => b.created_at.localeCompare(a.created_at));
      },

      createBackup: async (): Promise<BackupRecord> => {
        const { backups: _existing, ...snapshot } = this.state;
        const clonedSnapshot = structuredClone(snapshot);
        const serializedSize = new Blob([JSON.stringify(clonedSnapshot)]).size;
        const record: BackupRecord = {
          id: `backup-${generateUuid().slice(0, 8)}`,
          created_at: nowIso(),
          schema_version: '1.0',
          compatible: true,
          tree_count: Object.keys(clonedSnapshot.trees).length,
          branch_count: Object.keys(clonedSnapshot.branches).length,
          size_bytes: serializedSize,
          note: `手动备份（${Object.keys(clonedSnapshot.trees).length} 棵树 / ${Object.keys(clonedSnapshot.branches).length} 个分支）`,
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
        const found = this.state.backups.find((b) => b.record.id === backupId);
        if (!found) {
          throw new ApiError(404, { code: 'NOT_FOUND', message: '目标备份记录不存在。', retryable: false });
        }
        this.clearAllTimers();
        const existingBackups = this.state.backups;
        this.state = {
          ...structuredClone(found.snapshot),
          backups: existingBackups,
        };
        this.saveState();
        return {
          restored_backup_id: backupId,
          restored_at: nowIso(),
          tree_count: Object.keys(this.state.trees).length,
        };
      },
    };
  }
}
