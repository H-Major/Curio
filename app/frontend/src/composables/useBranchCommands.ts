import { getActivePinia } from 'pinia';
import { turnCount, versionsOf } from '@/engine/branchSync';
import { ref, watch } from 'vue';
import { getApiClient } from '@/api/transport';
import { createIdempotencyKey } from '@/api/idempotency';
import { useCommandRecovery } from '@/lib/commandRecovery';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { sharedSessionMessage } from '@/lib/sessionMessages';
import { useProjectStore } from '@/stores/project';
import { useRunStore } from '@/stores/run';
import type {
  BranchDetail,
  QuestionEdit,
  RegenerateAccepted,
  RegenerateMessageRequest,
  SessionLabel,
  SessionMessage,
  SubmitQuestionAccepted,
  SubmitQuestionRequest,
} from '@/types/api';

type Request =
  | { kind: 'question'; body: SubmitQuestionRequest }
  | { kind: 'regenerate'; body: RegenerateMessageRequest; target: string }
  | { kind: 'retry'; target: string; developmentId?: string; edit?: QuestionEdit };
type Receipt = RegenerateAccepted & Partial<SubmitQuestionAccepted>;

export interface BranchCommand {
  kind: Request['kind'];
  branch: string;
  library: string;
  key: string;
  messageId?: string;
  text?: string;
  path_spans?: SubmitQuestionRequest["path_spans"];
  sessionMessage?: SessionMessage;
  originalCount: number;
  stage: 'saving' | 'sending' | 'accepted';
  receipt?: Receipt;
}

interface Bindings {
  detail: (id: string) => BranchDetail | undefined;
  blocked: (id: string) => boolean;
  refresh: (id: string) => Promise<BranchDetail>;
  refreshDraft: (id: string) => void;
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

export function useBranchCommands(bindings: Bindings) {
  const pinia=getActivePinia();
  const {pendingCommand, readForCommand, recoverSubmission} = useCommandRecovery(pinia);
  const commands = ref<Record<string, BranchCommand>>({});
  const device = useDevicePreferences(pinia);
  const submittingByBranch = ref<Record<string, 'sending' | 'accepted'>>({});
  const retryingByBranch = ref<Record<string, boolean>>({});

  function current(c: BranchCommand) {
    return (
      device.live() && commands.value[c.branch] === c && c.library === useProjectStore(pinia).libraryId
    );
  }
  function remove(id: string) {
    delete commands.value[id];
    delete submittingByBranch.value[id];
    delete retryingByBranch.value[id];
  }
  function reset() {
    for (const id of Object.keys(commands.value)) remove(id);
  }
  function begin(id: string, kind: Request['kind'], text?: string, messageId?: string) {
    const detail = bindings.detail(id);
    const runs = useRunStore(pinia);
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
      library: useProjectStore(pinia).libraryId,
      stage: 'saving',
      key: createIdempotencyKey(kind),
      originalCount: turnCount(detail),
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
    const run = useRunStore(pinia).runsById[receipt.run_id];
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

  async function syncAccepted(c: BranchCommand, restored: boolean) {
    const receipt = c.receipt;
    if (!receipt || !current(c)) return;
    const id = c.branch;
    const runs = useRunStore(pinia);
    c.stage = 'accepted';
    const ready = () => {
      const run = runs.runsById[receipt.run_id];
      return (
        run?.branch_id === id &&
        run.answer_version_id === receipt.answer_version_id &&
        (!c.messageId || run.message_id === c.messageId)
      );
    };
    const hasTurn = () => matches(bindings.detail(id), receipt);
    // After admission retry only the missing reads. Either may be satisfied
    // by a subscription while the other is still in flight.
    const tasks: Promise<unknown>[] = [];
    if (!hasTurn())
      tasks.push(
        readForCommand(
          async () => {
            const detail = await bindings.refresh(id);
            // A fresh page may exclude a much older turn restored from tab storage.
            // For a live submission a pre-write snapshot is not a successful sync.
            if (
              !restored &&
              !hasTurn() &&
              !matches(detail, receipt) &&
              turnCount(detail) <= c.originalCount
            )
              throw new Error('对话尚未同步');
          },
          () => current(c) && !hasTurn(),
        ),
      );
    if (!ready())
      tasks.push(
        readForCommand(
          () => runs.registerNewRun(receipt.run_id, receipt, c.messageId),
          () => current(c) && !ready(),
        ),
      );
    await Promise.allSettled(tasks);
    if (current(c)) remove(id);
  }

  async function send(c: BranchCommand, request?: Request) {
    const api = getApiClient(pinia);
    const id = c.branch;
    if (!current(c)) return;
    c.stage = 'sending';
    let receipt: Receipt;
    try {
      receipt = await recoverSubmission<Receipt>({
        operation: c.kind === 'question' ? 'questions' : c.kind,
        branch: id,
        key: c.key,
        current: () => current(c),
        canReplay: () => !bindings.blocked(id) && !useRunStore(pinia).getActiveRunForBranch(id),
        submit:
          request &&
          (() => {
            if (request.kind === 'question') return api.submitQuestion(id, request.body, c.key);
            if (request.kind === 'regenerate')
              return api.regenerateMessage(request.target, request.body, c.key);
            return api.retryRun(request.target, c.key, request.developmentId, request.edit);
          }),
      });
    } catch (error) {
      if (!current(c)) return;
      remove(id);
      bindings.reject(id, error, c.kind === 'question');
      if (request) throw error;
      if (c.kind === 'question') bindings.refreshDraft(id);
      return;
    }
    if (!current(c)) return;
    c.receipt = receipt;
    c.messageId ??= receipt.question_message_id;
    if (c.kind === 'question') {
      submittingByBranch.value[id] = 'accepted';
      if (request?.kind === 'question') bindings.accepted(id, request.body);
      else bindings.refreshDraft(id);
    }
    bindings.subscribe([id]);
    await syncAccepted(c, !request);
  }

  // A reloaded tab has no original body. It may find a running task already
  // on screen, so it must not go through begin() or create another bubble.
  function restore(id: string) {
    if (commands.value[id]) return;
    const ticket = pendingCommand(id);
    if (!ticket || ticket.operation === 'children') return;
    const kind = ticket.operation === 'questions' ? 'question' : ticket.operation;
    commands.value[id] = {
      branch: id,
      kind,
      library: useProjectStore(pinia).libraryId,
      key: ticket.key,
      originalCount: turnCount(bindings.detail(id)),
      stage: 'sending',
    };
    if (kind === 'question') submittingByBranch.value[id] = 'sending';
    else retryingByBranch.value[id] = true;
    void send(commands.value[id]);
  }

  async function question(
    id: string,
    text: string,
    prepare: () => Promise<SubmitQuestionRequest>,
    selectedSessions: SessionLabel[] = [],
    spans?: SubmitQuestionRequest["path_spans"],
  ) {
    const c = begin(id, 'question', text);
    if (!c) return;
    c.path_spans = spans;
    c.sessionMessage = sharedSessionMessage(selectedSessions);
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
  async function retry(id: string, runId: string, edit?: QuestionEdit) {
    const turn = bindings
      .detail(id)
      ?.turns.find((t) => versionsOf(t).some((v) => v.run_id === runId));
    const c = begin(id, 'retry', undefined, turn?.question_message_id);
    if (c)
      await send(c, {
        kind: 'retry',
        target: runId,
        edit,
        developmentId: useProjectStore(pinia).current?.development?.id,
      });
  }

  return {
    commands,
    submittingByBranch,
    retryingByBranch,
    question,
    regenerate,
    retry,
    restore,
    reset,
    remove,
  };
}
