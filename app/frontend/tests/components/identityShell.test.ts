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

const anonymous = {
  state: 'anonymous',
  entry: 'public',
  csrf_token: 'synthetic-csrf',
  user_access_enabled: false,
};

function start(pinia = createPinia()) {
  const router = createRouter({ history: createMemoryHistory(), routes });
  router.options.history.push(location.pathname + location.search);
  guardIdentity(router, useAuthStore(pinia));
  return mount(App, { global: { plugins: [pinia, router] } });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('has no inline scripts, inline event handlers or preference reads before startup', () => {
  const html = readFileSync(resolve(__dirname, '../../index.html'), 'utf8');
  expect(html).not.toMatch(/localStorage|sessionStorage|unsafe-inline|\son\w+=/);
  const page = new DOMParser().parseFromString(html, 'text/html');
  for (const script of page.scripts) expect(script.src).toBeTruthy();
});

it('coalesces session reads, stays private on deep links, and permits explicit retry', async () => {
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
  expect(wrapper.text()).toContain('正在确认');
  await useAuthStore(pinia).check();
  await flushPromises();
  expect(wrapper.get('[role="alert"]').text()).toContain('无法确认');
  expect(fetch).toHaveBeenCalledTimes(1);
  await wrapper.get('button').trigger('click');
  await flushPromises();
  expect(wrapper.text()).toContain('请登录');
  expect(fetch).toHaveBeenCalledTimes(2);
  for (const [path, params] of fetch.mock.calls) {
    expect(path).toBe('/api/v1/auth/session');
    expect(params).toMatchObject({
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
    });
  }
  expect(reads).not.toHaveBeenCalled();
  expect(socket).not.toHaveBeenCalled();
  expect(events).not.toHaveBeenCalled();
  expect(wrapper.text()).not.toContain(anonymous.csrf_token);
  wrapper.unmount();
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
  expect(wrapper.get('[role="alert"]').text()).toContain('无法确认');
  expect(wrapper.text()).not.toContain('初始化');
  wrapper.unmount();
});
