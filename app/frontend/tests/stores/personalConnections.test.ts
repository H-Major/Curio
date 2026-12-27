// @vitest-environment node
import { expect, it, vi } from 'vitest';
import { IdentityClient, rejection } from '@/api/auth';
import { MockIdentityServer } from '@/api/mock/identity';
import { browserLogin, officialURL, type Adapter } from '@/lib/personal';

it('只给本机发起的网页登录放行完整的官方 Codex 请求', () => {
  const web = browserLogin('codex')!;
  const fields = { ...web.parameters, state: 'a'.repeat(43), code_challenge: 'b'.repeat(43) };
  const url = web.login + '?' + new URLSearchParams(fields);
  expect(officialURL('codex', url)).toBeNull();
  expect(officialURL('codex', url, true)).toBe(url);
  for (const key of Object.keys(fields)) {
    const other = new URL(url);
    other.searchParams.set(key, 'invalid');
    expect(officialURL('codex', other.href, true)).toBeNull();
  }
  for (const wrong of [
    url.replace('auth.openai.com', 'auth.openai.com@other.invalid'),
    url + '&code=private',
    url + '&state=repeated',
    url + '#fragment',
    'https://auth.openai.com/codex/device',
  ])
    expect(officialURL('codex', wrong, true)).toBeNull();
});

const login = { email: 'owner@example.invalid', password: crypto.randomUUID(), remember: true };
it.each(['LOGIN_BUSY', 'LOGIN_EXPIRED', 'CONNECTION_BUSY', 'CAPACITY_EXCEEDED'])(
  '%s 是明确的拒绝，不展示上游原文或请求材料',
  async (code) => {
    const marker = crypto.randomUUID();
    const issue = await rejection(
      Response.json({ code, message: marker, details: { key: marker } }, { status: 409 }),
    );
    expect(issue).toMatchObject({ code, status: 409, ambiguous: false });
    expect(issue.message + JSON.stringify(issue)).not.toContain(marker);
  },
);

async function setup(h: Adapter) {
  let time = Date.now();
  const server = new MockIdentityServer(() => time);
  const send = vi.fn(server.browser());
  const client = new IdentityClient(send);
  await client.check();
  await client.setup({
    email: login.email,
    password: login.password,
    password_confirm: login.password,
  });
  await client.check();
  const view = await client.login(login);
  const policy = await client.admin.setHarness(h, 1, true);
  const page = await client.personalPage(h);
  expect(page.enabled).toBe(true);
  const api = client.connections(h);
  send.mockClear();
  return { api, page, policy, view, server, client, send, expire: () => (time += 301000) };
}

it.each(['codex', 'opencode', 'dsh', 'antigravity'] as const)(
  '%s 登录按设备绑定，只在当前授权请求内显示敏感材料',
  async (h) => {
    const { api, client, server, page, send, view } = await setup(h);
    const first = await api.create(page.revision, '一号', { kind: 'login' });
    expect(first.login?.state).toBe('pending');
    const id = first.login!.login_id;
    expect(officialURL(h, first.login!.url)).toBe(first.login!.url);
    expect((await client.personalPage(h)).login).toBeNull();
    const other = new IdentityClient(server.browser());
    await other.check();
    await other.login(login);
    await expect(other.connections(h).poll(id)).rejects.toMatchObject({ status: 404 });
    const code = crypto.randomUUID();
    let final = await api.poll(id);
    if (h === 'antigravity' || h === 'dsh') {
      expect(final.login?.state).toBe(h === 'antigravity' ? 'pending' : 'ready');
      final = await api.complete(id, code);
      expect(JSON.parse(String(send.mock.lastCall![1].body))).toEqual(
        h === 'antigravity' ? { login_id: id, code } : { login_id: id },
      );
    }
    expect(final.login).toMatchObject({ state: 'complete', url: null, device_code: null });
    expect(final.connections.length).toBe(1);
    expect(JSON.stringify(final)).not.toContain(code);
    const target = final.connections[0];
    expect((await api.check()).connections[0].id).toBe(target.id);
    expect((await api.disconnect(target)).connections).toEqual([]);
    for (const [path, init] of send.mock.calls) {
      expect(path).not.toContain(code);
      expect(init).toMatchObject({
        credentials: 'same-origin',
        mode: 'same-origin',
        referrerPolicy: init.method === 'GET' ? 'no-referrer' : 'strict-origin',
        cache: 'no-store',
        redirect: 'error',
      });
      const headers = new Headers(init.headers);
      expect(headers.get('X-Session-Id')).toBe(view.session.id);
      expect(headers.get('X-CSRF-Token')).toBe(init.method === 'GET' ? null : view.csrf_token);
    }
    expect(new Headers(send.mock.calls[0][1].headers).get('If-Match')).toBe('"2"');
    expect(new Headers(send.mock.lastCall![1].headers).get('If-Match')).toBe('"1"');
    expect(send.mock.lastCall![1].method).toBe(h === 'codex' ? 'POST' : 'DELETE');
  },
);

it('Codex 换号与删除后重建均拒绝上一连接的迟到断开请求', async () => {
  const { api, page, client, send } = await setup('codex');
  const key = () => ({ kind: 'api_key' as const, key: crypto.randomUUID() });
  const first = await api.create(page.revision, '第一条', key());
  const old = first.connections[0];
  const input = key();
  const next = await api.create(first.revision, '第二条', input, old);
  expect(JSON.parse(String(send.mock.lastCall![1].body))).toEqual({
    alias: '第二条',
    key: input.key,
    replace_id: old.id,
  });
  expect(new Headers(send.mock.lastCall![1].headers).get('If-Match')).toBe('"1"');
  expect(next.connections).toHaveLength(1);
  const current = next.connections[0];
  expect(current.revision).toBeGreaterThan(old.revision);
  expect(current.id).not.toBe(old.id);
  await expect(api.disconnect(old)).rejects.toMatchObject({ code: 'REVISION_CONFLICT' });
  const cleared = await api.disconnect(current);
  const recreated = await api.create(cleared.revision, '第三条', key());
  expect(recreated.connections[0].revision).toBeGreaterThan(current.revision);
  await expect(api.disconnect(current)).rejects.toMatchObject({ code: 'REVISION_CONFLICT' });
  expect((await client.personalPage('codex')).connections).toEqual(recreated.connections);
});

it('同账号另一设备可用本人连接，但不能完成登录事务。过期与停用均不恢复授权', async () => {
  const { api, client, server, page, policy, expire } = await setup('dsh');
  const made = await api.create(page.revision, '一号', {
    kind: 'api_key',
    key: crypto.randomUUID(),
  });
  const other = new IdentityClient(server.browser());
  await other.check();
  await other.login(login);
  expect(await other.personalPage('dsh')).toEqual(made);
  const second = await api.create(made.revision, '二号', { kind: 'login' });
  const id = second.login!.login_id;
  await expect(other.connections('dsh').complete(id)).rejects.toMatchObject({ status: 404 });
  const off = await client.admin.setHarness('dsh', policy.revision, false);
  await expect(api.check()).rejects.toMatchObject({ status: 403 });
  await client.admin.setHarness('dsh', off.revision, true);
  await expect(api.poll(id)).rejects.toMatchObject({ status: 404 });
  const current = await client.personalPage('dsh');
  const third = await api.create(current.revision, '二号', { kind: 'login' });
  expire();
  await expect(api.poll(third.login!.login_id)).rejects.toMatchObject({ status: 409 });
  expect((await api.disconnect(made.connections[0])).connections).toEqual([]);
});

it('个人连接客户端与登录代次绑定，取消时仅发事务标识', async () => {
  const { api, page, client, send } = await setup('antigravity');
  const reply = await api.create(page.revision, '连接', { kind: 'login' });
  const id = reply.login!.login_id;
  await api.cancel(id);
  expect(send.mock.lastCall![0]).toBe('/api/v1/connection/antigravity/login?login_id=' + id);
  expect(send.mock.lastCall![1].body).toBeUndefined();
  await expect(api.complete(id, 'value')).rejects.toMatchObject({ status: 404 });
  expect(() => api.poll('../admin')).toThrow();
  await client.logout();
  await client.check();
  await client.login(login);
  send.mockClear();
  await expect(api.check()).rejects.toThrow();
  expect(send).not.toHaveBeenCalled();
});

it('OpenCode 仅序列化本人所选提供商，拒绝旧修订和任意地址', async () => {
  const { api, client, page, send, policy } = await setup('opencode');
  const input = {
    kind: 'provider' as const,
    provider: 'openai',
    key: crypto.randomUUID(),
    base_url: 'https://blocked.invalid',
    owner_id: 'any',
  };
  const created = await api.create(page.revision, '学习', input);
  expect(JSON.parse(String(send.mock.lastCall![1].body))).toEqual({
    kind: 'provider',
    provider: 'openai',
    alias: '学习',
    key: input.key,
  });
  expect(JSON.stringify(created)).not.toContain(input.key);
  const target = created.connections[0];
  const updated = await api.update(target, { enabled: false });
  expect(updated.connections[0].enabled).toBe(false);
  await expect(api.disconnect(target)).rejects.toMatchObject({ status: 409 });
  const enabled = await api.update(updated.connections[0], { enabled: true });
  await api.efforts(enabled.connections[0], 'opaque-model', ['low', 'high']);
  expect(JSON.parse(String(send.mock.lastCall![1].body))).toEqual({
    model: 'opaque-model',
    efforts: ['low', 'high'],
  });
  const endpoints = await client.admin.approveEndpoint(policy.revision, {
    harness_id: 'opencode',
    base_url: 'https://approved.example.org/v1',
  });
  const latest = await client.personalPage('opencode');
  const custom = {
    kind: 'custom' as const,
    endpoint_id: 'unknown',
    protocol: 'openai_chat' as const,
    models: [{ id: 'model', label: null, context_window: null }],
    key: crypto.randomUUID(),
  };
  await expect(api.create(latest.revision, '自定义', custom)).rejects.toMatchObject({
    status: 403,
  });
  const endpoint_id = endpoints.items[0].id;
  const replacement = await api.create(
    latest.revision,
    '自定义',
    { ...custom, endpoint_id },
    latest.connections[0],
  );
  expect(replacement.connections).toHaveLength(1);
  expect(replacement.connections[0].id).not.toBe(target.id);
  expect(JSON.parse(String(send.mock.lastCall![1].body))).toEqual({
    kind: 'custom',
    alias: '自定义',
    replace_id: target.id,
    model_id: 'model',
    endpoint_id,
    key: custom.key,
  });
});

it('自定义模型与能力验证只发指定字段和对应修订', async () => {
  const { api, page, client, policy, send } = await setup('dsh');
  const endpoint = await client.admin.approveEndpoint(policy.revision, {
    harness_id: 'dsh',
    base_url: 'https://approved.example.org',
  });
  const model = {
    id: 'native',
    label: null,
    context_window: 64000,
    key: crypto.randomUUID(),
    verified: true,
  };
  const created = await api.create(page.revision, '个人服务', {
    kind: 'custom',
    endpoint_id: endpoint.items[0].id,
    protocol: 'anthropic_messages',
    models: [model],
  });
  const first = created.connections[0];
  expect(first.models[0]).toEqual({ id: 'native', label: null, context_window: 64000 });
  const second = await api.update(first, { models: [{ ...model, label: '新版' }] });
  const renamed = await api.update(second.connections[0], { alias: '学习' });
  const current = renamed.connections[0];
  expect(current.alias).toBe('学习');
  const status = await api.verify(current, 'opaque', false, true);
  expect(status).toEqual({ text: true, read: false, search: true, read_search: false });
  expect(JSON.parse(String(send.mock.lastCall![1].body))).toEqual({
    model: 'opaque',
    read: false,
    search: true,
    confirmed: true,
  });
  expect(new Headers(send.mock.lastCall![1].headers).get('If-Match')).toBe('"3"');
  expect(JSON.stringify(send.mock.calls)).not.toContain(model.key);
});

it('仅接受本适配器固定 HTTPS 授权页，禁止拼接主机、路径和片段', () => {
  const base = 'https://accounts.google.com/o/oauth2/auth';
  expect(officialURL('antigravity', base + '?state=synthetic')).toBeNull();
  expect(officialURL('opencode', 'https://opencode.ai/authorize?token=value')).toBeNull();
  expect(officialURL('opencode', 'https://opencode.ai/authorize?state=a&state=b')).toBeNull();
  for (const url of [
    base + '#a',
    base + '/../other',
    base + '?foo=1\nx',
    base.replace('.com', '.com.invalid'),
    base.replace('https', 'http'),
    'javascript:void(0)',
    base.replace('.com', '.com@site.invalid'),
  ])
    expect(officialURL('antigravity', url)).toBeNull();
  expect(officialURL('codex', base)).toBeNull();
  expect(officialURL('codex', 'https://auth.openai.com/codex/device?next=other')).toBeNull();
});
