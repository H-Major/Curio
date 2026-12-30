import { getActivePinia } from 'pinia';
import { endpointFor } from '@/remote/scope';
import { hasInjectionContext, inject, type InjectionKey } from 'vue';
import type { IdentityFetch } from '@/api/auth';
import { defineStore } from 'pinia';
import { readRecovery } from '@/lib/readRecovery';
import { markRaw, ref, shallowRef } from 'vue';
import { IdentityClient, type Change } from '@/api/auth';
import { accessDenied, libraryChanged, revokeWorkspace } from '@/lib/workspaceAccess';
import type { SessionView } from '@/types/auth';

export const identityFetch: InjectionKey<IdentityFetch> = Symbol('identity-fetch');
const channelName = 'curio.identity';
const activityEvents = ['pointerdown', 'click', 'keydown', 'input', 'submit', 'wheel'] as const;

function aborted(error: unknown) {
  return error instanceof DOMException && error.name === 'AbortError';
}

export const useAuthStore = defineStore('auth', () => {
  const pinia = getActivePinia();
  const endpoint = endpointFor(pinia);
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

  // A lost logout receipt also needs only a session read. Never replay logout.
  const recovery = readRecovery(() => {
    // A failed OS connectivity probe does not rule out access to this origin.
    if (hidden || closed || exiting) return;
    if (failed.value || logoutPending.value) recheck();
  });

  function invalidate() {
    recovery.reset();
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
        revokeWorkspace(accessDenied,pinia);
        return;
      }
      // Keep the same private subtree mounted behind the mask while renewing.
      if (next.state === 'refresh_required') return;
    }
    view.value = next;
    if (reason === 'login') failed.value = false;
  }

  function unknown() {
    if(endpoint) return;
    if (closed) return;
    generation++;
    masked.value = true;
    failed.value = true;
    recovery.schedule();
  }

  function ready() {
    return !closed && !masked.value && !hidden;
  }

  const client = markRaw(
    new IdentityClient(
      hasInjectionContext() ? inject(identityFetch, undefined) : undefined,
      changed,
      {
        ready,
        canRenew: () => !hidden && !document.hidden && !closed && !exiting && !logoutPending.value,
        activity: () => ready() && Boolean(foreground?.eventPhase),
        unknown,
        renew: () => endpoint ? endpoint.renew() : verify(true),
      },
      endpoint,
    ),
  );
  if (endpoint) {
    view.value = endpoint.session;
    masked.value = false;
  }

  // Only an ordinary visibility change can resume a still-valid session.
  // Device changes, renewal and history restoration keep the blocking check.
  function verify(renew = false, background = false): Promise<void> {
    if (verification) return verification;
    if (hidden || closed || exiting || logoutPending.value) return Promise.resolve();
    failed.value = false;
    if (!background) masked.value = true;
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
        if (current === generation && !exiting && !hidden) {
          recovery.reset();
          masked.value = false;
        }
      } catch {
        if (current === generation) unknown();
      }
    })().finally(() => {
      if (verification === pending) verification = undefined;
    });
    verification = pending;
    return pending;
  }

  function check() {
    if(endpoint) return endpoint.renew();
    return verify();
  }

  function recheck(background = false) {
    if (closed || exiting) return;
    const current = ++generation;
    if (hidden) return;
    logoutPending.value = false;
    masked.value = !background;
    const queued = verification;
    if (!queued) return void verify(false, background);
    void queued.then(() => {
      if (current === generation) void verify(false, background);
    });
  }

  async function logout() {
    if(endpoint) return endpoint.revoke();
    if (exiting || closed) return;
    generation++;
    masked.value = true;
    exiting = true;
    failed.value = logoutPending.value = false;
    try {
      await client.settled();
      if (!closed) await client.logout();
    } catch {
      if (!closed) {
        logoutPending.value = true;
        recovery.schedule();
      }
    } finally {
      exiting = false;
    }
  }

  function adoptDemo(next: Parameters<typeof client.adoptDemo>[0]) {
    client.adoptDemo(next);
    masked.value = false;
  }

  function start() {
    let channel: BroadcastChannel | undefined;
    let reset: ReturnType<typeof setTimeout> | undefined;
    hidden = document.hidden;
    let resumable: number | undefined;
    const pageHidden = (event: Event) => {
      recovery.reset();
      generation++;
      resumable = event.type === 'visibilitychange' && ready() ? generation : undefined;
      hidden = true;
      foreground = undefined;
      masked.value = true;
    };
    const pageVisible = (restored = false) => {
      if (document.hidden) return;
      const current = view.value;
      const background =
        !restored &&
        resumable === generation &&
        current?.state === 'authenticated' &&
        Date.parse(current.session.access_expires_at) > Date.now() &&
        !client.changingDevice;
      resumable = undefined;
      hidden = false;
      recheck(background);
    };
    const visibility = (event: Event) => {
      if (document.hidden !== hidden) {
        if (document.hidden) pageHidden(event);
        else pageVisible();
      }
    };
    const shown = (event: PageTransitionEvent) => {
      if (event.persisted || hidden) pageVisible(event.persisted);
    };
    const offline = () => {
      if (view.value?.state === 'authenticated') unknown();
    };
    const online = () => {
      if (failed.value || logoutPending.value) recheck();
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
    if (view.value?.state === 'authenticated' && view.value.user.role === 'demo') broadcast();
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
      recovery.reset();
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

  return { view, failed, check, client, start, masked, logoutPending, logout, adoptDemo };
});

export type PersonalClient = ReturnType<ReturnType<typeof useAuthStore>['client']['connections']>;

export type { SpeechAction, SpeechModel } from '@/api/auth';
