import {
  computed,
  onBeforeMount,
  onMounted,
  onScopeDispose,
  reactive,
  ref,
  shallowRef,
  watch,
} from 'vue';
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

type Read = (current: () => boolean) => Promise<void>;

/** One panel owns its pending confirmation. Leaving it cannot confirm a stale operation. */
export function useAccountActions(
  load: Read,
  hasSnapshot = false,
  { backgroundReads = false, onOpen = load, invalidate = () => {} } = {},
) {
  const auth = useAuthStore();
  const session = auth.view?.state === 'authenticated' ? auth.view.session.id : null;
  let disposed = false;
  const live = () =>
    !disposed &&
    auth.view?.state === 'authenticated' &&
    auth.view.user.role === 'admin' &&
    auth.view.session.id === session;
  const foregroundBusy = ref(false);
  const backgroundReading = ref(false);
  const ready = ref(hasSnapshot);
  const busy = computed(() => foregroundBusy.value || (!ready.value && backgroundReading.value));
  let readRevision = 0;
  const message = ref('');
  const pending = shallowRef<Intent>();
  let resume = false;
  const recovery = readRecovery(() => {
    if (live() && !busy.value && !backgroundReading.value && !pending.value)
      void read(load, backgroundReads);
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

  async function read(operation: Read, background = false) {
    if (auth.masked) {
      resume = true;
      return false;
    }
    const revision = ++readRevision;
    const latest = () => revision === readRevision && live();
    const current = () => latest() && !auth.masked;
    backgroundReading.value = background;
    if (!background) foregroundBusy.value = true;
    try {
      await operation(current);
      if (!latest()) return false;
      if (!current()) {
        resume = true;
        return false;
      }
      recovery.reset();
      ready.value = true;
      return true;
    } catch (err) {
      if (!latest()) return false;
      if (auth.masked || interruptedRead(err)) {
        if (auth.masked) resume = true;
        else recovery.schedule();
        return false;
      }
      ready.value = false;
      message.value = [message.value, '读取失败。', failure(err)].join(' ');
      return false;
    } finally {
      if (revision === readRevision) {
        backgroundReading.value = false;
        if (!background) foregroundBusy.value = false;
      }
    }
  }
  async function reload(operation = load) {
    if (busy.value || pending.value || !live()) return;
    message.value = '';
    await read(operation);
  }
  async function sync(operation = load) {
    if (busy.value || backgroundReading.value || pending.value || !live()) return;
    await read(operation, true);
  }
  if (backgroundReads) onBeforeMount(() => sync(onOpen));
  else onMounted(() => reload(onOpen));
  // Re-read after identity verification. Never replay the write itself.
  watch(
    [() => auth.masked, busy, backgroundReading, pending],
    ([masked, working, reading, intent]) => {
      if (resume && !masked && !working && !reading && !intent && live()) {
        resume = false;
        void read(load, backgroundReads);
      }
    },
  );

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
    foregroundBusy.value = true;
    // A late background response must not replace the result of this action.
    invalidate();
    ++readRevision;
    backgroundReading.value = false;
    try {
      await action.submit();
      pending.value = undefined;
      if (!live()) return;
      const reloaded = action.reloadAfterSubmit === false ? ready.value : await read(load);
      if (reloaded && live() && !auth.masked && action.successMessage)
        pushToast(action.successMessage, { variant: 'success' });
    } catch (err) {
      cancel();
      if (!live()) return;
      const issue = authFailure(err);
      message.value =
        action.failureMessage?.(err) ??
        (issue.uncertain ? '网络异常，暂不确定操作是否成功，请刷新页面查看。' : failure(err));
      if (issue.reload) await read(load);
    } finally {
      foregroundBusy.value = false;
    }
  }
  return reactive({ pending, busy, ready, message, reload, sync, run, ask, cancel, confirm });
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
