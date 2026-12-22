import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia } from 'pinia';
import { afterEach, expect, it, vi } from 'vitest';
import App from '@/App.vue';
import { createMemoryHistory, createRouter } from 'vue-router';
import { routes } from '@/router';
import { guardIdentity } from '@/router/identity';
import { useAuthStore } from '@/stores/auth';

const html = readFileSync(resolve(__dirname, '../../index.html'), 'utf8');
const anonymous = {
  state: 'anonymous',
  entry: 'public',
  csrf_token: 'synthetic-csrf',
  user_access_enabled: false,
};

function start(pinia = createPinia(), records = routes) {
  document.body.innerHTML = new DOMParser().parseFromString(html, 'text/html').body.innerHTML;
  const router = createRouter({ history: createMemoryHistory(), routes: records });
  router.options.history.push(location.pathname + location.search);
  guardIdentity(router, useAuthStore(pinia));
  return mount(App, { global: { plugins: [pinia, router] } });
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('has no inline scripts, inline event handlers or preference reads before startup', () => {
  expect(html).not.toMatch(/localStorage|sessionStorage|unsafe-inline|\son\w+=/);
  const page = new DOMParser().parseFromString(html, 'text/html');
  for (const script of page.scripts) expect(script.src).toBeTruthy();
});

it('coalesces session reads and recovers deep links without prompting on a transient failure', async () => {
  history.replaceState(null, '', '/trees/one/branches/two?draft=three');
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json(anonymous));
  const socket = vi.fn();
  const events = vi.fn();
  const reads = vi.spyOn(Storage.prototype, 'getItem');
  vi.stubGlobal('fetch', fetch);
  vi.stubGlobal('WebSocket', socket);
  vi.stubGlobal('EventSource', events);
  const pinia = createPinia();
  const wrapper = start(pinia);
  const startup = document.getElementById('startup')!;
  expect(startup.hidden).toBe(false);
  expect(wrapper.find('[role="status"]').exists()).toBe(false);
  await useAuthStore(pinia).check();
  await flushPromises();
  expect(wrapper.find('[role="alert"],button').exists()).toBe(false);
  expect(startup.hidden).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(1);
  window.dispatchEvent(new Event('online'));
  await flushPromises();
  expect(wrapper.find('form #password').exists()).toBe(true);
  expect(startup.hidden).toBe(true);
  expect(fetch).toHaveBeenCalledTimes(2);
  for (const [path, params] of fetch.mock.calls) {
    expect(path).toBe('/api/v1/auth/session');
    expect(params).toMatchObject({
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
    });
  }
  expect(reads.mock.calls.some(([key]) => key.startsWith('curio.account.'))).toBe(false);
  expect(socket).not.toHaveBeenCalled();
  expect(events).not.toHaveBeenCalled();
  expect(wrapper.text()).not.toContain(anonymous.csrf_token);
  wrapper.unmount();
});

it('keeps the canvas while automatically recovering a failed route import', async () => {
  history.replaceState(null, '', '/app');
  const expires = new Date(Date.now() + 600_000).toISOString();
  const signedIn = {
    ...anonymous,
    state: 'authenticated',
    user: { id: 'a', role: 'admin', email: 'a@example.invalid' },
    permissions: ['workspace'],
    session: {
      id: 'device',
      remember: true,
      access_expires_at: expires,
      idle_expires_at: expires,
      absolute_expires_at: expires,
      reauth_until: expires,
    },
  };
  let verify!: (response: Response) => void;
  const session = new Promise<Response>((resolve) => (verify = resolve));
  vi.stubGlobal('fetch', vi.fn().mockReturnValue(session));
  const shell = vi.fn(() => ({ default: { template: '<div>private</div>' } }));
  vi.doMock('@/Workspace.vue', shell);
  let reject!: (error: Error) => void;
  const route = new Promise<never>((_, fail) => (reject = fail));
  const load = vi.fn(() => route);
  const wrapper = start(createPinia(), [{ path: '/app', name: 'home', component: load }]);
  const startup = document.getElementById('startup')!;
  try {
    await flushPromises();
    expect(shell).not.toHaveBeenCalled();
    expect(load).not.toHaveBeenCalled();
    verify(Response.json(signedIn));
    await vi.waitFor(() => expect(shell).toHaveBeenCalledOnce());
    expect(load).toHaveBeenCalledOnce();
    expect(startup.hidden).toBe(false);
    expect(wrapper.text()).not.toContain('private');
    // Vue Router logs the rejected import as both an error and a startup warning.
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    reject(new Error('unavailable'));
    await flushPromises();
    expect(startup.hidden).toBe(false);
    expect(wrapper.find('[role="alert"],button').exists()).toBe(false);
    expect(load.mock.calls.length).toBeGreaterThan(1);
  } finally {
    wrapper.unmount();
    vi.doUnmock('@/Workspace.vue');
  }
});

it.each([
  { ...anonymous, state: 'authenticated' },
  { ...anonymous, state: 'refresh_required' },
  { ...anonymous, state: 'refresh_required', session: { id: 'old', remember: true } },
  { ...anonymous, user: { id: 'stale' } },
  { ...anonymous, setup_required: true },
  { ...anonymous, csrf_token: null },
  { ...anonymous, entry: 'remote' },
])('fails closed on inconsistent session response %o', async (value) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(value)));
  const wrapper = start();
  await flushPromises();
  expect(wrapper.find('[role="alert"],button').exists()).toBe(false);
  expect(wrapper.text()).not.toContain('初始化');
  wrapper.unmount();
});
