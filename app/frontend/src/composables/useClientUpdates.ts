import { getActivePinia } from 'pinia';
import {
  computed,
  nextTick,
  onScopeDispose,
  provide,
  ref,
  shallowRef,
  watch,
  type InjectionKey,
} from 'vue';
import { ApiError } from '@/api/errors';
import { getWsClient } from '@/api/transport';
import { useAuthStore } from '@/stores/auth';
import { useBranchStore, useSettingsStore } from '@/stores';
import { hasPendingWork } from './useLauncherUpdates';
import { writes } from '@/lib/developmentWrites';
import { generateUuid } from '@/lib/utils';
import { pushToast } from '@/lib/toast';

interface Problem {
  code: string;
  message: string;
  details?: { required_bytes?: number; branch_id?: string };
}
interface Candidate {
  candidate_id: string;
  version: string;
  release_url: string;
  upgrade_notes: string;
  size_bytes: number;
  format: string;
}
interface Consent {
  candidate_id: string;
  confirmation_id: string;
  expires_at: string;
}
interface Operation {
  operation_id: string;
  status: string;
  to_version: string;
  error: Problem | null;
}
type Phase =
  | 'idle'
  | 'available'
  | 'paused'
  | 'downloading'
  | 'ready'
  | 'preparing'
  | 'installing'
  | 'starting'
  | 'rolling_back'
  | 'awaiting_reboot'
  | 'repair_required';
interface Snapshot {
  revision: number;
  settings_revision: number;
  phase: Phase;
  checking: boolean;
  auto_download: boolean;
  auto_install: boolean;
  current_version: string;
  candidate: Candidate | null;
  actions: string[];
  download: {
    source: 'manual' | 'auto';
    received_bytes: number;
    wait_reason: string | null;
  } | null;
  last_checked_at: string | null;
  check_result: 'unknown' | 'current' | 'available' | 'missing_asset';
  error: Problem | null;
  check_error: Problem | null;
  operation: Operation | null;
}

export const updatesKey: InjectionKey<ReturnType<typeof provideClientUpdates>> =
  Symbol('clientUpdates');

export function provideClientUpdates(hasEditorWork: () => boolean) {
  const pinia = getActivePinia();
  const auth = useAuthStore(pinia);
  const ws = getWsClient(pinia);
  const identity = computed(() => {
    const view = auth.view;
    return view?.state === 'authenticated' &&
      view.entry === 'local' &&
      view.permissions.includes('host.update') &&
      !auth.masked
      ? view.session.id
      : '';
  });
  const state = shallowRef<Snapshot>();
  const notice = ref(false);
  const promptActive = ref(false);
  const upgradeActive = ref(false);
  const foreground = ref(!document.hidden);
  const visiblePrompt = computed(() => promptActive.value && foreground.value);
  const countdown = ref(0);
  const automatic = shallowRef<Consent>();
  const consent = ref<Consent>();
  const pending = ref('');
  const restart = ref('');
  const warning = ref('');
  const claiming = ref(false);
  let epoch = 0;
  let disconnected = false;
  let expiry: number | undefined;
  let fallback: number | undefined;
  let lastFailure = '';
  const target = computed(() => state.value?.candidate);
  const downloading = computed(
    () => pending.value === '/download' || state.value?.phase === 'downloading',
  );
  const percent = computed(() =>
    Math.min(
      100,
      Math.floor(
        (100 * (state.value?.download?.received_bytes ?? 0)) / (target.value?.size_bytes || 1),
      ),
    ),
  );
  const label = computed(() => {
    if (pending.value === '/prepare') return '正在检查安装条件…';
    if (downloading.value) return '正在下载更新';
    switch (state.value?.phase) {
      case 'available':
        return '立即下载';
      case 'paused':
        return '继续下载';
      case 'ready':
        return '安装更新';
      default:
        return '';
    }
  });
  function updateMessage(issue: Problem | ApiError) {
    const id = issue.details?.branch_id;
    if (issue.code !== 'UPDATE_BUSY' || typeof id !== 'string') return issue.message;
    const title = useBranchStore(pinia).branchesById[id]?.title;
    return title ? `「${title}」${issue.message}` : issue.message;
  }

  function apply(data: Snapshot, turn: number) {
    if (turn !== epoch || !identity.value || data.revision < (state.value?.revision ?? 0)) return;
    if (target.value?.candidate_id !== data.candidate?.candidate_id || data.phase !== 'ready') {
      consent.value = undefined;
      notice.value = false;
    }
    state.value = data;
    if (data.operation?.error && data.operation.operation_id !== lastFailure) {
      lastFailure = data.operation.operation_id;
      if (data.error) pushToast(updateMessage(data.error), { variant: 'warning' });
    }
    clearTimeout(fallback);
    if (data.checking || ['preparing', 'downloading'].includes(data.phase))
      fallback = window.setTimeout(refresh, 2500);
    if (data.actions.includes('claim_notice')) void claim();
  }

  async function refresh(automatic = false) {
    if (!identity.value) return;
    const turn = epoch;
    try {
      const data = automatic
        ? await auth.client.clientUpdate<Snapshot>('/check', { automatic: true })
        : await auth.client.clientUpdate<Snapshot>();
      apply(data, turn);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404 && turn === epoch) state.value = undefined;
    }
  }

  watch(visiblePrompt, (visible) => {
    if (visible && state.value?.actions.includes('claim_notice')) void claim();
  });

  async function claim() {
    if (!target.value || !visiblePrompt.value || claiming.value || notice.value || consent.value)
      return;
    const { candidate_id } = target.value;
    const turn = epoch;
    claiming.value = true;
    try {
      const { lease_id, expires_at } = await auth.client.clientUpdate<{
        lease_id: string | null;
        expires_at: string;
      }>('/notice', { action: 'claim', candidate_id });
      if (!lease_id || turn !== epoch || Date.parse(expires_at) <= Date.now()) return;
      const visible =
        visiblePrompt.value &&
        target.value?.candidate_id === candidate_id &&
        state.value?.phase === 'ready' &&
        !consent.value;
      notice.value = visible;
      await nextTick();
      await auth.client.clientUpdate('/notice', {
        action: visible ? 'shown' : 'release',
        candidate_id,
        lease_id,
      });
    } catch {
      // Never arm a countdown without a successful one-time receipt.
      if (turn === epoch) notice.value = false;
    } finally {
      claiming.value = false;
    }
  }

  async function act(path: string, body: object) {
    if (!identity.value || pending.value) return;
    const turn = epoch;
    pending.value = path || 'settings';
    warning.value = '';
    try {
      if (path === '/prepare') {
        const value = await auth.client.clientUpdate<Consent>(path, body);
        if (turn === epoch && value.candidate_id === target.value?.candidate_id) {
          consent.value = value;
          notice.value = false;
          clearTimeout(expiry);
          expiry = window.setTimeout(
            () => {
              consent.value = undefined;
            },
            Math.max(0, Date.parse(value.expires_at) - Date.now()),
          );
        }
      } else if (path === '/install') {
        const key = generateUuid();
        consent.value = undefined;
        try {
          await auth.client.clientUpdate<Operation>(path, body, key);
        } catch (error) {
          if (error instanceof ApiError && !error.ambiguous) throw error;
          await auth.client.clientUpdate<Operation>('/operations/' + key);
        }
        await refresh();
      } else {
        apply(await auth.client.clientUpdate<Snapshot>(path, body), turn);
      }
    } catch (error) {
      if (turn !== epoch) return;
      const installing = path === '/prepare' || path === '/install';
      if (!(installing && error instanceof ApiError && error.code === 'STATE_CONFLICT')) {
        warning.value = error instanceof ApiError ? updateMessage(error) : '操作未完成，请稍后重试。';
        if (installing || path === '/download') pushToast(warning.value, { variant: 'warning' });
      }
      await refresh();
    } finally {
      if (turn === epoch) pending.value = '';
    }
  }

  function primary() {
    if (!target.value || !label.value || downloading.value) return;
    void act(state.value?.phase === 'ready' ? '/prepare' : '/download', {
      candidate_id: target.value.candidate_id,
    });
  }
  function cancel() {
    const current = consent.value;
    consent.value = undefined;
    if (current) void act('/prepare/cancel', { confirmation_id: current.confirmation_id });
  }
  function confirm() {
    const current = consent.value ?? automatic.value;
    if (!current || pending.value) return;
    notice.value = false;
    void act('/install', {
      confirmation_id: current.confirmation_id,
      candidate_id: current.candidate_id,
    });
  }

  function safeToRestart() {
    return (
      !hasEditorWork() &&
      !hasPendingWork(pinia) &&
      !writes().pending &&
      !writes().uncertain &&
      !useSettingsStore(pinia).isSavingSettings &&
      !document.querySelector(
        'input[type=password]:not(:placeholder-shown):focus,[data-voice-active]',
      )
    );
  }

  // Only the visible window that received the one-time notice may count down.
  const autoTarget = computed(() => {
    const snapshot = state.value;
    return notice.value &&
      !upgradeActive.value &&
      !claiming.value &&
      visiblePrompt.value &&
      !pending.value &&
      !consent.value &&
      snapshot?.auto_install &&
      snapshot.phase === 'ready' &&
      !snapshot.checking &&
      snapshot.actions.includes('prepare')
      ? snapshot.candidate?.candidate_id
      : undefined;
  });
  watch(autoTarget, (candidate_id, _, onCleanup) => {
    if (!candidate_id) return;
    let stopped = false;
    let timer: number | undefined;
    onCleanup(() => {
      stopped = true;
      clearTimeout(timer);
      automatic.value = undefined;
      countdown.value = 0;
    });

    async function prepare() {
      if (!safeToRestart()) {
        timer = window.setTimeout(prepare, 1000);
        return;
      }
      try {
        const value = await auth.client.clientUpdate<Consent>('/prepare', {
          candidate_id,
          automatic: true,
        });
        if (stopped || candidate_id !== value.candidate_id) return;
        automatic.value = value;
        countdown.value = 15;
        timer = window.setTimeout(tick, 1000);
      } catch (error) {
        if (stopped) return;
        if (error instanceof ApiError && error.code === 'UPDATE_BUSY') {
          timer = window.setTimeout(prepare, 10_000);
        } else {
          // Keep the manual installation entry. Never replay an uncertain install.
          notice.value = false;
          void refresh();
        }
      }
    }
    function tick() {
      if (stopped || !automatic.value) return;
      if (!safeToRestart()) {
        automatic.value = undefined;
        countdown.value = 0;
        timer = window.setTimeout(prepare, 1000);
        return;
      }
      if (document.hidden || Date.parse(automatic.value.expires_at) <= Date.now()) {
        notice.value = false;
        return;
      }
      if (countdown.value === 1) confirm();
      else {
        countdown.value--;
        timer = window.setTimeout(tick, 1000);
      }
    }
    void prepare();
  });

  async function protect(id: string, until: string) {
    const branches = useBranchStore(pinia);
    const dirty = Object.entries(branches.questionDraftsByBranch).filter(
      ([, draft]) =>
        draft.conflict === undefined &&
        !draft.syncError &&
        (draft.hasUnsyncedText || draft.hasUnsyncedFocus),
    );
    await Promise.allSettled(dirty.map(([branch]) => branches.flushQuestionDraftSync(branch)));
    await nextTick();
    const safe = safeToRestart();
    if (Date.now() >= Date.parse(until)) return;
    if (safe) restart.value = id;
    ws.acknowledgeRestart?.(id, safe);
  }
  const removeEvents = ws.onEvent((event) => {
    switch (event.type) {
      case 'client_update.capability_changed':
        if (!identity.value) void auth.check();
        else void refresh();
        break;
      case 'client_update.changed':
        if (event.revision > (state.value?.revision ?? -1)) void refresh();
        break;
      case 'service.restart_prepare':
        void protect(event.request_id, event.expires_at);
        break;
      case 'service.restart_cancelled':
        if (restart.value === event.request_id) restart.value = '';
        break;
    }
  });
  const removeState = ws.onStateChange((next) => {
    if (next !== 'connected') {
      disconnected = true;
      return;
    }
    if (disconnected && restart.value && !hasPendingWork(pinia) && !hasEditorWork()) {
      location.reload();
      return;
    }
    disconnected = false;
    void refresh();
  });
  function reset() {
    epoch++;
    state.value = undefined;
    consent.value = undefined;
    warning.value = pending.value = '';
    notice.value = false;
    clearTimeout(expiry);
    clearTimeout(fallback);
  }
  function checkAutomatically() {
    return refresh(true);
  }
  function visible() {
    foreground.value = !document.hidden;
    if (!document.hidden) void checkAutomatically();
  }
  watch(
    identity,
    () => {
      reset();
      document.removeEventListener('visibilitychange', visible);
      document.removeEventListener('curio-activate', checkAutomatically);
      if (identity.value) {
        foreground.value = !document.hidden;
        document.addEventListener('visibilitychange', visible);
        document.addEventListener('curio-activate', checkAutomatically);
        void checkAutomatically();
      }
    },
    { immediate: true },
  );
  onScopeDispose(() => {
    reset();
    document.removeEventListener('visibilitychange', visible);
    document.removeEventListener('curio-activate', checkAutomatically);
    removeEvents();
    removeState();
  });
  const actions = {
    enabled: computed(() => !!identity.value),
    state,
    target,
    notice,
    promptActive,
    upgradeActive,
    countdown,
    consent,
    warning,
    pending,
    restart,
    percent,
    label,
    downloading,
    primary,
    confirm,
    cancel,
    checkAutomatically,
    check: () => act('/check', {}),
    toggle: (on: boolean) =>
      act('', { auto_download: on, settings_revision: state.value?.settings_revision }),
    toggleInstall: (on: boolean) =>
      act('', { auto_install: on, settings_revision: state.value?.settings_revision }),
  };
  provide(updatesKey, actions);
  return actions;
}
