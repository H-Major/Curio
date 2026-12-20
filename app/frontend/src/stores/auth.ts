import { defineStore } from 'pinia';
import { markRaw, ref, shallowRef } from 'vue';
import { IdentityClient, type Change } from '@/api/auth';
import { accessDenied, libraryChanged, revokeWorkspace } from '@/lib/workspaceAccess';
import type { SessionView } from '@/types/auth';

const channelName = 'curiotree.identity';
const activityEvents = ['pointerdown', 'click', 'keydown', 'input', 'submit', 'wheel'] as const;

function aborted(error: unknown) {
  return error instanceof DOMException && error.name === 'AbortError';
}

export const useAuthStore = defineStore('auth', () => {
  const view = shallowRef<SessionView | null>(null);
  const failed = ref(false);
  const masked = ref(true);
  const logoutPending = ref(false);
  let closed = false;
  let hidden = false;
  let foreground: Event | undefined;
  let exiting = false;
  let broadcast: (() => void) | undefined;
  let verification: Promise<void> | undefined;
  let generation = 0;

  function invalidate() {
    closed = true;
    generation++;
    masked.value = true;
    view.value = null;
    logoutPending.value = false;
  }

  function changed(next: SessionView | null, reason: Change) {
    if (closed) return;
    const previous = view.value;
    if (reason !== 'observe' && reason !== 'reauth') broadcast?.();
    if (previous?.state === 'authenticated') {
      if (
        !next ||
        next.state === 'anonymous' ||
        previous.session.id !== next.session.id ||
        previous.entry !== next.entry ||
        (next.state === 'authenticated' && next.user.id !== previous.user.id)
      ) {
        invalidate();
        revokeWorkspace(accessDenied);
        return;
      }
      // Keep the same private subtree mounted behind the mask while renewing.
      if (next.state === 'refresh_required') return;
    }
    view.value = next;
    if (reason === 'login') failed.value = false;
  }

  function unknown() {
    if (closed) return;
    generation++;
    masked.value = true;
    failed.value = true;
  }

  function ready() {
    return !closed && !masked.value && !hidden;
  }

  const client = markRaw(
    new IdentityClient(undefined, changed, {
      ready,
      canRenew: () => !hidden && !document.hidden && !closed && !exiting && !logoutPending.value,
      activity: () => ready() && Boolean(foreground?.eventPhase),
      unknown,
      renew: () => verify(true),
    }),
  );

  // All callers share the same verification. A foreground transition or
  // external login during an outstanding check requires a new observation
  // before uncovering any private content.
  function verify(renew = false): Promise<void> {
    if (verification) return verification;
    if (hidden || closed || exiting || logoutPending.value) return Promise.resolve();
    failed.value = false;
    masked.value = true;
    const current = generation;
    const pending = (async () => {
      try {
        await client.settled();
        if (current !== generation) return;
        const observed = await client.check();
        if (current !== generation || hidden) return;
        if (
          observed.state === 'refresh_required' ||
          (renew &&
            observed.state === 'authenticated' &&
            Date.parse(observed.session.access_expires_at) <= Date.now() + 120_000)
        ) {
          await client.refresh();
        }
        if (current === generation && !exiting && !hidden) masked.value = false;
      } catch {
        // A stale preflight can discard the very first refresh before a
        // private workspace exists. Keep a visible way to retry in that case.
        if (current === generation) unknown();
      }
    })().finally(() => {
      if (verification === pending) verification = undefined;
    });
    verification = pending;
    return pending;
  }

  function check() {
    return verify();
  }

  function recheck() {
    const current = ++generation;
    masked.value = true;
    const queued = verification;
    if (!queued) return void check();
    void queued.then(() => {
      if (current === generation) void check();
    });
  }

  async function logout() {
    if (exiting || closed) return;
    generation++;
    masked.value = true;
    exiting = true;
    failed.value = logoutPending.value = false;
    try {
      await client.settled();
      if (!closed) await client.logout();
    } catch {
      // No response is not a successful revocation. Wait for a deliberate
      // retry and use only the captured device, never another tab's new one.
      if (!closed) logoutPending.value = true;
    } finally {
      exiting = false;
    }
  }

  async function retryLogout() {
    if (logoutPending.value) await logout();
  }

  function start() {
    let channel: BroadcastChannel | undefined;
    let reset: ReturnType<typeof setTimeout> | undefined;
    hidden = document.hidden;
    const pageHidden = () => {
      generation++;
      hidden = true;
      foreground = undefined;
      masked.value = true;
    };
    const pageVisible = () => {
      if (document.hidden) return;
      hidden = false;
      recheck();
    };
    const visibility = () => (document.hidden ? pageHidden() : pageVisible());
    const shown = (event: PageTransitionEvent) => {
      if (event.persisted || hidden) pageVisible();
    };
    const offline = () => {
      if (view.value?.state === 'authenticated') unknown();
    };
    const online = () => {
      if (failed.value && !hidden) recheck();
    };
    const activity = (event: Event) => {
      if (!event.isTrusted || !ready()) return;
      foreground = event;
      clearTimeout(reset);
      reset = setTimeout(() => {
        foreground = undefined;
      }, 0);
      const current = view.value;
      if (
        !client.changingDevice &&
        current?.state === 'authenticated' &&
        Date.parse(current.session.access_expires_at) <= Date.now() + 120_000
      ) {
        // Proactive rotation does not block the input event or reset drafts.
        void client.refresh(true).catch((error) => {
          if (!aborted(error) && !closed && !exiting) unknown();
        });
      }
    };
    const storage = (event: StorageEvent) => {
      if (event.key === channelName && event.newValue === 'changed') recheck();
    };
    try {
      channel = new BroadcastChannel(channelName);
      channel.onmessage = ({ data }) => {
        if (data === 'changed') recheck();
      };
    } catch {
      window.addEventListener('storage', storage);
    }
    broadcast = () => {
      try {
        if (channel) channel.postMessage('changed');
        else {
          localStorage.setItem(channelName, 'changed');
          localStorage.removeItem(channelName);
        }
      } catch {
        // In private mode, foreground checks and request headers still apply.
      }
    };
    const replaceLibrary = () => {
      invalidate();
      client.clear(); // drop in-memory material only, preserve the HTTP-only cookies
    };
    window.addEventListener('pagehide', pageHidden);
    window.addEventListener('pageshow', shown);
    window.addEventListener('offline', offline);
    window.addEventListener('online', online);
    window.addEventListener(libraryChanged, replaceLibrary);
    document.addEventListener('visibilitychange', visibility);
    for (const name of activityEvents) document.addEventListener(name, activity, true);
    return () => {
      clearTimeout(reset);
      channel?.close();
      broadcast = undefined;
      window.removeEventListener('storage', storage);
      window.removeEventListener('pagehide', pageHidden);
      window.removeEventListener('pageshow', shown);
      window.removeEventListener('offline', offline);
      window.removeEventListener('online', online);
      window.removeEventListener(libraryChanged, replaceLibrary);
      document.removeEventListener('visibilitychange', visibility);
      for (const name of activityEvents) document.removeEventListener(name, activity, true);
    };
  }

  return { view, failed, check, client, start, masked, logoutPending, retryLogout, logout };
});

export type PersonalClient = ReturnType<ReturnType<typeof useAuthStore>['client']['connections']>;
