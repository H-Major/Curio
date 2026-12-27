import { watch } from 'vue';
import { hasPendingWork } from '@/composables/useLauncherUpdates';
import { useProjectStore, useRunStore, useSettingsStore } from '@/stores';
import type { useAuthStore } from '@/stores/auth';
import { writes } from './developmentWrites';

type Auth = ReturnType<typeof useAuthStore>;
interface Hot {
  on(event: 'vite:beforeFullReload' | 'vite:ws:disconnect', guard: () => Promise<void>): void;
  dispose(cleanup: () => void): void;
}

async function revalidate(auth: Auth) {
  // The launcher probe stays local. Public pages check the real same-origin
  // session, including the tunnel's outer authentication, after a restart.
  if (auth.view?.entry === 'local') {
    const probe = await fetch('/api/v1/health/ready', {
      cache: 'no-store',
      credentials: 'omit',
      mode: 'same-origin',
      redirect: 'error',
      signal: AbortSignal.timeout(5000),
    });
    if (probe.status !== 204) return false;
  }
  await auth.check();
  if (!auth.view || auth.masked || auth.failed) return false;
  if (auth.view.state === 'authenticated') {
    // A fresh GET, independent of subscription recovery. refresh() also revokes
    // this entire workspace if library_id changed while the backend was down.
    const projects = useProjectStore();
    projects.restartReads();
    await projects.refresh();
  }
  return true;
}

function reloadGuard(auth: Auth) {
  let composing = false;
  let waiting: Promise<void> | undefined;
  const edited = new WeakSet<HTMLInputElement | HTMLTextAreaElement>();
  const events = new AbortController();
  const options = { signal: events.signal, capture: true };
  document.addEventListener('compositionstart', () => (composing = true), options);
  document.addEventListener('compositionend', () => (composing = false), options);
  document.addEventListener('focusout', () => (composing = false), options);
  document.addEventListener(
    'input',
    ({ target }) => {
      if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement)
        edited.add(target);
    },
    options,
  );

  function busy() {
    for (const field of document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
      'input,textarea',
    )) {
      if (
        edited.has(field) &&
        field.value &&
        (field === document.activeElement || field instanceof HTMLInputElement)
      )
        return true;
    }
    if (composing || document.querySelector('[aria-modal="true"]')) return true;
    if (auth.view?.state !== 'authenticated') return false;
    const runs = useRunStore();
    return (
      hasPendingWork() ||
      useSettingsStore().isSavingSettings ||
      runs.syncingBranches.size > 0 ||
      Object.keys(runs.syncFailures).length > 0
    );
  }

  async function wait() {
    const notice = document.createElement('p');
    notice.className =
      'pointer-events-none fixed inset-x-0 bottom-2 z-[120] mx-auto w-fit max-w-[90%] rounded bg-[var(--bg-surface)] px-3 py-2 text-xs shadow';
    notice.setAttribute('role', 'status');
    let verified = false;
    while (!events.signal.aborted) {
      if (document.hidden || navigator.onLine === false) verified = false;
      else if (
        !writes().pending &&
        !auth.logoutPending &&
        !auth.client.changingDevice &&
        !composing
      ) {
        try {
          if (!verified || auth.failed) verified = await revalidate(auth);
          if (
            verified &&
            !auth.masked &&
            !document.hidden &&
            !writes().pending &&
            !writes().uncertain &&
            !busy()
          ) {
            notice.remove();
            return;
          }
        } catch {
          verified = false;
        }
      }
      if (writes().uncertain && !notice.isConnected) {
        notice.textContent = '有操作结果尚未确认。请核对后手动刷新开发页面。';
        document.body.append(notice);
      }
      await new Promise((resolve) => setTimeout(resolve, verified ? 500 : 1000));
    }
    notice.remove();
  }

  const guard = () => (waiting ??= wait().finally(() => (waiting = undefined)));
  return { guard, dispose: () => events.abort() };
}

/** Vite 6.4 awaits these callbacks before calling location.reload(). */
export function protectReload(hot: Hot, auth: Auth) {
  const { guard, dispose } = reloadGuard(auth);
  hot.on('vite:beforeFullReload', guard);
  hot.on('vite:ws:disconnect', guard);
  hot.dispose(dispose);
}

// Public development pages load built chunks. Only a completed build, never
// a source edit or a temporary disconnect, is a reason to replace the page.
export function watchPublicBuilds(auth: Auth) {
  const version = document.querySelector<HTMLMetaElement>('meta[name="curio-bundle"]')?.content;
  if (!version || location.protocol !== 'https:') return;
  watch(
    () => auth.view?.state === 'authenticated' && auth.view.entry === 'public',
    (active, _, cleanup) => {
      if (!active) return;
      const { guard, dispose } = reloadGuard(auth);
      let socket: WebSocket | undefined;
      let retry: number | undefined;
      let delay = 1000;
      let stopped = false;
      let updating = false;
      function connect() {
        if (stopped || updating) return;
        const ws = new WebSocket('wss://' + location.host + '/__dev/hmr', 'vite-hmr');
        socket = ws;
        ws.onclose = () => {
          if (stopped || updating) return;
          retry = window.setTimeout(connect, delay);
          delay = Math.min(delay * 2, 30000);
        };
        ws.onmessage = async ({ data }) => {
          if (stopped || updating || typeof data !== 'string' || !/^[a-f0-9]{64}$/.test(data))
            return;
          delay = 1000;
          if (version === data || history.state?.curioReload === data) return;
          updating = true;
          await guard();
          if (stopped) return;
          history.replaceState({ ...history.state, curioReload: data }, '');
          location.reload();
        };
      }
      cleanup(() => {
        stopped = true;
        clearTimeout(retry);
        socket?.close();
        dispose();
      });
      connect();
    },
    { immediate: true },
  );
}
