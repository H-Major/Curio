// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { IdentityClient, type IdentityFetch } from '@/api/auth';
import { MockIdentityServer } from '@/api/mock/identity';
import type { PolicyChange } from '@/types/auth';

const minute = 60000;
const day = 1440 * minute;
const adminEmail = 'm@example.invalid';
const userEmail = 'a@example.invalid';
function pair(value = crypto.randomUUID()) {
  return { password: value, password_confirm: value };
}
const pwd = pair();
const adminLogin = { email: adminEmail, password: pwd.password, remember: true };
const userLogin = { ...adminLogin, email: userEmail };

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

async function invited() {
  const scope = await instance();
  const admin = scope.client.admin;
  const policy = await admin.updatePolicy(1, { user_access_enabled: true });
  const invitation = await admin.invite();
  const user = new IdentityClient(scope.server.browser());
  await user.check();
  await user.register({ email: userEmail, invite_code: invitation.code, ...pwd });
  const login = await user.login(userLogin);
  const target = (await admin.users()).items.find((row) => row.id === login.user.id)!;
  return { ...scope, admin, policy, invitation, user, login, target };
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

  it('keeps activation per user and never overrides a system disable', async () => {
    const { client, admin, user, policy } = await invited();
    const initial = await user.personalPage('opencode');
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
    await expect(user.setPersonalEnabled('opencode', 1, true)).rejects.toMatchObject({
      status: 403,
    });
    const enabled = await admin.setHarness('opencode', policy.revision, true);
    expect(await user.setPersonalEnabled('opencode', 1, true)).toMatchObject({
      enabled: true,
      revision: 2,
    });
    await expect(user.setPersonalEnabled('opencode', 1, false)).rejects.toMatchObject({
      status: 409,
    });
    expect(await client.personalPage('opencode')).toMatchObject({
      enabled: true,
      revision: 2,
      global_enabled: true,
      reason: null,
    });
    const off = await admin.setHarness('opencode', enabled.revision, false);
    for (const actor of [client, user]) {
      expect(await actor.personalPage('opencode')).toMatchObject({
        enabled: true,
        revision: 2,
        global_enabled: false,
      });
    }
    await expect(user.setPersonalEnabled('opencode', 2, true)).rejects.toMatchObject({
      status: 403,
    });
    await client.setPersonalEnabled('opencode', 2, false);
    await user.setPersonalEnabled('opencode', 2, false);
    const on = await admin.setHarness('opencode', off.revision, true);
    expect(await client.personalPage('opencode')).toMatchObject({ enabled: true, revision: 4 });
    expect(await user.personalPage('opencode')).toMatchObject({ enabled: false, revision: 3 });
    await client.setPersonalEnabled('opencode', 4, false);
    await admin.setHarness('opencode', on.revision, true);
    expect(await client.personalPage('opencode')).toMatchObject({ enabled: false, revision: 5 });
    await expect(user.personalPage('../settings')).rejects.toThrow('标识无效');
  });

  it('normalizes enrollment, whitelists fields and sends headers only to the same site', async () => {
    const { client, send, actor, anon } = await instance();
    await client.sessions();
    await client.admin.updatePolicy(1, { sandbox_mode: 'off' });
    const [session, setup, , login, devices, policy] = send.mock.calls;
    expect(send.mock.calls.map(([path]) => path)).toEqual([
      '/api/v1/auth/session',
      '/api/v1/auth/setup',
      '/api/v1/auth/session',
      '/api/v1/auth/login',
      '/api/v1/auth/sessions',
      '/api/v1/admin/policy',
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
    expect(await client.admin.policy()).toMatchObject({ revision: 2, sandbox_mode: 'off' });
    await expect(client.login(userLogin)).rejects.toMatchObject({ code: 'STATE_CONFLICT' });
  });

  it('accepts a pending account only once and never follows redirects or replays ambiguous writes', async () => {
    const { send, client } = await instance();
    await client.logout();
    await client.check();
    send.mockResolvedValueOnce(Response.json({ state: 'provisioning' }, { status: 202 }));
    const input = { ...pwd, email: userEmail, invite_code: crypto.randomUUID() };
    await expect(client.register(input)).resolves.toEqual({ state: 'provisioning' });
    expect(client.view?.state).toBe('anonymous');
    send.mockRejectedValueOnce(new Error('sensitive request trace'));
    await expect(client.register(input)).rejects.toMatchObject({
      code: 'NETWORK_ERROR',
      ambiguous: true,
      retryable: false,
    });
    send.mockResolvedValueOnce(new Response('upstream', { status: 302 }));
    await expect(client.register(input)).rejects.toMatchObject({
      ambiguous: true,
      retryable: false,
    });
    expect(send.mock.calls.filter(([path]) => path.endsWith('/register'))).toHaveLength(3);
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
    const result = await client.admin.invite().catch((err) => err);
    expect(result).toMatchObject({
      status: 429,
      code: 'RATE_LIMITED',
      retryable: false,
      details: { retry_after: 27 },
    });
    expect(JSON.stringify(result.toPayload())).not.toContain(pwd.password);
    expect(send.mock.calls.filter(([path]) => path.endsWith('/admin/invitations'))).toHaveLength(1);
  });

  it('never sends a dangerous path, an invalid limit or a mixed policy write', async () => {
    const { send, client } = await instance();
    const count = send.mock.calls.length;
    expect(() => client.admin.revokeInvitation('..')).toThrow();
    expect(() => client.admin.changeUser('abc/def', 1, 'enable')).toThrow();
    expect(() => client.admin.users({ limit: 101 })).toThrow();
    expect(() =>
      client.admin.updatePolicy(1, {
        sandbox_mode: 'auto',
        user_access_enabled: true,
      } as unknown as PolicyChange),
    ).toThrow();
    await expect(client.admin.updatePolicy(-1, { sandbox_mode: 'off' })).rejects.toThrow();
    expect(send.mock.calls).toHaveLength(count);
  });
});

describe('account, administration and device boundaries', () => {
  it('enforces the sandbox interlock and shared revision, closes the gate and revokes unused codes', async () => {
    const { admin, user, policy, invitation, actor, client, target } = await invited();
    expect(policy.ever_multi_user).toBe(true);
    const spare = await admin.invite();
    const recovery = await admin.issueRecovery(target.id, target.revision);
    await expect(admin.updatePolicy(1, { sandbox_mode: 'off' })).rejects.toMatchObject({
      code: 'REVISION_CONFLICT',
    });
    await expect(
      admin.updatePolicy(policy.revision, { sandbox_mode: 'off' }),
    ).rejects.toMatchObject({ code: 'USER_ACCESS_OPEN' });
    await expect(admin.changeUser(actor.user.id, 1, 'disable')).rejects.toMatchObject({
      code: 'PERMISSION_DENIED',
    });
    await expect(user.admin.users()).rejects.toMatchObject({ code: 'PERMISSION_DENIED' });
    const closed = await admin.updatePolicy(policy.revision, { user_access_enabled: false });
    expect((await user.check()).state).toBe('anonymous');
    expect((await client.check()).state).toBe('authenticated');
    const list = await admin.invitations({ limit: 1 });
    expect(list.items[0]).toMatchObject({ id: spare.id, state: 'revoked' });
    expect(list.items[0]).not.toHaveProperty('code');
    expect((await admin.invitations({ cursor: list.next_cursor })).items[0]).toMatchObject({
      id: invitation.id,
      state: 'used',
    });
    expect((await admin.users()).items.find((u) => u.id === target.id)?.recovery).toBeNull();
    const off = await admin.updatePolicy(closed.revision, { sandbox_mode: 'off' });
    expect(off.ever_multi_user).toBe(true);
    await expect(
      admin.updatePolicy(off.revision, { user_access_enabled: true }),
    ).rejects.toMatchObject({ code: 'SANDBOX_REQUIRED' });
    const audit = JSON.stringify(await admin.audit());
    for (const secret of [spare.code, invitation.code, recovery.code, pwd.password, userEmail])
      expect(audit).not.toContain(secret);
  });

  it('requires the correct invitation, exposes the code only at issue and rejects replay', async () => {
    const { admin, server, invitation, advance } = await invited();
    const additional = new IdentityClient(server.browser());
    await additional.check();
    const form = { ...pwd, email: 'b@example.invalid', invite_code: invitation.code };
    await expect(additional.register(form)).rejects.toMatchObject({ code: 'REGISTRATION_FAILED' });
    const revoked = await admin.invite();
    await admin.revokeInvitation(revoked.id);
    await expect(additional.register({ ...form, invite_code: revoked.code })).rejects.toMatchObject(
      { code: 'REGISTRATION_FAILED' },
    );
    const expiring = await admin.invite();
    advance(day);
    await expect(
      additional.register({ ...form, invite_code: expiring.code }),
    ).rejects.toMatchObject({ code: 'REGISTRATION_FAILED' });
  });

  it('issues, revokes and redeems targeted recovery with a version check, without auto-login', async () => {
    const { admin, user, target, server } = await invited();
    const claim = new IdentityClient(server.browser());
    await claim.check();
    const first = await admin.issueRecovery(target.id, target.revision);
    const second = await admin.issueRecovery(target.id, first.revision);
    await expect(admin.revokeRecovery(target.id, first.revision, first.id)).rejects.toMatchObject({
      code: 'REVISION_CONFLICT',
    });
    await admin.revokeRecovery(target.id, second.revision, second.id);
    const latest = await admin.issueRecovery(target.id, second.revision + 1);
    const password = pair();
    const form = { ...password, email: userEmail, recovery_code: latest.code };
    for (const invalid of [
      { ...form, email: adminEmail },
      { ...form, recovery_code: second.code },
    ])
      await expect(claim.recover(invalid)).rejects.toMatchObject({ code: 'RECOVERY_FAILED' });
    await claim.recover(form);
    expect((await user.check()).state).toBe('anonymous');
    await expect(claim.recover(form)).rejects.toMatchObject({ code: 'RECOVERY_FAILED' });
    await expect(claim.login(userLogin)).rejects.toMatchObject({ code: 'LOGIN_FAILED' });
    expect((await claim.login({ ...userLogin, password: password.password })).user.id).toBe(
      target.id,
    );
  });

  it('cannot restore previous sessions by enabling or undoing deletion', async () => {
    const { admin, target, user, send } = await invited();
    const disabled = await admin.changeUser(target.id, target.revision, 'disable');
    const enabled = await admin.changeUser(target.id, disabled.revision, 'enable');
    expect((await user.check()).state).toBe('anonymous');
    const deleted = await admin.deleteUser(target.id, enabled.revision);
    const init = send.mock.calls.at(-1)![1];
    expect(init.method).toBe('DELETE');
    expect(init.body).toBeUndefined();
    expect(new Headers(init.headers).get('If-Match')).toBe('"' + enabled.revision + '"');
    expect(deleted).toMatchObject({ state: 'pending_delete', delete_after: expect.any(String) });
    const restored = await admin.changeUser(target.id, deleted.revision, 'undo-delete');
    expect(restored.state).toBe('disabled');
    await expect(user.login(userLogin)).rejects.toMatchObject({ code: 'LOGIN_FAILED' });
  });

  it('isolates devices, rechecks the password and clears only the intended actor', async () => {
    const { client, server, user, advance, login } = await invited();
    const other = new IdentityClient(server.browser());
    await other.check();
    const device = await other.login({ ...userLogin, remember: false });
    expect((await user.sessions()).items).toHaveLength(2);
    await expect(client.revoke(device.session.id)).rejects.toMatchObject({ code: 'NOT_FOUND' });
    advance(5 * minute);
    await expect(user.revoke(device.session.id)).rejects.toMatchObject({ code: 'REAUTH_REQUIRED' });
    await user.reauth(userLogin.password);
    await user.revoke(device.session.id);
    expect((await other.check()).state).toBe('anonymous');
    expect((await user.sessions()).items[0]).toMatchObject({ id: login.session.id, current: true });
    await other.login(userLogin);
    const changed = pair();
    await expect(user.changePassword(changed)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
    await user.changePassword({ current_password: pwd.password, ...changed });
    expect(user.view).toBeNull();
    expect((await other.check()).state).toBe('anonymous');
    const next = await other.login({ ...userLogin, password: changed.password });
    await other.revoke(next.session.id);
    expect(other.view).toBeNull();
    await client.logoutAll();
    expect(client.view).toBeNull();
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
    const { client, browser } = await invited();
    const delayed = deferred<Response>();
    const other = new IdentityClient(async (path, init) =>
      path.endsWith('/users') ? delayed.promise : browser(path, init),
    );
    await other.check();
    const result = other.admin.users();
    await client.logout();
    await client.check();
    const login = await client.login(userLogin);
    await other.check();
    delayed.resolve(Response.json({ items: [{ email: adminEmail }], next_cursor: null }));
    await expect(result).rejects.toMatchObject({ name: 'AbortError' });
    expect(other.view).toMatchObject({ state: 'authenticated', user: { id: login.user.id } });
  });
});

it('rejects a management handle captured by another login, even for the same administrator', async () => {
  const { client, send } = await instance();
  const old = client.admin;
  await client.logout();
  await client.check();
  await client.login(adminLogin);
  const count = send.mock.calls.length;
  await expect(old.invite()).rejects.toMatchObject({ name: 'AbortError' });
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

it('keeps stale code redemption and reauthentication deadlines separate from refresh', async () => {
  const { admin, server, advance, target, user } = await invited();
  const recovery = await admin.issueRecovery(target.id, target.revision);
  const anon = new IdentityClient(server.browser());
  await anon.check();
  advance(15 * minute);
  await expect(
    anon.recover({ ...pair(), email: userEmail, recovery_code: recovery.code }),
  ).rejects.toMatchObject({ code: 'RECOVERY_FAILED' });
  await user.refresh(true);
  await expect(user.logoutAll()).rejects.toMatchObject({ code: 'REAUTH_REQUIRED' });
  expect(user.view?.state).toBe('authenticated');
});
