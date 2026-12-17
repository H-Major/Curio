import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref } from 'vue';
import { ApiError } from '@/api/errors';
import { manageCodex, useSettingsStore } from '@/stores/settings';
import type { CodexCommand, CodexComponent, CodexState } from '@/types/codex';
import { localClient } from './useConnectionSettings';

export function useCodexConnection() {
  const settings = useSettingsStore();
  const local = localClient();
  const state = ref<CodexState>();
  const programInput = ref('');
  const adapterInput = ref('');
  const busy = ref(false);
  const detecting = ref(false);
  const error = ref('');
  const unavailable = ref(false);
  const installing = computed(() => {
    const stage = state.value?.installation.stage;
    return !!stage && !['idle', 'cancelled', 'completed', 'failed'].includes(stage);
  });
  const disabled = computed(
    () =>
      busy.value ||
      settings.isCheckingConnection ||
      settings.loginPending ||
      settings.signingOut ||
      settings.reusingHostLogin,
  );
  let active = false;
  let sequence = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function draft(item?: CodexComponent) {
    return item?.manual_path || item?.pending_path || '';
  }

  function accept(next: CodexState, command: CodexCommand) {
    const previous = state.value;
    if (
      !previous ||
      programInput.value === draft(previous.program) ||
      command.action === 'select' ||
      (command.action === 'program' && 'codex_path' in command.data)
    ) {
      programInput.value = draft(next.program);
    }
    if (
      !previous ||
      adapterInput.value === draft(previous.adapter) ||
      (command.action === 'program' && 'acp_adapter_path' in command.data)
    ) {
      adapterInput.value = draft(next.adapter);
    }
    state.value = next;
  }

  function schedule() {
    clearTimeout(timer);
    if (!active || !local || settings.activeHarnessId !== 'codex') return;
    // Other tabs can start a task. An open page polls the read-only snapshot,
    // without triggering discovery, authorization or a new download.
    timer = setTimeout(() => void run({ action: 'status' }, true), installing.value ? 350 : 5000);
  }

  async function run(command: CodexCommand | { action: 'check' }, quiet = false) {
    if (!active || busy.value || !local || settings.activeHarnessId !== 'codex') return;
    clearTimeout(timer);
    const ticket = ++sequence;
    if (!quiet) {
      busy.value = true;
      detecting.value = ['check', 'program', 'select'].includes(command.action);
      error.value = '';
    }
    try {
      if (command.action === 'check') await settings.recheckConnection();
      const request: CodexCommand = command.action === 'check' ? { action: 'status' } : command;
      const next = await manageCodex(request);
      if (ticket !== sequence) return;
      const wasInstalling = installing.value;
      const previousTask = state.value?.installation.task_id;
      unavailable.value = false;
      accept(next, request);
      if (
        request.action === 'program' ||
        request.action === 'select' ||
        (!installing.value &&
          (wasInstalling ||
            (next.installation.task_id && previousTask !== next.installation.task_id)))
      ) {
        await settings.refreshCapabilities();
      }
    } catch (err) {
      if (ticket !== sequence) return;
      if (quiet) unavailable.value = true;
      else error.value = err instanceof Error ? err.message : '程序检测失败，请重试。';
      if (err instanceof ApiError && err.status === 409) {
        try {
          const fresh = await manageCodex({ action: 'status' });
          if (ticket === sequence) accept(fresh, { action: 'status' });
        } catch {
          unavailable.value = true;
        }
      }
    } finally {
      if (ticket === sequence) {
        busy.value = false;
        detecting.value = false;
        schedule();
      }
    }
  }

  function activate() {
    if (active) return;
    active = true;
    void run({ action: 'status' });
  }

  function deactivate() {
    active = false;
    clearTimeout(timer);
    sequence++;
    busy.value = false;
    detecting.value = false;
  }

  onMounted(activate);
  onActivated(activate);
  onDeactivated(deactivate);
  onBeforeUnmount(deactivate);
  return {
    settings,
    state,
    local,
    programInput,
    adapterInput,
    disabled,
    versionBusy: busy,
    detecting,
    installing,
    run,
    error,
    unavailable,
  };
}
