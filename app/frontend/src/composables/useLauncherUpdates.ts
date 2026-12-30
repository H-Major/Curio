import {getActivePinia} from 'pinia';
import { onBeforeUnmount, onMounted } from 'vue';
import { useBranchStore, useRunStore } from '@/stores';

// Closing a client cannot cancel a run already accepted by the service.
export function hasLocalWork(pinia = getActivePinia()) {
  const branches = useBranchStore(pinia);
  return Boolean(
    document.querySelector('[data-voice-active]') ||
    Object.values(branches.homeDrafts).some((draft) => draft.text) ||
    Object.values(branches.sessions).some((s) => s.text || s.composing || s.append || s.action) ||
    Object.keys(branches.commands).length ||
    branches.hasPendingChildWork() ||
    Object.values(branches.questionDraftsByBranch).some(
      (draft) =>
        draft.hasUnsyncedText ||
        draft.hasUnsyncedFocus ||
        draft.syncError ||
        draft.conflict !== undefined ||
        draft.uploads.some((u) => u.hasLocalFile && u.state !== 'ready'),
    ),
  );
}

export function hasPendingWork(pinia = getActivePinia()) {
  const branches = useBranchStore(pinia);
  const runs = useRunStore(pinia);
  return Boolean(
    hasLocalWork(pinia) ||
    branches.activeSession ||
    Object.keys(runs.stopping).length ||
    [branches.currentBranchId, branches.secondaryBranchId].some(
      (id) => id && runs.activeRunIdByBranch[id],
    ),
  );
}

export function subscribeToBuilds(version: string, busy: () => boolean, reload: () => void) {
  let stream: EventSource | undefined;
  let timer: number | undefined;
  let composing = false;
  let editing: HTMLInputElement | HTMLTextAreaElement | null = null;

  function disconnect() {
    clearTimeout(timer);
    stream?.close();
    stream = undefined;
  }

  function check(target: string) {
    if (!stream || document.hidden || navigator.onLine === false) return;
    if (
      composing ||
      (editing && editing === document.activeElement && editing.value) ||
      document.querySelector('[aria-modal="true"]') ||
      busy()
    ) {
      timer = window.setTimeout(() => check(target), 500);
      return;
    }
    // A stale reverse-proxy response must not cause a reload loop. Keep only
    // the attempted output digest on this history entry, never draft data.
    if (history.state?.curioReload === target) return;
    history.replaceState({ ...history.state, curioReload: target }, '');
    disconnect();
    reload();
  }

  function connect() {
    if (document.hidden || navigator.onLine === false) return disconnect();
    if (stream || document.readyState !== 'complete') return;
    clearTimeout(timer);
    const source = new EventSource('/__curio/updates');
    stream = source;
    source.onmessage = ({ data }) => {
      if (source !== stream || !/^[a-f0-9]{64}$/.test(data)) return;
      clearTimeout(timer);
      if (data !== version) timer = window.setTimeout(() => check(data), 350);
    };
    source.onerror = () => {
      if (source !== stream) return;
      clearTimeout(timer);
      // Native EventSource retries temporary failures. Some proxies return
      // non-stream responses during downtime, which close it permanently.
      if (source.readyState === EventSource.CLOSED) {
        disconnect();
        timer = window.setTimeout(connect, 30_000);
      }
    };
  }

  const events = new AbortController();
  const options = { signal: events.signal };
  // A restored draft can receive autofocus without any user interaction.
  document.addEventListener(
    'input',
    ({ target }) => {
      if (target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement)
        editing = target;
    },
    options,
  );
  document.addEventListener('compositionstart', () => (composing = true), options);
  document.addEventListener('compositionend', () => (composing = false), options);
  document.addEventListener(
    'focusout',
    () => {
      composing = false;
      editing = null;
    },
    options,
  );
  document.addEventListener('visibilitychange', connect, options);
  window.addEventListener('load', connect, options);
  window.addEventListener('pageshow', connect, options);
  window.addEventListener('pagehide', disconnect, options);
  window.addEventListener('offline', disconnect, options);
  window.addEventListener('online', connect, options);
  connect();
  return () => {
    events.abort();
    disconnect();
  };
}

export function useLauncherUpdates(busy: () => boolean) {
  let dispose: (() => void) | undefined;
  onMounted(() => {
    const version = document.querySelector<HTMLMetaElement>(
      'meta[name="curio-bundle"]',
    )?.content;
    if (!version || !window.EventSource) return;
    dispose = subscribeToBuilds(
      version,
      () => busy() || hasPendingWork(),
      () => location.reload(),
    );
  });
  onBeforeUnmount(() => dispose?.());
}
