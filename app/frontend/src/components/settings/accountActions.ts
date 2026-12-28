import { onMounted, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue';
import { authFailure, authMessage } from '@/lib/authForms';
import { interruptedRead, readRecovery } from '@/lib/readRecovery';
import { pushToast } from '@/lib/toast';
import { useAuthStore } from '@/stores/auth';
import type { Page } from '@/types/auth';

interface Operation {
  reloadAfterSubmit?: boolean;
  successMessage?: string;
  failureMessage?: (error: unknown) => string | undefined;
  submit: () => Promise<unknown>;
}

interface Intent extends Operation {
  title: string;
  target: string;
  description: string;
  danger?: boolean;
  cancel?: () => void;
}

const failure = (error: unknown) => authMessage(error, '操作未完成，请刷新后重试。');

/** One panel owns its pending confirmation. Leaving it cannot confirm a stale operation. */
export function useAccountActions(load: () => Promise<void>, hasSnapshot = false) {
  const auth = useAuthStore();
  const session = auth.view?.state === 'authenticated' ? auth.view.session.id : null;
  let disposed = false;
  const live = () =>
    !disposed &&
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.session.id === session;
  const busy = ref(false);
  const ready = ref(hasSnapshot);
  const message = ref('');
  const pending = shallowRef<Intent>();
  let resume = false;
  const recovery = readRecovery(() => {
    if (live() && !busy.value && !pending.value) void read();
  });

  function cancel() {
    pending.value?.cancel?.();
    pending.value = undefined;
  }
  onScopeDispose(() => {
    disposed = true;
    recovery.reset();
    cancel();
  });

  async function read(operation = load) {
    busy.value = true;
    if (auth.masked) {
      resume = true;
      busy.value = false;
      return;
    }
    try {
      await operation();
      if (!live()) return;
      recovery.reset();
      ready.value = true;
    } catch (err) {
      if (!live()) return;
      if (auth.masked || interruptedRead(err)) {
        if (auth.masked) resume = true;
        else recovery.schedule();
        return;
      }
      ready.value = false;
      message.value = [message.value, '读取失败。', failure(err)].join(' ');
    } finally {
      busy.value = false;
    }
  }
  async function reload(operation = load) {
    if (busy.value || pending.value || !live()) return;
    message.value = '';
    await read(operation);
  }
  onMounted(() => reload());
  // An unknown network result hides the workspace. Re-read only after
  // the account has been verified again. Never resume the write itself.
  watch([() => auth.masked, busy], ([masked, working]) => {
    if (resume && !masked && !working && live()) {
      resume = false;
      void read();
    }
  });

  function canStart() {
    return live() && !auth.masked && ready.value && !busy.value && !pending.value;
  }
  async function ask(action: Intent) {
    if (!canStart()) return;
    message.value = '';
    pending.value = action;
  }
  async function run(submit: Intent['submit']) {
    if (!canStart()) return;
    message.value = '';
    await execute({ submit });
  }
  async function confirm() {
    const action = pending.value;
    if (!action || busy.value || !live() || auth.masked) return;
    await execute(action);
  }
  async function execute(action: Operation) {
    busy.value = true;
    try {
      await action.submit();
      pending.value = undefined;
      if (live() && action.reloadAfterSubmit !== false) await read();
      if (live() && ready.value && action.successMessage)
        pushToast(action.successMessage, { variant: 'success' });
    } catch (err) {
      cancel();
      if (!live()) return;
      const issue = authFailure(err);
      message.value =
        action.failureMessage?.(err) ??
        (issue.uncertain ? '网络异常，暂不确定操作是否成功，请刷新页面查看。' : failure(err));
      if (issue.reload) await read();
    } finally {
      busy.value = false;
    }
  }
  return reactive({ pending, busy, ready, message, reload, run, ask, cancel, confirm });
}

export type AccountActions = ReturnType<typeof useAccountActions>;

/** The server cursor is opaque. Refresh after mutations starts from a clean first page. */
export function useRecords<T>(list: (options: { cursor: string | null }) => Promise<Page<T>>) {
  const page = shallowRef<Page<T>>({ items: [], next_cursor: null });
  async function first() {
    page.value = await list({ cursor: null });
  }
  async function more() {
    if (!page.value.next_cursor) return;
    const next = await list({ cursor: page.value.next_cursor });
    page.value = { items: [...page.value.items, ...next.items], next_cursor: next.next_cursor };
  }
  return { page, first, more };
}
