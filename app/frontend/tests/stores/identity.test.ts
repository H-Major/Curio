// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { IdentityClient, type IdentityFetch } from '@/api/auth';
import { MockIdentityServer } from '@/api/mock/identity';

const minute = 60000;
const adminEmail = 'm@example.invalid';
function pair(value = crypto.randomUUID()) {
  return { password: value, password_confirm: value };
}
const pwd = pair();
const adminLogin = { email: adminEmail, password: pwd.password, remember: true };

function deferred<T>() {
  let resolve!: (result: T) => void;
  const promise = new Promise<T>((accept) => (resolve = accept));
  return { promise, resolve };
}

async function instance() {
  let now = Date.UTC(2026, 0, 1);
  const server = new MockIdentityServer(() => now);
  const browser = server.browser();
  const send = vi.fn(browser);
  const client = new IdentityClient(send);
  const advance = (duration: number) => (now += duration);
  const check = client.check();
  expect(client.check()).toBe(check);
  const anon = await check;
  expect(anon).toMatchObject({
    state: 'anonymous',
    entry: 'local',
    setup_required: true,
    user_access_enabled: false,
  });
  const setup = {
    email: '  M@EXAMPLE.INVALID ',
    ...pwd,
    setup_code: server.setupCode,
    role: 'user',
  };
  expect(await client.setup(setup)).toEqual({ state: 'active' });
  expect((await client.check()).setup_required).toBe(false);
  const actor = await client.login(adminLogin);
  return { server, browser, client, send, actor, advance, anon };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('identity request contract', () => {
  it('waits only for local catalog work and never resends an expired request', async () => {
    const { client, send } = await instance();
    vi.useFakeTimers();
    try {
      for (const [read, budget] of [
        [() => client.personalPage('opencode'), 15_000],
        [() => client.connections('opencode').check(), 115_000],
        [() => client.connections('codex').check(), 115_000],
      ] as const) {
        send.mockClear();
        const aborted = vi.fn();
        send.mockImplementationOnce(
          (_url, options) =>
            new Promise((_resolve, reject) => {
              options.signal?.addEventListener('abort', () => {
                aborted();
                reject(new DOMException('aborted', 'AbortError'));
              });
            }),
        );
        const result = expect(read()).rejects.toMatchObject({ code: 'NETWORK_ERROR' });
        await vi.advanceTimersByTimeAsync(budget - 1);
        expect(aborted).not.toHaveBeenCalled();
        await vi.advanceTimersByTimeAsync(1);
        await result;
        expect(aborted).toHaveBeenCalledTimes(1);
        expect(send).toHaveBeenCalledTimes(1);
      }
    } finally {
      vi.useRealTimers();
    }
  });

  it('keeps personal activation distinct from global enablement and honors explicit opt-outs', async () => {
    const { client } = await instance();
    const admin = client.admin;
    const policy = await admin.policy();
    const initial = await client.personalPage('opencode');
    expect(initial).toEqual({
      harness_id: 'opencode',
      enabled: false,
      revision: 1,
      connections: [],
      global_enabled: false,
      reason: 'GLOBAL_DISABLED',
      key_supported: false,
      login_supported: false,
      local_supported: false,
      reader_ready: false,
      providers: {},
      login: null,
    });
    await expect(client.setPersonalEnabled('opencode', 1, true)).rejects.toMatchObject({
      status: 403,
    });
    const enabled = await admin.setHarness('opencode', policy.revision, true);
    expect(await client.personalPage('opencode')).toMatchObject({
      enabled: true,
      revision: 2,
      global_enabled: true,
      reason: null,
    });
    await expect(client.setPersonalEnabled('opencode', 1, false)).rejects.toMatchObject({
      status: 409,
    });
    const off = await admin.setHarness('opencode', enabled.revision, false);
    expect(await client.personalPage('opencode')).toMatchObject({
      enabled: true,
      revision: 2,
      global_enabled: false,
    });
    await expect(client.setPersonalEnabled('opencode', 2, true)).rejects.toMatchObject({
      status: 403,
    });
    await client.setPersonalEnabled('opencode', 2, false);
    const on = await admin.setHarness('opencode', off.revision, true);
    expect(await client.personalPage('opencode')).toMatchObject({ enabled: true, revision: 4 });
    await client.setPersonalEnabled('opencode', 4, false);
    await admin.setHarness('opencode', on.revision, true);
    expect(await client.personalPage('opencode')).toMatchObject({ enabled: false, revision: 5 });
    await expect(client.personalPage('../settings')).rejects.toThrow('标识无效');
  });

  it('normalizes enrollment, whitelists fields and sends headers only to the same site', async () => {
    const { client, send, actor, anon } = await instance();
    await client.sessions();
    await client.admin.setHarness('opencode', 1, true);
    const [session, setup, , login, devices, policy] = send.mock.calls;
    expect(send.mock.calls.map(([path]) => path)).toEqual([
      '/api/v1/auth/session',
      '/api/v1/auth/setup',
      '/api/v1/auth/session',
      '/api/v1/auth/login',
      '/api/v1/auth/sessions',
      '/api/v1/admin/harnesses/opencode',
    ]);
    for (const [path, init] of send.mock.calls) {
      expect(init).toMatchObject({
        cache: 'no-store',
        credentials: 'same-origin',
        mode: 'same-origin',
        redirect: 'error',
        referrerPolicy: init.method === 'GET' ? 'no-referrer' : 'strict-origin',
      });
      expect(path).not.toContain(actor.csrf_token);
      const headers = new Headers(init.headers);
      expect(headers.has('X-Library-Id')).toBe(false);
      expect(headers.has('X-Curio-Activity')).toBe(false);
      expect(headers.has('X-CSRF-Token')).toBe(init.method !== 'GET');
      expect(headers.has('Content-Type')).toBe(Boolean(init.body));
    }
    expect(new Headers(session[1].headers).has('X-Session-Id')).toBe(false);
    expect(new Headers(setup[1].headers).get('X-CSRF-Token')).toBe(anon.csrf_token);
    expect(JSON.parse(String(setup[1].body))).toEqual({
      email: adminEmail,
      ...pwd,
      setup_code: expect.any(String),
    });
    expect(new Headers(login[1].headers).has('X-Session-Id')).toBe(false);
    expect(new Headers(devices[1].headers).get('X-Session-Id')).toBe(actor.session.id);
    expect(new Headers(policy[1].headers).get('X-CSRF-Token')).toBe(actor.csrf_token);
    expect(new Headers(policy[1].headers).get('If-Match')).toBe('"1"');
    expect(await client.admin.policy()).toEqual({
      revision: 2,
      demo_enabled: false,
      harnesses: expect.any(Array),
    });
    await expect(client.login(adminLogin)).rejects.toMatchObject({ code: 'STATE_CONFLICT' });
  });

  it('accepts a pending account only once and never follows redirects or replays ambiguous writes', async () => {
    const server = new MockIdentityServer();
    const send = vi.fn(server.browser());
    const client = new IdentityClient(send);
    await client.check();
    send.mockResolvedValueOnce(Response.json({ state: 'provisioning' }, { status: 202 }));
    const input = { ...pwd, email: adminEmail, setup_code: server.setupCode };
    await expect(client.setup(input)).resolves.toEqual({ state: 'provisioning' });
    expect(client.view?.state).toBe('anonymous');
    send.mockRejectedValueOnce(new Error('sensitive request trace'));
    await expect(client.setup(input)).rejects.toMatchObject({
      code: 'NETWORK_ERROR',
      ambiguous: true,
      retryable: false,
    });
    send.mockResolvedValueOnce(new Response('upstream', { status: 302 }));
    await expect(client.setup(input)).rejects.toMatchObject({
      ambiguous: true,
      retryable: false,
    });
    expect(send.mock.calls.filter(([path]) => path.endsWith('/setup'))).toHaveLength(3);
  });

  it('filters secret error details and preserves a bounded protocol for throttling', async () => {
    const { send, client } = await instance();
    send.mockResolvedValueOnce(
      Response.json(
        {
          code: 'RATE_LIMITED',
          message: pwd.password,
          retryable: true,
          details: { input: pwd.password },
        },
        { status: 429, headers: { 'Retry-After': '27' } },
      ),
    );
    const result = await client.admin.setHarness('opencode', 1, true).catch((err) => err);
    expect(result).toMatchObject({
      status: 429,
      code: 'RATE_LIMITED',
      retryable: false,
      details: { retry_after: 27 },
    });
    expect(JSON.stringify(result.toPayload())).not.toContain(pwd.password);
    expect(
      send.mock.calls.filter(([path]) => path.endsWith('/admin/harnesses/opencode')),
    ).toHaveLength(1);
  });

  it('never sends a dangerous path, invalid limit or revision', async () => {
    const { send, client } = await instance();
    const count = send.mock.calls.length;
    expect(() => client.admin.revokeEndpoint(1, '..')).toThrow();
    expect(() => client.admin.setHarness('abc/def', 1, true)).toThrow();
    expect(() => client.admin.audit({ limit: 101 })).toThrow();
    await expect(client.admin.setHarness('opencode', -1, true)).rejects.toThrow();
    expect(send.mock.calls).toHaveLength(count);
  });
});

describe('personal workspace identities', () => {
  it('rejects a retired ordinary session even if an older server reports ordinary access as enabled', async () => {
    const { actor } = await instance();
    for (const enabled of [true, false]) {
      const view = {
        ...actor,
        user_access_enabled: enabled,
        user: { ...actor.user, role: 'user' },
        permissions: ['workspace'],
      };
      const stale = new IdentityClient(async () => Response.json(view));
      await expect(stale.check()).rejects.toMatchObject({ code: 'SERVICE_UNAVAILABLE' });
      expect(stale.view).toBeNull();
    }
  });

  it('exposes no invitation, ordinary account or sandbox operations in Mock', async () => {
    const { client, actor, browser, server } = await instance();
    const headers = {
      'Content-Type': 'application/json',
      'X-Session-Id': actor.session.id,
      'X-CSRF-Token': actor.csrf_token,
      'If-Match': '"1"',
    };
    for (const [method, path] of [
      ['GET', 'admin/users'],
      ['POST', 'admin/invitations'],
      ['PATCH', 'admin/policy'],
      ['GET', 'security/sandbox'],
    ]) {
      const retired = await browser('/api/v1/' + path, { method, headers });
      expect(retired.status).toBe(404);
    }
    const guest = server.browser();
    const anon = await new IdentityClient(guest).check();
    for (const name of ['register', 'recover']) {
      const retired = await guest('/api/v1/auth/' + name, {
        method: 'POST',
        headers: { 'X-CSRF-Token': anon.csrf_token },
      });
      expect(retired.status).toBe(404);
    }
    expect(await client.admin.policy()).toEqual({
      revision: 1,
      demo_enabled: false,
      harnesses: expect.any(Array),
    });
    expect(actor.permissions).toContain('demo.manage');
    expect(actor.permissions).not.toContain('users.manage');
  });

  it('revokes the intended device and clears all devices when changing the administrator password', async () => {
    const { client, actor, server, advance } = await instance();
    const other = new IdentityClient(server.browser());
    await other.check();
    const device = await other.login({ ...adminLogin, remember: false });
    expect((await client.sessions()).items).toHaveLength(2);
    await expect(client.revoke(crypto.randomUUID())).rejects.toMatchObject({ code: 'NOT_FOUND' });
    advance(5 * minute);
    await client.revoke(device.session.id);
    expect((await other.check()).state).toBe('anonymous');
    expect((await client.sessions()).items[0]).toMatchObject({
      id: actor.session.id,
      current: true,
    });
    await other.login(adminLogin);
    const changed = pair();
    await client.changePassword(changed);
    expect(client.view).toBeNull();
    expect((await other.check()).state).toBe('anonymous');
    const next = await other.login({ ...adminLogin, password: changed.password });
    await other.revoke(next.session.id);
    expect(other.view).toBeNull();
  });

  it('keeps host-only controls off public clients while allowing global Harness changes', async () => {
    const { client, server, send } = await instance();
    const admin = client.admin;
    expect((await admin.domains()).domains).toEqual([]);
    await admin.domains({ previous: [], domains: ['chat.example.org'] });
    expect(new Headers(send.mock.calls.at(-1)![1].headers).has('If-Match')).toBe(false);
    expect((await admin.network()).public_access_enabled).toBe(false);
    const network = await admin.setNetwork(1, true);
    const remote = new IdentityClient(server.browser('public'));
    expect(await remote.check()).not.toHaveProperty('setup_required');
    await remote.login(adminLogin);
    await expect(remote.admin.domains()).rejects.toMatchObject({ code: 'PERMISSION_DENIED' });
    await expect(remote.admin.network()).rejects.toMatchObject({ code: 'PERMISSION_DENIED' });
    await expect(remote.admin.endpoints()).rejects.toMatchObject({ code: 'PERMISSION_DENIED' });
    const policy = await remote.admin.setHarness('opencode', network.revision, true);
    expect(policy.harnesses.find((h) => h.harness_id === 'opencode')?.enabled).toBe(true);
    const entry = {
      harness_id: 'opencode' as const,
      base_url: 'https://api.example.org/v1',
      key: pwd.password,
    };
    const added = await admin.approveEndpoint(policy.revision, entry);
    expect(send.mock.calls.at(-1)![1].body).not.toContain(pwd.password);
    expect(await remote.endpointChoices()).toEqual({ items: added.items });
    expect((await admin.endpoints()).items).toHaveLength(1);
    const removed = await admin.revokeEndpoint(added.revision, added.items[0].id);
    expect(removed.items).toEqual([]);
    expect(await remote.endpointChoices()).toEqual({ items: [] });
    await admin.setNetwork(removed.revision, false);
    expect((await client.check()).state).toBe('authenticated');
  });
});

describe('session rotation and cross-tab races', () => {
  it('serializes device writes and rechecks cookies inside the Web Lock before refresh', async () => {
    const { client, advance, browser, actor } = await instance();
    let queue = Promise.resolve();
    const request = vi.fn(
      (_name: string, callback: () => Promise<void>) => (queue = queue.then(callback)),
    );
    vi.stubGlobal('navigator', { locks: { request } });
    const spy = vi.fn(browser);
    const second = new IdentityClient(spy);
    advance(15 * minute);
    for (const tab of [client, second]) {
      const expired = await tab.check();
      expect(expired).toMatchObject({
        state: 'refresh_required',
        session: { id: actor.session.id },
      });
      expect(expired).not.toHaveProperty('user');
    }
    const first = client.refresh(true);
    expect(client.refresh(true)).toBe(first);
    const [a, b] = await Promise.all([first, second.refresh(true)]);
    expect(a.session).toEqual(b.session);
    expect(a.session.absolute_expires_at).toBe(actor.session.absolute_expires_at);
    expect(request).toHaveBeenCalledTimes(2);
    expect(spy.mock.calls.map(([path]) => path)).toEqual([
      '/api/v1/auth/session',
      '/api/v1/auth/session',
    ]);
  });

  it('reads the winner of a 409 refresh race without repeating a write or clearing cookies', async () => {
    const { client, browser, advance, actor } = await instance();
    advance(15 * minute);
    await client.check();
    const send = vi.fn<IdentityFetch>(async (path, options) => {
      if (!path.endsWith('/refresh')) return browser(path, options);
      await client.refresh();
      return Response.json({ code: 'REFRESH_RACE' }, { status: 409 });
    });
    const other = new IdentityClient(send);
    await other.check();
    expect((await other.refresh()).session.id).toBe(actor.session.id);
    expect(send.mock.calls.filter(([, options]) => options.method === 'POST')).toHaveLength(1);
  });

  it('rejects a stale device request even if the cookie changed behind its back', async () => {
    const { client, browser } = await instance();
    const other = new IdentityClient(browser);
    await other.check();
    await client.logout();
    await client.check();
    await client.login(adminLogin);
    await expect(other.logout()).rejects.toMatchObject({ code: 'SESSION_INVALID' });
    expect((await client.check()).state).toBe('authenticated');
  });

  it('discards even successful late admin responses after a tab observes an account switch', async () => {
    const { client, browser } = await instance();
    const delayed = deferred<Response>();
    const other = new IdentityClient(async (path, init) =>
      path.endsWith('/audit') ? delayed.promise : browser(path, init),
    );
    await other.check();
    const result = other.admin.audit();
    await client.logout();
    await client.check();
    const login = await client.login(adminLogin);
    await other.check();
    delayed.resolve(Response.json({ items: [{ email: adminEmail }], next_cursor: null }));
    await expect(result).rejects.toMatchObject({ name: 'AbortError' });
    expect(other.view).toMatchObject({ state: 'authenticated', session: { id: login.session.id } });
  });
});

it('rejects a management handle captured by another login, even for the same administrator', async () => {
  const { client, send } = await instance();
  const old = client.admin;
  await client.logout();
  await client.check();
  await client.login(adminLogin);
  const count = send.mock.calls.length;
  await expect(old.setHarness('opencode', 1, true)).rejects.toMatchObject({ name: 'AbortError' });
  expect(send.mock.calls).toHaveLength(count);
});

it('does not use a pre-lock check to renew the winner of a different tab a second time', async () => {
  const { client, browser, advance } = await instance();
  const delayed = deferred<Response>();
  const send = vi.fn(browser);
  const other = new IdentityClient(send);
  await other.check();
  advance(15 * minute);
  const preLock = await browser('/api/v1/auth/session', { method: 'GET' });
  send.mockImplementationOnce(() => delayed.promise);
  const check = other.check();
  await client.refresh();
  const second = other.refresh();
  delayed.resolve(preLock);
  expect((await check).state).toBe('refresh_required');
  expect((await second).state).toBe('authenticated');
  expect(send.mock.calls.filter(([, init]) => init.method === 'POST')).toHaveLength(0);
});
