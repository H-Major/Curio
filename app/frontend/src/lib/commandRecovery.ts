import { getActivePinia, type Pinia } from 'pinia';
import { endpointFor } from '@/remote/scope';
import { ApiError } from '@/api/errors';
import { getApiClient } from '@/api/transport';
import { useAuthStore } from '@/stores/auth';
import { useProjectStore } from '@/stores/project';
import type { CommandOperation, CommandReceipt } from '@/types/api';
import { useDevicePreferences } from './devicePreferences';
import { interruptedRead } from './readRecovery';

const recoveryWindow = 60_000;
const waiters = new WeakMap<Pinia, Set<() => void>>();
export function useCommandRecovery(pinia = getActivePinia()) {
  if (!pinia) throw new Error('未初始化工作区');
  const target = endpointFor(pinia);
  const waiting = waiters.get(pinia) ?? new Set<() => void>();
  waiters.set(pinia, waiting);

  // Events only shorten a pending delay. They never start a concurrent write or read.
  function wakeCommandReads() {
    for (const wake of waiting) wake();
  }

  function waitForCommandRead(ms: number) {
    return new Promise<void>((resolve) => {
      const wake = () => {
        clearTimeout(timer);
        waiting.delete(wake);
        window.removeEventListener('online', wake);
        window.removeEventListener('pageshow', wake);
        document.removeEventListener('visibilitychange', visible);
        resolve();
      };
      const visible = () => {
        if (!document.hidden) wake();
      };
      const timer = setTimeout(wake, ms);
      waiting.add(wake);
      window.addEventListener('online', wake);
      window.addEventListener('pageshow', wake);
      document.addEventListener('visibilitychange', visible);
    });
  }

  function uncertainResponse(error: unknown) {
    return (
      !(error instanceof ApiError) ||
      error.ambiguous ||
      !error.status ||
      error.code === 'UNKNOWN_ERROR' ||
      interruptedRead(error)
    );
  }

  // For reads and idempotent close-if-absent only. A permission or target error
  // is final for this view, never evidence that the original write was lost.
  async function readForCommand<T>(read: () => Promise<T>, current: () => boolean): Promise<T> {
    let delay = 400;
    while (current()) {
      try {
        return await read();
      } catch (error) {
        const busy =
          error instanceof ApiError &&
          (error.code === 'RATE_LIMITED' || error.code === 'WORKSPACE_BUSY');
        if (!current() || (!busy && !uncertainResponse(error))) throw error;
        const retryAfter = busy ? Number(error.details?.retry_after) || 0 : 0;
        await waitForCommandRead(Math.max(delay, retryAfter * 1000));
        delay = Math.min(delay * 2, 15_000);
      }
    }
    throw new DOMException('操作已失效', 'AbortError');
  }

  type CommandTicket = { operation: CommandOperation; key: string };

  // No message, file, response, session ID or token goes into tab storage.
  function storageKey(branch: string, draft?: string) {
    const view = useAuthStore(pinia).view;
    const library = useProjectStore(pinia).libraryId;
    if (view?.state !== 'authenticated' || !library) return;
    if (target)
      return (
        'curio.remote.command.v1.' +
        JSON.stringify([...target.namespace, view.user.id, library, branch, draft])
      );
    return 'curio.command.' + JSON.stringify([view.user.id, library, branch, draft]);
  }

  function pendingCommand(branch: string, draft?: string): CommandTicket | undefined {
    const slot = storageKey(branch, draft);
    if (!slot) return;
    try {
      const item = JSON.parse(sessionStorage.getItem(slot) ?? 'null');
      if (!item || typeof item.key !== 'string') return;
      const { operation, key } = item;
      if (
        draft ? operation !== 'children' : !['questions', 'regenerate', 'retry'].includes(operation)
      )
        return;
      const prefix =
        operation === 'children' ? 'child' : operation === 'questions' ? 'question' : operation;
      if (key.startsWith(prefix + '_') && /^[a-z]+_[a-f0-9-]{36}$/.test(key))
        return { operation, key };
    } catch {
      /* Tab storage may be unavailable. */
    }
  }

  // Child drafts vanish before the final poll may reach the browser. Retain
  // the ticket during preparation so a reload can locate the new branch.
  function trackCommand(ticket: CommandTicket, branch: string, draft?: string) {
    const slot = storageKey(branch, draft);
    const value = JSON.stringify({ operation: ticket.operation, key: ticket.key });
    try {
      if (slot) sessionStorage.setItem(slot, value);
    } catch {
      /* In-memory recovery still works. */
    }
    return () => {
      try {
        if (slot && sessionStorage.getItem(slot) === value) sessionStorage.removeItem(slot);
      } catch {
        /* A subsequent read can safely recover the same receipt. */
      }
    };
  }

  function id(value: unknown) {
    return typeof value === 'string' && value.length > 0;
  }

  function valid(receipt: CommandReceipt, branch: string, operation: CommandOperation) {
    if (!receipt || typeof receipt !== 'object') return false;
    if (operation === 'children')
      return 'request_id' in receipt && id(receipt.request_id) && receipt.status === 'preparing';
    return (
      'run_id' in receipt &&
      receipt.branch_id === branch &&
      id(receipt.run_id) &&
      id(receipt.answer_version_id) &&
      (operation !== 'questions' ||
        ('question_message_id' in receipt &&
          id(receipt.question_message_id) &&
          id(receipt.question_version_id)))
    );
  }

  interface Submission<T> extends CommandTicket {
    branch: string;
    draft?: string;
    current: () => boolean;
    submit?: () => Promise<T>;
    canReplay?: () => boolean;
  }

  // Only the original in-memory closure can submit. Without it (reload), resolve
  // the key under the admission lock, never reconstruct a request from a draft.
  async function recoverSubmission<T extends CommandReceipt>(command: Submission<T>): Promise<T> {
    const { branch, operation, key, draft, submit } = command;
    const api = getApiClient(pinia);
    const projects = useProjectStore(pinia);
    const library = projects.libraryId;
    const device = useDevicePreferences(pinia);
    const current = () => device.live() && projects.libraryId === library && command.current();
    const forget = trackCommand(command, branch, draft);
    const started = Date.now();
    let rejection: ApiError | undefined;
    const canReplay = () => {
      const age = Date.now() - started;
      return (
        submit && !rejection && age >= 0 && age < recoveryWindow && (command.canReplay?.() ?? true)
      );
    };
    try {
      if (submit && current()) {
        try {
          const result = await submit();
          if (valid(result, branch, operation)) return result;
        } catch (error) {
          if (!uncertainResponse(error)) throw error;
          // The transport conservatively marks every 5xx ambiguous. Preserve
          // a specific application rejection and verify it without resending.
          if (
            error instanceof ApiError &&
            error.status >= 500 &&
            error.code !== 'UNKNOWN_ERROR' &&
            !interruptedRead(error)
          )
            rejection = error;
        }
      }
      let replayed = false;
      while (current()) {
        const close = replayed || !canReplay();
        const result = await readForCommand(async () => {
          const response = await api.resolveReceipt(branch, operation, key, close);
          if (
            response?.status === 'closed' ||
            (!close && response?.status === 'missing') ||
            (response?.status === 'accepted' && valid(response.receipt, branch, operation))
          )
            return response;
          throw new Error('无效的请求回执');
        }, current);
        if (!current()) break;
        if (result.status === 'accepted') return result.receipt as T;
        if (result.status === 'closed') {
          throw (
            rejection ??
            new ApiError(409, {
              code: 'OPERATION_CLOSED',
              message: '本次请求未发出，原内容已保留。',
              retryable: false,
            })
          );
        }
        // The read may itself have waited for connectivity beyond the deadline.
        if (!submit || !canReplay()) continue;
        replayed = true;
        try {
          const receipt = await submit();
          if (valid(receipt, branch, operation)) return receipt;
        } catch (error) {
          // A rejected second POST does not rule out a late first POST.
          if (error instanceof ApiError && !uncertainResponse(error)) rejection = error;
        }
      }
      throw new DOMException('操作已失效', 'AbortError');
    } finally {
      forget();
    }
  }

  // Stop already has a durable target. A lost response only permits another
  // cancellation after reading that exact target and seeing it still running.
  async function recoverStop<T>(
    cancel: () => Promise<T>,
    read: () => Promise<T>,
    running: (snapshot: T) => boolean,
    current: () => boolean,
  ): Promise<T> {
    const start = Date.now();
    const device = useDevicePreferences(pinia);
    const projects = useProjectStore(pinia);
    const library = projects.libraryId;
    const live = () => device.live() && projects.libraryId === library && current();
    for (let attempt = 0; ; attempt++) {
      try {
        return await cancel();
      } catch (error) {
        if (!live() || !uncertainResponse(error)) throw error;
        const latest = await readForCommand(read, live);
        const age = Date.now() - start;
        if (!live() || attempt || age < 0 || age >= recoveryWindow || !running(latest))
          return latest;
      }
    }
  }
  return {
    wakeCommandReads,
    readForCommand,
    pendingCommand,
    trackCommand,
    recoverSubmission,
    recoverStop,
  };
}
