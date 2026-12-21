import { webcrypto } from 'node:crypto';
import { createPinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { createMemoryHistory, createRouter } from 'vue-router';
import App from '@/App.vue';
import { routes } from '@/router';
import { guardIdentity, safeTarget } from '@/router/identity';
import { useAuthStore } from '@/stores/auth';
import { emailError, passwordError, confirmationError } from '@/lib/authForms';

const anon = {
  state: 'anonymous',
  entry: 'public',
  csrf_token: crypto.randomUUID(),
  user_access_enabled: true,
};
const addr = 'learner@example.invalid';
const random = () => crypto.randomUUID();
const title = { login: '登录', register: '注册', recover: '重设密码', setup: '创建管理员账号' };

enableAutoUnmount(afterEach);
beforeEach(() => {
  vi.stubGlobal('crypto', webcrypto);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function fixture(
  path: string,
  options: {
    local?: boolean;
    closed?: boolean;
    post?: (path: string, options: RequestInit) => Promise<Response>;
  } = {},
) {
  let setup = options.local === true;
  const calls: RequestInit[] = [];
  const send = vi.fn(async (url: string, init: RequestInit) => {
    if (url === '/api/v1/auth/session')
      return Response.json({
        ...anon,
        user_access_enabled: !options.closed,
        ...(options.local ? { entry: 'local', setup_required: setup } : {}),
      });
    if (url === '/api/v1/auth/setup') setup = false;
    calls.push(init);
    if (options.post) return options.post(url, init);
    return Response.json({ state: 'active' }, { status: 201 });
  });
  vi.stubGlobal('fetch', send);
  const authContext = createPinia();
  const router = createRouter({ routes, history: createMemoryHistory() });
  router.options.history.push(path);
  guardIdentity(router, useAuthStore(authContext));
  const page = mount(App, { attachTo: document.body, global: { plugins: [authContext, router] } });
  await router.isReady();
  await flushPromises();
  const fill = (id: string, value: string) => page.get('#' + id).setValue(value);
  return { page, router, fill, calls, send };
}

it('checks ASCII mailbox syntax and uses Unicode code points after NFC without trimming passwords', () => {
  expect(emailError(' A+B@Example.invalid ')).toBe('');
  for (const value of [
    '.a@a.example',
    'me@example',
    'a..b@host.example',
    '用户名@example.org',
    'é@a.b',
    'u@a.1',
    'a@@a.b',
    'x'.repeat(65) + '@a.org',
  ])
    expect(emailError(value)).not.toBe('');
  expect(passwordError('🌳'.repeat(14))).not.toBe('');
  expect(passwordError('🌳'.repeat(14) + ' ')).toBe('');
  expect(passwordError('🌳'.repeat(128))).toBe('');
  expect(passwordError('🌳'.repeat(129))).not.toBe('');
  expect(passwordError(addr.toUpperCase(), addr)).not.toBe('');
  expect(confirmationError('e\u0301', 'é')).toBe('');
  expect(confirmationError(' x', 'x')).not.toBe('');
});

it('only carries owned route shapes, never an arbitrary return destination', () => {
  const treeId = random(),
    branchId = random(),
    draft = random();
  const router = createRouter({ routes, history: createMemoryHistory() });
  const path = '/trees/' + treeId + '/branches/' + branchId;
  const valid = router.resolve(path + '?draft=' + draft);
  expect(router.resolve(safeTarget(valid)).fullPath).toBe(valid.fullPath);
  for (const suffix of [
    '?next=https://example.invalid',
    '#link',
    '?draft=bad',
    '?draft=' + draft + '&draft=' + draft,
  ]) {
    expect(safeTarget(router.resolve(path + suffix)).name).toBe('home');
  }
  expect(safeTarget(router.resolve('/projects/' + treeId))).toEqual({
    name: 'project',
    params: { projectId: treeId },
  });
});

it('offers setup only at the unclaimed local entry and finishes without login', async () => {
  const { page, fill, router, calls } = await fixture('/register?redirect=bad', { local: true });
  expect(router.currentRoute.value.fullPath).toBe('/setup');
  expect(page.get('h1').text()).toBe(title.setup);
  const key = random(),
    password = random();
  await fill('setup-code', key);
  await fill('email', addr);
  await fill('password', password);
  await fill('password-confirm', password);
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(calls).toHaveLength(1);
  expect(router.currentRoute.value.fullPath).toBe('/login');
  expect(page.text()).toContain('已创建');
  expect((page.get('#password').element as HTMLInputElement).value).toBe('');
  expect(page.html()).not.toContain(key);
});

it('keeps local setup off public routes and does not leak anonymous failure details', async () => {
  const secret = random();
  const { page, fill, router, calls } = await fixture('/setup', {
    post: async () => Response.json({ code: 'LOGIN_FAILED', message: secret }, { status: 401 }),
  });
  expect(router.currentRoute.value.path).toBe('/login');
  expect(page.text()).not.toContain('初始化');
  const remember = page.get<HTMLInputElement>('input[type=checkbox]');
  expect(remember.element.checked).toBe(true);
  expect(page.text()).toContain('90 天');
  await remember.setValue(false);
  expect(page.text()).toContain('30 分钟');
  await fill('email', addr);
  await fill('password', secret);
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(JSON.parse(String(calls[0].body)).remember).toBe(false);
  expect(page.get('[role=alert]').text()).toContain('邮箱或密码错误');
  expect(page.get('[role=alert]').text()).not.toContain(secret);
  expect(document.activeElement).toBe(page.get('[role=alert]').element);
});

it.each([true, false])(
  'keeps offline admin recovery visible from login when ordinary access is closed=%s',
  async (closed) => {
    const { page, router, calls } = await fixture('/login', { closed });
    await page.get('a[href="/recover"]').trigger('click');
    await flushPromises();
    expect(router.currentRoute.value.path).toBe('/recover');
    expect(page.text()).toContain('管理员如果忘记密码，请先在运行 Curio 的电脑上停止服务');
    expect(page.text()).toContain('重置管理员密码');
    expect(page.find('form').exists()).toBe(!closed);
    expect(page.find('#recovery-code').exists()).toBe(!closed);
    expect(page.text().includes('15 分钟内有效')).toBe(!closed);
    await page.get('a[href="/login"]').trigger('click');
    await flushPromises();
    expect(router.currentRoute.value.path).toBe('/login');
    expect(calls).toHaveLength(0);
  },
);

it.each(['register', 'recover'])(
  'suppresses closed ordinary %s and preserves administrator access',
  async (path) => {
    const { page, router } = await fixture('/' + path, { closed: true });
    expect(page.find('form').exists()).toBe(false);
    expect(page.text()).toContain('管理员暂未开放普通用户注册和登录');
    await router.push('/login');
    expect(page.find('#password').exists()).toBe(true);
    expect(page.find('a[href="/register"]').exists()).toBe(false);
  },
);

it('validates locally, focuses the first invalid field, and exposes one secret at a time', async () => {
  const { page, calls, fill } = await fixture('/register');
  await page.get('form').trigger('submit');
  expect(calls).toHaveLength(0);
  expect(document.activeElement).toBe(page.get('#email').element);
  const p = random();
  await fill('password', p);
  await fill('password-confirm', p + 'x');
  await page.get('#password-confirm').trigger('blur');
  expect(page.text()).toContain('两次输入的密码不一致');
  await page.get('button[aria-controls=password]').trigger('click');
  expect(page.get('#password').attributes('type')).toBe('text');
  expect(page.get('#password-confirm').attributes('type')).toBe('password');
  const event = new KeyboardEvent('keydown', {
    key: 'Enter',
    isComposing: true,
    cancelable: true,
    bubbles: true,
  });
  page.get('#password').element.dispatchEvent(event);
  expect(event.defaultPrevented).toBe(true);
});

it('handles 202 once without retaining the invitation or password', async () => {
  let release!: (result: Response) => void;
  const { page, fill, calls, router } = await fixture('/register', {
    post: () =>
      new Promise((r) => {
        release = r;
      }),
  });
  const code = random(),
    password = random().slice(0, 8);
  await fill('email', addr.toUpperCase());
  await fill('password', password);
  await fill('password-confirm', password);
  await fill('invite-code', code);
  await page.get('form').trigger('submit');
  await page.get('form').trigger('submit');
  expect(calls).toHaveLength(1);
  expect(JSON.parse(String(calls[0].body)).email).toBe(addr);
  release(Response.json({ state: 'provisioning' }, { status: 202 }));
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe('/login');
  expect(page.text()).toContain('正在准备你的工作区');
  expect(page.find('#invite-code').exists()).toBe(false);
  for (const secret of [code, password]) {
    expect(JSON.stringify(history.state)).not.toContain(secret);
    expect(JSON.stringify(localStorage)).not.toContain(secret);
    expect(JSON.stringify(sessionStorage)).not.toContain(secret);
  }
});

it('requires an explicit check for unknown recovery and never replays its POST', async () => {
  const { page, fill, calls } = await fixture('/recover', {
    post: async () => {
      throw new TypeError();
    },
  });
  const p = random();
  await fill('email', addr);
  await fill('password', p);
  await fill('password-confirm', p);
  await fill('recovery-code', random());
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(page.text()).toContain('尝试用新密码登录');
  expect(page.get<HTMLInputElement>('#recovery-code').element.value).toBe('');
  expect(page.get('fieldset').attributes('disabled')).toBeDefined();
  await page.get('form').trigger('submit');
  await page.get('form button.min-h-11').trigger('click');
  await flushPromises();
  expect(calls).toHaveLength(1);
});

it('preserves the server retry delay for rate limited attempts', async () => {
  const { page, fill } = await fixture('/login', {
    post: async () =>
      Response.json({ code: 'RATE_LIMITED' }, { status: 429, headers: { 'Retry-After': '45' } }),
  });
  await fill('email', addr);
  await fill('password', random());
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(page.get('[role=alert]').text()).toContain('45 秒');
});
