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

/** Vite 6.4 awaits these callbacks before calling location.reload(). */
export function protectReload(hot: Hot, auth: Auth) {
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
      notice.textContent = writes().uncertain
        ? '有操作结果尚未确认。请核对后手动刷新开发页面。'
        : verified
          ? '开发页面已更新，等待输入、同步和当前操作结束后刷新。'
          : '开发页面暂缓刷新，正在等待服务和登录状态恢复。';
      if (!notice.isConnected) document.body.append(notice);
      await new Promise((resolve) => setTimeout(resolve, verified ? 500 : 1000));
    }
    notice.remove();
  }

  const guard = () => (waiting ??= wait().finally(() => (waiting = undefined)));
  hot.on('vite:beforeFullReload', guard);
  hot.on('vite:ws:disconnect', guard);
  hot.dispose(() => events.abort());
}
