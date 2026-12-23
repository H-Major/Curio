import { turnCount, versionsOf } from '@/engine/branchSync';
import { ref, watch } from 'vue';
import { getApiClient } from '@/api/transport';
import { createIdempotencyKey } from '@/api/idempotency';
import { ApiError } from '@/api/errors';
import { useProjectStore } from '@/stores/project';
import { useRunStore } from '@/stores/run';
import type {
  BranchDetail,
  RegenerateAccepted,
  RegenerateMessageRequest,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
} from '@/types/api';

type Request =
  | { kind: 'question'; body: SubmitQuestionRequest }
  | { kind: 'regenerate'; body: RegenerateMessageRequest; target: string }
  | { kind: 'retry'; target: string; developmentId?: string };
type Receipt = RegenerateAccepted & Partial<SubmitQuestionAccepted>;

export interface BranchCommand {
  kind: Request['kind'];
  branch: string;
  library: string;
  key: string;
  started: number;
  messageId?: string;
  text?: string;
  originalCount: number;
  stage: 'saving' | 'sending' | 'uncertain' | 'checking' | 'accepted' | 'syncFailed';
  receipt?: Receipt;
  checked?: boolean;
  error?: string;
}

interface Bindings {
  detail: (id: string) => BranchDetail | undefined;
  blocked: (id: string) => boolean;
  refresh: (id: string) => Promise<BranchDetail>;
  checkDraft: (id: string) => Promise<boolean>;
  accepted: (id: string, body: SubmitQuestionRequest) => void;
  reject: (id: string, error: unknown, question: boolean) => void;
  subscribe: (ids: string[]) => void;
}

function matches(detail: BranchDetail | undefined, receipt: Receipt) {
  return detail?.turns.some(
    (turn) =>
      (!receipt.question_message_id ||
        (turn.question_message_id === receipt.question_message_id &&
          turn.question_version_id === receipt.question_version_id)) &&
      versionsOf(turn).some(
        (v) => v.run_id === receipt.run_id && v.id === receipt.answer_version_id,
      ),
  );
}

function ambiguous(error: unknown) {
  return (
    !(error instanceof ApiError) ||
    error.ambiguous ||
    !error.status ||
    error.code === 'NETWORK_ERROR' ||
    error.code === 'UNKNOWN_ERROR'
  );
}

// Write once, then read. Retrying a read can never re-enter the write stage.
// Only the in-memory original byte-equivalent request may be replayed explicitly.
export function useBranchCommands(bindings: Bindings) {
  const commands = ref<Record<string, BranchCommand>>({});
  const requests = new Map<string, Request>();
  const submittingByBranch = ref<Record<string, 'sending' | 'accepted'>>({});
  const retryingByBranch = ref<Record<string, boolean>>({});

  function current(c: BranchCommand) {
    return commands.value[c.branch] === c && c.library === useProjectStore().libraryId;
  }
  function remove(id: string) {
    requests.delete(id);
    delete commands.value[id];
    delete submittingByBranch.value[id];
    delete retryingByBranch.value[id];
  }
  function reset() {
    for (const id of Object.keys(commands.value)) remove(id);
  }
  function begin(id: string, kind: Request['kind'], text?: string, messageId?: string) {
    const detail = bindings.detail(id);
    const runs = useRunStore();
    if (
      !detail ||
      commands.value[id] ||
      bindings.blocked(id) ||
      runs.stoppingRun(id) ||
      runs.getActiveRunForBranch(id)
    )
      return;
    if (navigator.onLine === false) throw new Error('当前离线，恢复网络后请重新操作');
    commands.value[id] = {
      branch: id,
      library: useProjectStore().libraryId,
      stage: 'saving',
      key: createIdempotencyKey(kind),
      originalCount: turnCount(detail),
      started: performance.now(),
      text,
      messageId,
      kind,
    };
    if (kind === 'question') submittingByBranch.value[id] = 'sending';
    else retryingByBranch.value[id] = true;
    return commands.value[id];
  }

  function confirmed(c: BranchCommand) {
    const receipt = c.receipt;
    if (!receipt) return false;
    const run = useRunStore().runsById[receipt.run_id];
    return (
      run?.branch_id === c.branch &&
      run.answer_version_id === receipt.answer_version_id &&
      (!c.messageId || run.message_id === c.messageId) &&
      matches(bindings.detail(c.branch), receipt)
    );
  }

  // A WS snapshot can win the race with either post-acceptance GET. Reconcile
  // against the store as soon as both identities match, including after a retry.
  watch(
    () => Object.values(commands.value).filter(confirmed),
    (ready) => {
      for (const c of ready) if (current(c)) remove(c.branch);
    },
  );

  async function syncAccepted(c: BranchCommand) {
    const receipt = c.receipt;
    if (!receipt || !current(c)) return;
    const id = c.branch;
    const runs = useRunStore();
    c.stage = 'accepted';
    c.error = undefined;
    const ready = () => {
      const run = runs.runsById[receipt.run_id];
      return (
        run?.branch_id === id &&
        run.answer_version_id === receipt.answer_version_id &&
        (!c.messageId || run.message_id === c.messageId)
      );
    };
    const hasTurn = () => matches(bindings.detail(id), receipt);
    const tasks: Promise<unknown>[] = [];
    if (!hasTurn()) tasks.push(bindings.refresh(id));
    if (!ready()) tasks.push(runs.registerNewRun(receipt.run_id, receipt, c.messageId));
    await Promise.allSettled(tasks);
    if (!current(c)) return;
    if (confirmed(c)) {
      remove(id);
    } else {
      c.stage = 'syncFailed';
      c.error = '回答同步失败';
    }
  }

  async function send(c: BranchCommand, request: Request) {
    const api = getApiClient();
    const id = c.branch;
    if (!current(c)) return;
    if (navigator.onLine === false) throw new Error('当前离线，恢复网络后请重新操作');
    requests.set(id, request);
    c.stage = 'sending';
    let receipt: Receipt;
    try {
      if (request.kind === 'question') receipt = await api.submitQuestion(id, request.body, c.key);
      else if (request.kind === 'regenerate')
        receipt = await api.regenerateMessage(request.target, request.body, c.key);
      else receipt = await api.retryRun(request.target, c.key, request.developmentId);
      if (!current(c)) return;
      if (
        receipt?.branch_id !== id ||
        !receipt.run_id ||
        !receipt.answer_version_id ||
        (request.kind === 'question' &&
          (!receipt.question_message_id || !receipt.question_version_id))
      ) {
        throw new Error('服务器返回不完整，请重试');
      }
    } catch (error) {
      if (!current(c)) return;
      if (ambiguous(error)) {
        c.stage = 'uncertain';
        c.checked = false;
        c.error = undefined;
      } else {
        remove(id);
        bindings.reject(id, error, c.kind === 'question');
      }
      throw error;
    }

    c.receipt = receipt;
    c.messageId ??= receipt.question_message_id;
    if (request.kind === 'question') {
      submittingByBranch.value[id] = 'accepted';
      bindings.accepted(id, request.body);
    }
    bindings.subscribe([id]);
    await syncAccepted(c);
  }

  async function question(id: string, text: string, prepare: () => Promise<SubmitQuestionRequest>) {
    const c = begin(id, 'question', text);
    if (!c) return;
    try {
      const body = await prepare();
      await send(c, { kind: 'question', body });
    } catch (error) {
      if (current(c) && c.stage === 'saving') {
        remove(id);
        bindings.reject(id, error, true);
      }
      throw error;
    }
  }

  async function regenerate(id: string, target: string, body: RegenerateMessageRequest) {
    const c = begin(id, 'regenerate', undefined, target);
    if (c) await send(c, { kind: 'regenerate', target, body });
  }
  async function retry(id: string, runId: string) {
    const turn = bindings
      .detail(id)
      ?.turns.find((t) => versionsOf(t).some((v) => v.run_id === runId));
    const c = begin(id, 'retry', undefined, turn?.question_message_id);
    if (c)
      await send(c, {
        kind: 'retry',
        target: runId,
        developmentId: useProjectStore().current?.development?.id,
      });
  }

  async function checkCommand(id: string) {
    const c = commands.value[id];
    if (!c || !current(c)) return;
    if (c.stage === 'syncFailed') return syncAccepted(c);
    if (c.stage !== 'uncertain') return;
    c.stage = 'checking';
    c.checked = false;
    try {
      await bindings.refresh(id);
      if (!current(c)) return;
      if (!(await bindings.checkDraft(id))) throw new Error('草稿状态刷新失败');
      // Without an accepted id we cannot infer ownership from new turns, text
      // equality, or a consumed draft. Never issue another POST from here.
      c.checked = true;
      c.error = undefined;
    } catch (error) {
      c.error = error instanceof Error ? error.message : '刷新失败';
    } finally {
      if (current(c)) c.stage = 'uncertain';
    }
  }

  async function replayCommand(id: string) {
    const c = commands.value[id];
    const request = requests.get(id);
    if (!request || c?.stage !== 'uncertain' || !c.checked || !current(c) || bindings.blocked(id))
      return;
    c.started = performance.now();
    await send(c, request);
  }
  async function endWaiting(id: string) {
    const c = commands.value[id];
    if (c?.stage !== 'uncertain' || !c.checked || !current(c)) return;
    remove(id);
    if (c.kind === 'question') await bindings.checkDraft(id);
  }
  return {
    commands,
    submittingByBranch,
    retryingByBranch,
    question,
    regenerate,
    retry,
    checkCommand,
    replayCommand,
    endWaiting,
    reset,
    remove,
  };
}
