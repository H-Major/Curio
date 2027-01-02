import { flushPromises, mount } from '@vue/test-utils';
import { h, provide } from 'vue';
import { afterEach, expect, it, vi } from 'vitest';
import { useMachines } from '@/remote/connection';
import { controlsKey } from '@/remote/controller';
import { Gateway, RemoteError, version } from '@/remote/protocol';
import { newerRelay, possibleMismatch } from '@/remote/upgrade';
import { provideClientUpdates } from '@/composables/useClientUpdates';
import ClientUpdatePrompt from '@/components/modals/ClientUpdatePrompt.vue';
import { responseError } from '@/api/errors';
import { useAuthStore } from '@/stores/auth';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { clearToasts, useToasts } from '@/lib/toast';
import { workspacePinia } from './workspaceAccount';

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

it('按数字比较中转版本，排除凭据、离线、名额与未知版本', () => {
  expect(newerRelay('v0.10.0', '0.9.12')).toBe(true);
  for (const v of ['0.9.12', '0.8.90', 'next', '0.99.0-beta', null])
    expect(newerRelay(v, '0.9.12')).toBe(false);
  for (const code of [
    'HOST_UNAVAILABLE',
    'BUSY',
    'LOGIN_INVALID',
    'ADMISSION_DENIED',
    'RATE_LIMITED',
  ])
    expect(possibleMismatch(new RemoteError(503, code))).toBe(false);
  expect(possibleMismatch(new RemoteError(503, 'SIGNAL_UNAVAILABLE'))).toBe(true);
});

it.each([
  'available',
  'downloading',
  'ready',
  'missing',
  'failed',
  'waiting',
  'signal',
  'timeout',
  'offline',
])('主动连接不兼容后按真实检查结果引导更新 · %s', async (phase) => {
  const pinia = workspacePinia();
  const server = new MockCurioServer({ persist: false });
  setTransportForTest(server, pinia);
  const auth = useAuthStore(pinia);
  if (auth.view?.state !== 'authenticated') throw Error();
  auth.view.permissions.push('host.update');
  const original = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  const initial = {
    revision: 1,
    phase: 'idle',
    actions: ['check'],
    checking: false,
    candidate: null,
  };
  const update = vi.spyOn(auth.client, 'clientUpdate').mockImplementation(async (path, body) => {
    if (path === '/check' && !(body as { automatic?: boolean })?.automatic) {
      if (phase === 'failed') throw Error();
      if (phase === 'missing') return initial;
      return {
        ...initial,
        revision: 2,
        phase: ['signal', 'timeout'].includes(phase) ? 'available' : phase,
        actions: ['check', 'download'],
        candidate: { candidate_id: 'asset', version: '88.0.0', size_bytes: 100 },
        download: { received_bytes: 60 },
      };
    }
    return initial;
  });
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) =>
      Response.json(
        url.endsWith('/state')
          ? {
              enabled: true,
              origin: 'https://example.invalid',
              account: { login_id: 'login', site_id: 'site', relay_account_id: 'account' },
            }
          : { version: { app_version: '90.0.0' } },
      ),
    ),
  );
  vi.spyOn(Gateway.prototype, 'events').mockReturnValue({} as WebSocket);
  vi.spyOn(Gateway.prototype, 'release').mockResolvedValue(undefined);
  vi.spyOn(Gateway.prototype, 'call').mockImplementation(async function (this: Gateway, path) {
    if (path === '/machines') return { items: [], signal_ready: phase !== 'signal' };
    return {
      view_id: this.view,
      link_id: 'a',
      machine_id: 'a',
      state:
        phase === 'timeout'
          ? 'connecting'
          : ['waiting', 'offline'].includes(phase)
            ? phase
            : 'incompatible',
      peer_version: { ...version, api_protocol_major: 2 },
    };
  });
  let machines!: ReturnType<typeof useMachines>;
  const app = mount(
    {
      setup() {
        machines = useMachines(undefined, () => {});
        provide(controlsKey, { node: machines.node, name: () => '', picker: () => {} });
        provideClientUpdates(() => false);
        return () => h(ClientUpdatePrompt);
      },
    },
    { global: { plugins: [pinia] } },
  );
  try {
    await flushPromises();
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    if (phase === 'signal') machines.node?.checkSignal?.(() => true);
    else machines.open({ machine_id: 'a', name: 'A', platform: 'linux' });
    if (['waiting', 'offline', 'signal', 'timeout'].includes(phase)) {
      await vi.advanceTimersByTimeAsync(16000);
      if (['waiting', 'offline'].includes(phase)) {
        expect(update).not.toHaveBeenCalledWith('/check', {});
        expect(document.querySelector('dialog')).toBeNull();
        return;
      }
    }
    await flushPromises();
    expect(update).toHaveBeenCalledWith('/check', {});
    const dialog = document.querySelector('dialog')!;
    const buttons = [...dialog.querySelectorAll('button')];
    const action = buttons.at(-1)!;
    if (['available', 'signal', 'timeout'].includes(phase)) {
      expect(action.textContent).toContain('下载更新');
      action.click();
      expect(update).toHaveBeenCalledWith('/download', { candidate_id: 'asset' });
    } else if (phase === 'downloading') {
      expect(dialog.textContent).toContain('60%');
      expect(buttons).toHaveLength(1);
      action.click();
      expect(update).toHaveBeenCalledTimes(2);
    } else if (phase === 'ready') {
      action.click();
      expect(update).toHaveBeenCalledWith('/prepare', { candidate_id: 'asset' });
    } else {
      expect(action.textContent).toContain('重新检查');
      expect(dialog.textContent?.includes('暂未发现')).toBe(phase === 'missing');
      buttons[0]!.click();
      expect(machines.tabs).toHaveLength(0);
    }
    await flushPromises();
    expect(document.querySelector('dialog')).toBeNull();
  } finally {
    app.unmount();
    server.clearAllTimers();
    HTMLDialogElement.prototype.showModal = original;
  }
});

it.each(['/prepare', '/install'])('其他窗口已经开始安装时静默同步 · %s', async (path) => {
  const pinia = workspacePinia();
  const server = new MockCurioServer({ persist: false });
  setTransportForTest(server, pinia);
  const auth = useAuthStore(pinia);
  if (auth.view?.state !== 'authenticated') throw Error();
  auth.view.permissions.push('host.update');
  let snapshot = {
    revision: 1,
    phase: 'ready',
    actions: ['prepare'],
    checking: true,
    candidate: { candidate_id: 'asset', version: '88.0.0', size_bytes: 100 },
  };
  const update = vi.spyOn(auth.client, 'clientUpdate').mockImplementation(async (suffix) => {
    if (suffix === path) {
      snapshot = { ...snapshot, revision: 2, phase: 'preparing', actions: [], checking: false };
      throw responseError(409, { code: 'STATE_CONFLICT' });
    }
    if (suffix === '/prepare') {
      return {
        candidate_id: 'asset',
        confirmation_id: 'confirmation',
        expires_at: new Date(Date.now() + 120_000).toISOString(),
      };
    }
    return snapshot;
  });
  let updates!: ReturnType<typeof provideClientUpdates>;
  const app = mount(
    {
      setup() {
        updates = provideClientUpdates(() => false);
        return () => h('div');
      },
    },
    { global: { plugins: [pinia] } },
  );
  try {
    clearToasts();
    await flushPromises();
    updates.primary();
    await flushPromises();
    if (path === '/install') {
      expect(updates.consent.value?.confirmation_id).toBe('confirmation');
      updates.confirm();
      await flushPromises();
    }
    expect(update.mock.calls.filter(([suffix]) => suffix === path)).toHaveLength(1);
    expect(updates.state.value?.phase).toBe('preparing');
    expect(updates.warning.value).toBe('');
    expect(useToasts().items).toHaveLength(0);
  } finally {
    app.unmount();
    server.clearAllTimers();
    clearToasts();
  }
});
