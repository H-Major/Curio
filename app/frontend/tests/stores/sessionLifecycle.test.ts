import { webcrypto } from 'node:crypto';
import axios, { type InternalAxiosRequestConfig } from 'axios';
import { createPinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { IdentityClient } from '@/api/auth';
import { RealHttpClient } from '@/api/http';
import { MockIdentityServer } from '@/api/mock/identity';
import { accessDenied, libraryChanged, reloadLibrary } from '@/lib/workspaceAccess';
import { useAuthStore } from '@/stores/auth';

class Channel {
  static sent: unknown[] = [];
  static peers = new Set<Channel>();
  onmessage?: (message: { data: unknown }) => void;
  constructor(readonly name: string) {
    Channel.peers.add(this);
  }
  close() {
    Channel.peers.delete(this);
  }
  postMessage(data: unknown) {
    Channel.sent.push(data);
    for (const other of Channel.peers) if (other !== this) other.onmessage?.({ data });
  }
}

const stops: Array<() => void> = [];
const minute = 60_000;
async function fixture() {
  let now = Date.now();
  const server = new MockIdentityServer(() => now);
  const browser = server.browser();
  const send = vi.fn(browser);
  vi.stubGlobal('fetch', send);
  const auth = useAuthStore(createPinia());
  stops.push(auth.start());
  await Promise.all([auth.check(), auth.check()]);
  expect(send).toHaveBeenCalledTimes(1);
  const login = { email: 'm@example.invalid', password: crypto.randomUUID(), remember: true };
  await auth.client.setup({
    ...login,
    password_confirm: login.password,
  });
  await auth.check();
  const actor = await auth.client.login(login);
  expect(auth.masked).toBe(false);
  const api = new RealHttpClient('/api/v1', auth.client);
  api.setLibrary('private');
  return { auth, send, api, actor, login, browser, advance: (n: number) => (now += n) };
}

function once(event: string) {
  const cb = vi.fn();
  window.addEventListener(event, cb);
  stops.push(() => window.removeEventListener(event, cb));
  return cb;
}

beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto);
  vi.stubGlobal('BroadcastChannel', Channel);
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
});
afterEach(() => {
  for (const stop of stops.splice(0)) stop();
  Channel.sent = [];
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('identity lifecycle', () => {
  it('keeps a live workspace usable while the foreground check is pending', async () => {
    const { auth, send, browser } = await fixture();
    const hidden = vi.spyOn(document, 'hidden', 'get');
    hidden.mockReturnValue(true);
    document.dispatchEvent(new Event('visibilitychange'));
    let release!: () => void;
    const waiting = new Promise<void>((resolve) => (release = resolve));
    send.mockImplementationOnce(async (...args) => {
      await waiting;
      return browser(...args);
    });
    hidden.mockReturnValue(false);
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.waitFor(() => expect(send.mock.calls.at(-1)?.[0]).toBe('/api/v1/auth/session'));
    expect(auth.masked).toBe(false);
    await auth.client.sessions();
    release();
    await auth.check();
    expect(auth.masked).toBe(false);
  });

  it('LAT-15 restores a verified session even if the browser still reports offline', async () => {
    const { auth, send } = await fixture();
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    send.mockClear();
    window.dispatchEvent(new Event('offline'));
    expect(auth.masked).toBe(true);
    await vi.waitFor(() => expect(auth.masked).toBe(false));
    expect(send.mock.calls.map(([path]) => path)).toEqual(['/api/v1/auth/session']);
  });

  it('suspends hidden and bfcache documents, rechecks a single session and does not replay change notifications', async () => {
    const { auth, send, actor, advance } = await fixture();
    const denied = once(accessDenied);
    window.dispatchEvent(new Event('pagehide'));
    expect(auth.masked).toBe(true);
    await expect(auth.client.sessions()).rejects.toMatchObject({ name: 'AbortError' });
    advance(15 * minute);
    const observed: string[] = [];
    const off = auth.$subscribe((_, state) => observed.push(state.view?.state ?? ''), {
      flush: 'sync',
    });
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
    expect(auth.masked).toBe(true);
    await auth.check();
    off();
    expect(observed).not.toContain('refresh_required');
    expect(auth.view).toMatchObject({ state: 'authenticated', session: { id: actor.session.id } });
    expect(auth.masked).toBe(false);
    expect(send.mock.calls.filter(([path]) => path.endsWith('/refresh'))).toHaveLength(1);
    const signals = [...Channel.sent];
    expect(signals).toEqual(['changed', 'changed']);
    for (const channel of Channel.peers) channel.onmessage?.({ data: 'changed' });
    await auth.check();
    expect(Channel.sent).toEqual(signals);
    expect(denied).not.toHaveBeenCalled();
    for (const [path, options] of send.mock.calls) {
      if (/\/(session|refresh)$/.test(path))
        expect(new Headers(options.headers).has('X-Curio-Activity')).toBe(false);
    }
  });

  it('recovers automatically if a refresh loses its device while waiting for a lock', async () => {
    const now = useAuthStore(createPinia());
    stops.push(now.start());
    const anonymous = {
      state: 'anonymous',
      entry: 'public',
      csrf_token: 'csrf',
      user_access_enabled: false,
    };
    const send = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({
          ...anonymous,
          state: 'refresh_required',
          session: { id: 'expired' },
        }),
      )
      .mockResolvedValueOnce(Response.json(anonymous))
      .mockResolvedValueOnce(Response.json(anonymous));
    vi.stubGlobal('fetch', send);
    await now.check();
    expect(send).toHaveBeenCalledTimes(2);
    expect(now.masked && now.failed).toBe(true);
    window.dispatchEvent(new Event('online'));
    await now.check();
    expect(now.masked || now.failed).toBe(false);
    expect(now.view).toEqual(anonymous);
  });

  it('never reopens an old device on a fresh login of the same account', async () => {
    const { auth, browser, login, api } = await fixture();
    const denied = once(accessDenied);
    const other = new IdentityClient(browser);
    await other.check();
    await other.logout();
    await other.check();
    await other.login(login);
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
    await auth.check();
    expect(denied).toHaveBeenCalledTimes(1);
    expect(auth.view).toBeNull();
    expect(auth.masked).toBe(true);
    expect(api.libraryId).toBe('');
    await expect(api.getPersonalSettings()).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('checks an unknown logout without replaying it on another device', async () => {
    const { auth, browser, send, login } = await fixture();
    const denied = once(accessDenied);
    send.mockRejectedValueOnce(new TypeError('offline'));
    await auth.logout();
    expect([auth.masked, auth.logoutPending]).toEqual([true, true]);
    await auth.check();
    expect(denied).not.toHaveBeenCalled();
    expect(send.mock.calls.filter(([path]) => path.endsWith('/logout'))).toHaveLength(1);
    const other = new IdentityClient(browser);
    await other.check();
    await other.logout();
    await other.check();
    const next = await other.login(login);
    window.dispatchEvent(new Event('online'));
    await auth.check();
    expect(send.mock.calls.filter(([path]) => path.endsWith('/logout'))).toHaveLength(1);
    expect(denied).toHaveBeenCalledTimes(1);
    expect(await other.check()).toMatchObject({ session: { id: next.session.id } });
  });

  it.each(['logout-all', 'password'])(
    'masks on uncertain %s without retaining secrets or retrying',
    async (action) => {
      const { auth, send, actor, login } = await fixture();
      send.mockRejectedValueOnce(new TypeError('unknown'));
      const password = crypto.randomUUID();
      const submitted =
        action === 'logout-all'
          ? auth.client.logoutAll()
          : auth.client.changePassword({
              current_password: login.password,
              password,
              password_confirm: password,
            });
      await expect(submitted).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
      expect(auth.masked && auth.failed).toBe(true);
      expect(JSON.stringify(auth.$state)).not.toContain(password);
      expect(auth.logoutPending).toBe(false);
      await auth.check();
      expect(auth.masked).toBe(false);
      expect(auth.view).toEqual(actor);
      expect(send.mock.calls.filter(([path]) => path.endsWith('/' + action))).toHaveLength(1);
    },
  );

  it('falls back to a transient storage signal with no sensitive information', async () => {
    vi.stubGlobal('BroadcastChannel', undefined);
    const put = vi.spyOn(Storage.prototype, 'setItem');
    const { auth } = await fixture();
    expect(put.mock.calls).toEqual([['curio.identity', 'changed']]);
    expect(localStorage.getItem('curio.identity')).toBeNull();
    window.dispatchEvent(
      new StorageEvent('storage', { key: 'curio.identity', newValue: 'changed' }),
    );
    expect(auth.masked).toBe(true);
    await auth.check();
    expect(auth.masked).toBe(false);
    expect(put).toHaveBeenCalledTimes(1);
  });

  it('renews once for concurrent account reads, never retries a write and stops on unknown identity', async () => {
    const { auth, send, advance } = await fixture();
    advance(15 * minute);
    const [devices, audit] = await Promise.all([auth.client.sessions(), auth.client.admin.audit()]);
    expect(devices.items).toHaveLength(1);
    expect(audit.items.length).toBeGreaterThan(0);
    expect(send.mock.calls.filter(([path]) => path.endsWith('/refresh'))).toHaveLength(1);
    advance(15 * minute);
    await expect(auth.client.admin.setHarness('opencode', 1, true)).rejects.toMatchObject({ code: 'ACCESS_EXPIRED' });
    expect(send.mock.calls.filter(([path]) => path.endsWith('/harnesses/opencode'))).toHaveLength(1);
    window.dispatchEvent(new Event('offline'));
    expect(auth.masked).toBe(true);
    const count = send.mock.calls.length;
    await expect(auth.client.admin.setHarness('opencode', 1, true)).rejects.toMatchObject({ name: 'AbortError' });
    expect(send).toHaveBeenCalledTimes(count);
    window.dispatchEvent(new Event('online'));
    await auth.check();
    expect(auth.masked).toBe(false);
  });
});

function responses(...statuses: number[]) {
  const wire = vi.fn(async (config: InternalAxiosRequestConfig) => {
    const status = statuses.shift() ?? 200;
    const response =
      status === 401
        ? { code: 'ACCESS_EXPIRED' }
        : status === 409
          ? { code: 'LIBRARY_CHANGED' }
          : {};
    return {
      config,
      status,
      statusText: '',
      data: JSON.stringify(response),
      headers: { 'content-type': 'application/json' },
    };
  });
  vi.spyOn(axios, 'getAdapter').mockReturnValue(wire);
  return wire;
}

describe('private transport', () => {
  it('scopes receipt resolution to the original library without exposing the key in the URL', async () => {
    const { api, actor } = await fixture();
    const wire = responses();
    await api.resolveReceipt('branch', 'questions', 'original-key', true);
    const [request] = wire.mock.calls[0];
    expect(request.url).toBe('/branches/branch/receipt');
    expect(request.headers.get('X-CSRF-Token')).toBe(actor.csrf_token);
    expect(request.headers.get('X-Library-Id')).toBe('private');
    expect(request.headers.get('Idempotency-Key')).toBe('original-key');
    expect(JSON.parse(request.data)).toEqual({ operation: 'questions', close_if_missing: true });
  });

  it('模型复检与额度查询沿用按插件区分的时限，普通目录查询仍用短时限', async () => {
    const { api } = await fixture();
    const wire = responses();
    const ids = ['selected'];
    await api.queryModels('antigravity', { ids });
    await api.queryModels('antigravity', { ids, prepare: true });
    await api.queryModels('codex', { ids, prepare: true });
    await api.getQuota('antigravity', 'agy:1:m');
    await api.getQuota('codex', 'codex:1:m');
    expect(wire.mock.calls.map(([request]) => request.timeout)).toEqual([
      30_000, 160_000, 115_000, 95_000, 45_000,
    ]);
  });

  it('binds credentials and library to an active generation, rereads only once and only GET', async () => {
    const { api, actor, advance, send } = await fixture();
    const wire = responses(401, 200, 401, 401, 401);
    advance(15 * minute);
    await api.syncBranch('b', { mode: 'tail' });
    expect(wire).toHaveBeenCalledTimes(2);
    advance(15 * minute);
    await expect(api.patchPersonalSettings({ search_enabled: false }, 7)).rejects.toMatchObject({
      code: 'ACCESS_EXPIRED',
    });
    expect(wire).toHaveBeenCalledTimes(3);
    expect(wire.mock.calls[2][0].headers.get('If-Match')).toBe('"7"');
    advance(15 * minute);
    await expect(api.getTree('tree')).rejects.toMatchObject({ code: 'ACCESS_EXPIRED' });
    expect(wire).toHaveBeenCalledTimes(5);
    expect(send.mock.calls.filter(([path]) => path.endsWith('/refresh'))).toHaveLength(3);
    for (const [request] of wire.mock.calls) {
      expect(request.headers.get('X-Harness-Contract')).toBe('2');
      expect(request.headers.get('X-Session-Id')).toBe(actor.session.id);
      expect(request.headers.get('X-Library-Id')).toBe('private');
      expect(request.headers.has('X-Curio-Activity')).toBe(false);
      expect(request.headers.get('X-CSRF-Token')).toBe(
        request.method === 'get' ? undefined : actor.csrf_token,
      );
      expect(request.fetchOptions).toMatchObject({
        mode: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: request.method === 'get' ? 'no-referrer' : 'strict-origin',
      });
    }
  });

  it('rejects invalid JSON and renders only local messages for failed requests', async () => {
    const { api } = await fixture();
    const wire = responses();
    const upstream = 'untrusted';
    wire.mockImplementationOnce(async (config) => ({
      config,
      status: 200,
      statusText: '',
      data: upstream,
      headers: { 'content-type': 'application/json' },
    }));
    await expect(api.getPersonalSettings()).rejects.toMatchObject({
      code: 'SERVICE_UNAVAILABLE',
      message: expect.not.stringContaining(upstream),
    });
    wire.mockRejectedValueOnce(new Error(upstream));
    await expect(api.getTree('tree')).rejects.toMatchObject({
      code: 'NETWORK_ERROR',
      message: expect.not.stringContaining(upstream),
    });
  });

  it('invalidates the old transport on a server library conflict before another command can run', async () => {
    const { api, auth } = await fixture();
    const changed = once(libraryChanged);
    const wire = responses(409);
    await expect(api.getTree('tree')).rejects.toMatchObject({ code: 'LIBRARY_CHANGED' });
    expect(changed).toHaveBeenCalledOnce();
    expect(auth.masked).toBe(true);
    await expect(api.listProjects()).rejects.toMatchObject({ name: 'AbortError' });
    expect(wire).toHaveBeenCalledOnce();
  });

  it('checks binary media types and export owners, and drops a late successful download after logout', async () => {
    const { api, send, actor, auth } = await fixture();
    send.mockResolvedValueOnce(
      new Response('test', { headers: { 'Content-Type': 'text/plain; charset=utf-8' } }),
    );
    expect(await api.getAttachmentContent('a', 'b', { draft_id: 'draft' })).toMatchObject({
      contentType: 'text/plain',
    });
    const [path, options] = send.mock.calls.at(-1)!;
    expect(path).toBe('/api/v1/branches/a/attachments/b/content?draft_id=draft');
    expect(options).toMatchObject({
      mode: 'same-origin',
      credentials: 'same-origin',
      redirect: 'error',
      referrerPolicy: 'no-referrer',
    });
    expect(new Headers(options.headers).get('X-Session-Id')).toBe(actor.session.id);
    expect(new Headers(options.headers).get('X-Library-Id')).toBe('private');
    send.mockResolvedValueOnce(
      new Response('<html>', { headers: { 'content-type': 'text/html' } }),
    );
    await expect(api.getAttachmentContent('a', 'b')).rejects.toMatchObject({ status: 415 });
    send.mockResolvedValueOnce(
      Response.json({ kind: 'project', export_version: 4, project: { id: 'other' }, trees: [] }),
    );
    await expect(api.exportProject('a')).rejects.toMatchObject({ status: 503 });
    let release!: (response: Response) => void;
    send.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = resolve;
        }),
    );
    const download = api.getAttachmentContent('a', 'b');
    const signal = send.mock.calls.at(-1)![1].signal;
    await auth.logout();
    expect(signal?.aborted).toBe(true);
    release(new Response('too late', { headers: { 'Content-Type': 'text/plain' } }));
    await expect(download).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('does not replay upload bodies or late progress when credentials rotate or a library is replaced', async () => {
    const { api, actor } = await fixture();
    const xhr = new XMLHttpRequest();
    const open = vi.spyOn(xhr, 'open').mockImplementation(() => {});
    const header = vi.spyOn(xhr, 'setRequestHeader').mockImplementation(() => {});
    const send = vi.spyOn(xhr, 'send').mockImplementation(() => {});
    const cancel = vi
      .spyOn(xhr, 'abort')
      .mockImplementation(() => xhr.dispatchEvent(new Event('abort')));
    vi.stubGlobal(
      'XMLHttpRequest',
      class {
        constructor() {
          return xhr;
        }
      },
    );
    const onProgress = vi.fn();
    const work = api.uploadDraftContent('d', 'u', new Blob(['test']), { onProgress });
    expect(open).toHaveBeenCalledWith('PUT', '/api/v1/drafts/d/uploads/u/content', true);
    const sent = new Headers(header.mock.calls);
    expect(sent.get('x-session-id')).toBe(actor.session.id);
    expect(sent.get('x-csrf-token')).toBe(actor.csrf_token);
    expect(sent.get('x-library-id')).toBe('private');
    expect(sent.get('content-type')).toBe('application/octet-stream');
    reloadLibrary();
    expect(cancel).toHaveBeenCalledOnce();
    xhr.upload.dispatchEvent(new ProgressEvent('progress', { loaded: 4, total: 4 }));
    expect(onProgress).not.toHaveBeenCalled();
    await expect(work).rejects.toMatchObject({ name: 'AbortError' });
    expect(send).toHaveBeenCalledOnce();
  });
});
