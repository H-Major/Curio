import { mobileViewport } from './mobileViewport';
/// <reference types="vitest/jsdom" />
import { readFileSync } from 'node:fs';
import { createPinia, disposePinia, setActivePinia } from 'pinia';
import { ref } from 'vue';
import { it, expect, vi, afterEach, onTestFinished } from 'vitest';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';
import { useAuthStore } from '@/stores/auth';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest, getApiClient, getWsClient } from '@/api/transport';
import { attachMachine, checkedBase, type MachineEndpoint } from '@/remote/scope';
import { useCommandRecovery } from '@/lib/commandRecovery';
import type { Controls } from '@/remote/controller';
import { RemoteError, validVersion } from '@/remote/protocol';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { useDevicePreferences } from '@/lib/devicePreferences';
import { workspacePinia } from './workspaceAccount';

const machine = (id: string) => {
  const pinia = createPinia();
  const endpoint: MachineEndpoint = {
    base: checkedBase('/relay/v1/links/' + id + '/api/v1'),
    view: 'page',
    namespace: ['portal', null, 'https://example.invalid', 'site', 'account', id],
    library: 'same',
    session: {
      entry: 'public',
      state: 'authenticated',
      csrf_token: 'csrf',
      user_access_enabled: false,
      user: { id: 'owner', role: 'admin', email: '' },
      permissions: ['workspace'],
      session: {
        id: 'web',
        remember: false,
        access_expires_at: '',
        idle_expires_at: '',
        absolute_expires_at: '',
        reauth_until: '',
      },
    },
    active: ref(true),
    available: ref(true),
    activity: ref(),
    renew: vi.fn(),
    revoke: vi.fn(),
    changed: vi.fn(),
  };
  attachMachine(pinia, endpoint);
  const mock = new MockCurioServer({ persist: false });
  setTransportForTest(mock, pinia);
  const projects = useProjectStore(pinia);
  const trees = useTreeStore(pinia);
  return {
    pinia,
    endpoint,
    projects,
    trees,
    mock,
    recovery: useCommandRecovery(pinia),
    dispose() {
      useRunStore(pinia).disposeWs();
      mock.clearAllTimers();
      projects.dispose();
      disposePinia(pinia);
    },
  };
};
afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  sessionStorage.clear();
});

it('agrees with the wire version corpus', () => {
  const cases = JSON.parse(readFileSync('../remote/protocol/versions.json', 'utf8'));
  for (const sample of cases) expect(validVersion(sample.value)).toBe(sample.valid);
  expect(() => checkedBase('https://example.invalid/api/v1')).toThrow();
});

it('isolates concurrent directory reads, command recovery and subscription teardown across equal IDs', async () => {
  const a = machine('a'),
    b = machine('b');
  try {
    const readA = vi.spyOn(a.mock.api, 'listProjects');
    const readB = vi.spyOn(b.mock.api, 'listProjects');
    const first = a.projects.refresh();
    setActivePinia(b.pinia);
    await Promise.all([first, b.projects.refresh()]);
    expect(readA).toHaveBeenCalledTimes(1);
    expect(readB).toHaveBeenCalledTimes(1);
    expect(getApiClient(a.pinia)).not.toBe(getApiClient(b.pinia));
    expect(getWsClient(a.pinia)).not.toBe(getWsClient(b.pinia));
    a.projects.libraryId = b.projects.libraryId = 'same';
    const ticket = { operation: 'questions' as const, key: 'question_' + crypto.randomUUID() };
    const second = { ...ticket, key: 'question_' + crypto.randomUUID() };
    const clear = a.recovery.trackCommand(ticket, 'branch');
    b.recovery.trackCommand(second, 'branch');
    expect(a.recovery.pendingCommand('branch')).toEqual(ticket);
    clear();
    expect(b.recovery.pendingCommand('branch')).toEqual(second);
    const device = useDevicePreferences(a.pinia);
    device.write('curio.layout', 'a');
    expect(useDevicePreferences(b.pinia).read('curio.layout')).toBeNull();
    reloadLibrary(a.pinia);
    expect(a.endpoint.changed).toHaveBeenCalledOnce();
    expect(b.endpoint.changed).not.toHaveBeenCalled();
  } finally {
    a.dispose();
    b.dispose();
  }
});

async function remoteAnswer() {
  const { createApp } = await import('vue');
  const { createMemoryHistory, createRouter } = await import('vue-router');
  const { flushPromises } = await import('@vue/test-utils');
  const { useWorkspace } = await import('@/composables/useWorkspace');
  const { endpoint, pinia, mock, dispose } = machine('a');
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ name: 'branch', path: '/trees/:treeId/branches/:branchId', component: {} }],
  });
  const id = 'b-root';
  await router.push('/trees/tree-recursion/branches/' + id);
  const settings = useSettingsStore(pinia);
  await settings.init();
  await settings.confirmChoice('codex', 'gpt-6-luna', 'low');
  const branches = useBranchStore(pinia);
  const runs = useRunStore(pinia);
  let silent = false;
  const listen = mock.ws.onEvent;
  vi.spyOn(mock.ws, 'onEvent').mockImplementation((receive) =>
    listen((event) => {
      if (!silent) receive(event);
    }),
  );
  const app = createApp({
    setup() {
      useWorkspace(() => {});
      return () => null;
    },
  });
  app.use(pinia).use(router).mount(document.createElement('div'));
  onTestFinished(() => {
    app.unmount();
    dispose();
    vi.useRealTimers();
  });
  await flushPromises();
  await branches.loadBranch(id);
  branches.setViewMounted(true);
  await flushPromises();
  vi.useFakeTimers();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  branches.setDraft(id, '检查断线恢复');
  await branches.submitQuestion(id);
  await flushPromises();
  const run = runs.activeRunIdByBranch[id];
  expect(run).toBeTruthy();
  branches.setDraft(id, '下一问草稿');
  return {
    endpoint,
    id,
    run,
    runs,
    branches,
    mock,
    submit,
    mute(value: boolean) {
      silent = value;
    },
  };
}

it.each(['link', 'background', 'hidden', 'online', 'silent'])(
  'restores remote answers without replaying the question · %s',
  async (scenario) => {
    const { endpoint, id, run, runs, branches, mock, submit, mute } = await remoteAnswer();
    const connect = vi.spyOn(mock.ws, 'connect');
    if (scenario !== 'online' && scenario !== 'silent') {
      endpoint.available.value = false;
      expect(mock.ws.getState()).toBe('disconnected');
    } else mute(true);
    await vi.advanceTimersByTimeAsync(5000);
    expect(mock.state.runs[run].status).toBe('completed');
    expect(runs.getActiveRunForBranch(id)?.run_id).toBe(run);
    const read = vi.spyOn(mock.api, 'getRun');
    const sync = vi.spyOn(mock.api, 'syncBranch');
    if (scenario === 'silent') {
      await vi.advanceTimersByTimeAsync(24_000);
      expect(read).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(1500);
    } else {
      mute(false);
      if (scenario === 'background') {
        window.dispatchEvent(new Event('pagehide'));
        window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
        expect(connect).not.toHaveBeenCalled();
      }
      if (scenario === 'hidden') {
        const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
        document.dispatchEvent(new Event('visibilitychange'));
        endpoint.available.value = true;
        expect(connect).not.toHaveBeenCalled();
        visibility.mockReturnValue('visible');
        document.dispatchEvent(new Event('visibilitychange'));
      } else {
        endpoint.available.value = true;
      }
      if (scenario !== 'link') window.dispatchEvent(new Event('online'));
      await vi.advanceTimersByTimeAsync(60);
      expect(connect).toHaveBeenCalledOnce();
      expect(mock.ws.getState()).toBe('connected');
    }
    expect(runs.getActiveRunForBranch(id)).toBeNull();
    expect(runs.runsById[run].text).toBe(mock.state.runs[run].text);
    expect(branches.branchesById[id].turns.at(-1)?.answer_versions.at(-1)?.status).toBe(
      'completed',
    );
    expect(branches.getDraft(id)).toBe('下一问草稿');
    expect(submit).toHaveBeenCalledOnce();
    expect(sync).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(35_000);
    expect(read).toHaveBeenCalledOnce();
  },
);

it('recovers a stalled stream only when the server has advanced, then receives live events', async () => {
  const { id, run, runs, mock, endpoint } = await remoteAnswer();
  mock.clearAllTimers();
  const reconnect = vi.spyOn(mock.ws, 'reconnect');
  const server = mock.state.runs[run];
  await vi.advanceTimersByTimeAsync(30_000);
  expect(reconnect).not.toHaveBeenCalled();
  server.text += '漏掉的内容';
  server.seq++;
  await vi.advanceTimersByTimeAsync(30_000);
  expect(reconnect).toHaveBeenCalledOnce();
  expect(runs.runsById[run].text).toBe(server.text);
  mock.emitRawWsEvent({
    type: 'run.delta',
    branch_id: id,
    run_id: run,
    seq: server.seq + 1,
    delta: '新片段',
  });
  expect(runs.runsById[run].text).toBe(server.text + '新片段');
  const read = vi.spyOn(mock.api, 'getRun');
  endpoint.active.value = false;
  await vi.advanceTimersByTimeAsync(60_000);
  expect(read).not.toHaveBeenCalled();
});

it('issues same-origin remote requests with view and target library while preventing host operations', async () => {
  const source = machine('c');
  try {
    const auth = useAuthStore(source.pinia);
    await auth.client.authorized('POST', async (headers) => {
      expect(headers.get('X-Library-Id')).toBe('same');
      expect(headers.get('X-Curio-View')).toBe('page');
      expect(headers.get('X-Session-Id')).toBe('web');
    });
    expect(() => auth.client.clientUpdate()).toThrow();
  } finally {
    source.dispose();
  }
});

it('rebinds only the same machine and library after a lost link and retires late callbacks', async () => {
  const { createApp, h } = await import('vue');
  const { useMachines } = await import('@/remote/connection');
  const { Gateway, version } = await import('@/remote/protocol');
  const machine = { machine_id: 'a', name: 'first', platform: 'linux' };
  const login = {
    login_id: 'owner',
    site_id: 'site',
    relay_account_id: 'account',
    username: 'Test_User',
    expires_at: '2099-01-01T00:00:00Z',
    csrf_token: 'csrf',
    mode: 'none',
  };
  let receive!: (name: string, data: unknown) => void;
  vi.spyOn(Gateway.prototype, 'events').mockImplementation((handler) => {
    receive = handler;
    return {} as WebSocket;
  });
  let id = 0;
  const mutations: string[] = [];
  const link = () => ({
    link_id: 'link-' + id,
    machine_id: 'a',
    view_id: 'tab',
    state: 'ready',
    peer_version: version,
  });
  vi.spyOn(Gateway.prototype, 'call').mockImplementation(async function (
    this: InstanceType<typeof Gateway>,
    path: string,
    method = 'GET',
  ) {
    if (method !== 'GET') mutations.push(method + ' ' + path);
    if (path === '/machines') return { items: [machine] };
    if (path === '/links') {
      id++;
      return { ...link(), view_id: this.view };
    }
    if (path.endsWith('/workspace'))
      return {
        machine,
        user: { id: 'owner', role: 'admin', email: '' },
        library_id: 'library',
        permissions: ['workspace'],
      };
    throw Error(path);
  });
  let shell!: ReturnType<typeof useMachines>;
  const app = createApp({
    setup() {
      shell = useMachines({ base: '/relay/v1', login }, () => {});
      return () => h('div');
    },
  });
  app.use(createPinia()).mount(document.createElement('div'));
  try {
    await vi.waitFor(() => expect(shell.tabs[0]?.endpoint).toBeTruthy());
    const first = shell.tabs[0]!;
    const endpoint = first.endpoint!;
    const old = first.link!;
    shell.open(machine);
    expect(shell.tabs.length).toBe(1);
    receive('link.changed', { ...old, state: 'offline' });
    expect(endpoint.available.value).toBe(false);
    receive('machine.upsert', machine);
    await vi.waitFor(() => expect(endpoint.available.value).toBe(true));
    expect(first.endpoint).toBe(endpoint);
    expect(endpoint.base).toBe('/relay/v1/links/link-2/api/v1');
    receive('link.changed', { ...old, state: 'closed' });
    expect(shell.tabs.length).toBe(1);
    expect(mutations).toEqual(['POST /links', 'POST /links']);
  } finally {
    app.unmount();
  }
});

it('rejects cross-machine bundle substitution and refreshes a missing manifest once', async () => {
  const { checkBundle, loadBundle } = await import('@/remote/bundle');
  const { Gateway, RemoteError, version } = await import('@/remote/protocol');
  const link = {
    machine_id: 'a',
    link_id: 'a',
    view_id: 'view',
    state: 'ready' as const,
    renderer: 'host' as const,
    peer_version: { ...version, api_protocol_major: 2 },
    build_id: 'build',
    projection_id: 'projection',
  };
  const bundle = {
    mount: 1,
    api_protocol_major: 2,
    build_id: 'build',
    projection_id: 'projection',
    entry: 'assets/page.js',
    styles: [],
    assets: [{ path: 'assets/page.js', mime: 'text/javascript', size: 1 }],
  };
  expect(() => checkBundle(link, bundle)).not.toThrow();
  for (const invalid of [
    { build_id: 'other' },
    { projection_id: 'other' },
    { api_protocol_major: 1 },
    { entry: '../index.js' },
  ]) {
    expect(() => checkBundle(link, { ...bundle, ...invalid })).toThrow();
  }
  const g = new Gateway(
    '/relay/v1',
    { id: 'a', csrf: 'csrf', expires: '' },
    {
      site_id: 's',
      login_id: 'l',
      relay_account_id: 'a',
      username: 'Test_User',
      mode: 'none',
      expires_at: '',
    },
    [],
  );
  const calls = vi.spyOn(g, 'call').mockRejectedValue(new RemoteError(404, ''));
  await expect(
    loadBundle(g, link, document.createElement('div').attachShadow({ mode: 'open' }), () => true),
  ).rejects.toMatchObject({ status: 404 });
  expect(calls).toHaveBeenCalledTimes(2);
});

it('binds the public compatibility bridge to the target and its lifetime', async () => {
  const { portalBridge } = await import('@/remote/bridge');
  const { version } = await import('@/remote/protocol');
  const { endpoint, dispose } = machine('a');
  const tab: import('@/remote/connection').Tab = {
    id: 'a',
    name: 'A',
    endpoint,
    link: {
      link_id: 'a',
      view_id: 'page',
      machine_id: 'a',
      state: 'ready',
      renderer: 'host',
      peer_version: { ...version, api_protocol_major: 2 },
    },
    info: {
      machine: { machine_id: 'a', name: 'A', platform: 'linux' },
      user: endpoint.session.user,
      library_id: 'same',
      management_revision: 1,
      permissions: ['workspace'],
    },
    activity: ref(),
    busy: false,
    error: '',
    generation: 1,
    attempts: 0,
  };
  const lifetime = new AbortController();
  const api = portalBridge(
    tab,
    { name: () => tab.name, picker: vi.fn(), close: vi.fn() },
    lifetime.signal,
  );
  const send = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}'));
  try {
    expect(api.version).toBe(1);
    expect(api.apiMajor).toBe(2);
    expect((await api.workspace()).library_id).toBe('same');
    await api.request('/projects-v2', { method: 'POST', headers: { 'X-Curio-View': 'wrong' } });
    expect(send.mock.calls[0]![0]).toBe('/relay/v1/links/a/api/v1/projects-v2');
    const headers = send.mock.calls[0]![1]!.headers as Headers;
    expect(headers.get('X-Curio-View')).toBe('page');
    expect(headers.get('X-CSRF-Token')).toBe('csrf');
    expect(headers.get('X-Library-Id')).toBe('same');
    await expect(api.request('/../session')).rejects.toThrow();
    lifetime.abort();
    await expect(api.request('/projects')).rejects.toMatchObject({ name: 'AbortError' });
    expect(send).toHaveBeenCalledTimes(1);
  } finally {
    dispose();
  }
});
it('waits for gateway auth before resolving the bridge socket, delivering frames in order', async () => {
  const { portalBridge } = await import('@/remote/bridge');
  const { version } = await import('@/remote/protocol');
  const { endpoint, dispose } = machine('s');
  const tab: import('@/remote/connection').Tab = {
    id: 's',
    name: 'S',
    endpoint,
    link: {
      link_id: 's',
      view_id: 'page',
      machine_id: 's',
      state: 'ready',
      renderer: 'host',
      peer_version: { ...version, api_protocol_major: 2 },
    },
    activity: endpoint.activity,
    busy: false,
    error: '',
    generation: 1,
    attempts: 0,
  };
  const lifetime = new AbortController();
  const api = portalBridge(tab, { name: () => tab.name, picker: vi.fn() }, lifetime.signal);
  const send = vi.fn(),
    close = vi.fn(),
    received = vi.fn(),
    resolved = vi.fn();
  const fake = { send, close, onopen: () => {}, onmessage: (_e: { data: string }) => {} };
  vi.stubGlobal(
    'WebSocket',
    vi.fn(() => fake),
  );
  try {
    const promise = api.openSocket(received, vi.fn());
    void promise.then(resolved);
    fake.onopen();
    expect(JSON.parse(send.mock.calls[0][0])).toMatchObject({
      type: 'auth',
      view_id: 'page',
      library_id: 'same',
    });
    await Promise.resolve();
    expect(resolved).not.toHaveBeenCalled();
    fake.onmessage({ data: JSON.stringify({ type: 'auth.ok', library_id: 'same' }) });
    const socket = await promise;
    const texts = ['{"type":"machine.activity","revision":3}', '{"type":"subscribed"}'];
    for (const data of texts) fake.onmessage({ data });
    expect(received.mock.calls.map(([s]) => s)).toEqual(texts);
    expect(endpoint.activity.value?.revision).toBe(3);
    socket.send('hello');
    expect(send).toHaveBeenCalledWith('hello');
    lifetime.abort();
    expect(close).toHaveBeenCalledOnce();
  } finally {
    vi.unstubAllGlobals();
    dispose();
  }
});

it('扫码登录按到期时间换码，收回入站或关闭弹窗后停止刷新', async () => {
  const { mount } = await import('@vue/test-utils');
  const { controlsKey } = await import('@/remote/controller');
  const { default: BrowserConnectDialog } = await import('@/remote/BrowserConnectDialog.vue');
  const state = ref({
    origin: 'https://relay.example.org',
    enabled: true,
    allow_inbound: true,
    policy: { relay: true },
    account: { login_id: 'current' },
  });
  const request = vi.fn(async () => ({
    code: 'a'.repeat(43),
    expires_at: new Date(Date.now() + 60_000).toISOString(),
  }));
  const original = HTMLDialogElement.prototype.showModal;
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
    HTMLDialogElement.prototype.showModal = original;
  });
  const dialog = mount(BrowserConnectDialog, {
    global: { provide: { [controlsKey]: { node: { state, request } } }, stubs: { teleport: true } },
  });
  await vi.advanceTimersByTimeAsync(59_000);
  expect(request).toHaveBeenCalledOnce();
  expect(dialog.text()).toContain('1 秒后自动刷新');
  await vi.advanceTimersByTimeAsync(1000);
  expect(request).toHaveBeenCalledTimes(2);
  expect(dialog.text()).toContain('60 秒后自动刷新');
  state.value.allow_inbound = false;
  await vi.advanceTimersByTimeAsync(60_000);
  expect(request).toHaveBeenCalledTimes(2);
  expect(dialog.text()).not.toContain('秒后自动刷新');
  state.value.allow_inbound = true;
  await vi.advanceTimersByTimeAsync(0);
  expect(request).toHaveBeenCalledTimes(3);
  dialog.unmount();
  await vi.advanceTimersByTimeAsync(60_000);
  expect(request).toHaveBeenCalledTimes(3);
});

it('远程连接预填默认站点，保留草稿并在登录时绑定所选站点', async () => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { controlsKey } = await import('@/remote/controller');
  const { default: RemoteSettings } = await import('@/remote/RemoteSettings.vue');
  const state = ref({
    origin: '', revision: 1, enabled: false, allow_inbound: false,
    policy: { lan: true, p2p: true, relay: true, auto_upgrade: true },
  });
  const request = vi.fn(async (path: string, method: string, body: object) => {
    if (path === '/meta') return { password_login: true, auth_mode: 'invite_code' };
    if (path === '/login') return { ...state.value, allow_inbound: true, account: { username: 'Alice' } };
    if (method === 'PATCH') return { ...state.value, ...body, revision: state.value.revision + 1 };
    throw new Error(path);
  });
  const node = {
    state,
    request,
    refresh: vi.fn(async () => {}),
    machines: ref([]),
    usage: ref(),
    replace: (value: typeof state.value) => {
      state.value = value;
    },
  };
  const page = mount(RemoteSettings, { global: { provide: { [controlsKey]: { node } } } });
  const field = page.get<HTMLInputElement>('input[type=url]');
  const official = 'https://link.curio.net.cn';
  expect(field.element.value).toBe(official);
  const options = page.get<HTMLDetailsElement>('details');
  expect(options.element.open).toBe(false);
  expect(options.element.contains(field.element)).toBe(true);
  expect(options.element.contains(page.get('#relay-username').element)).toBe(false);
  await field.trigger('invalid');
  expect(options.element.open).toBe(true);
  expect(document.body.querySelector('[role="tooltip"]')).toBeNull();
  await page.get('button[aria-label="中转服务器网址说明"]').trigger('click');
  expect(document.body.querySelector('[role="tooltip"]')?.textContent).toContain('同一个中转账号');
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
  expect(request).not.toHaveBeenCalled();
  state.value = { ...state.value, origin: 'https://custom.example' };
  await page.vm.$nextTick();
  expect(field.element.value).toBe('https://custom.example');
  state.value = { ...state.value, origin: '' };
  await page.vm.$nextTick();
  await field.setValue('');
  state.value = { ...state.value, revision: 2 };
  await page.vm.$nextTick();
  expect(field.element.value).toBe('');
  const origin = 'https://other.example';
  await page.get('#relay-password').setValue('not for the other server');
  await field.setValue(origin);
  expect(page.get<HTMLInputElement>('#relay-password').element.value).toBe('');
  await page.get('#relay-username').setValue('Alice');
  await page.get('#relay-password').setValue('test password');
  expect(request).not.toHaveBeenCalled();
  await page.get('form').trigger('submit');
  await flushPromises();
  expect(request.mock.calls).toEqual([
    ['/state', 'PATCH', { origin, enabled: true }, { 'If-Match': '"2"' }],
    ['/meta'],
    ['/login', 'POST', { username: 'Alice', password: 'test password' }, { 'If-Match': '"3"' }],
  ]);
  expect(page.text()).toContain('Alice');
  expect(page.find('#relay-password').exists()).toBe(false);
  const address = page.get<HTMLDetailsElement>('details');
  expect(address.element.open).toBe(false);
  expect(address.text()).toContain(origin);
  expect(page.get('input[aria-label="本机名称"]').attributes('placeholder')).toBeUndefined();
  for (const label of ['启用远程连接', '允许其他设备连接本机']) {
    expect(page.get(`[aria-label="${label}"]`).attributes('aria-checked')).toBe('true');
  }
  const relay = page.findAll('label').find((item) => item.text().includes('允许加密中转'))!;
  await relay.get('input').setValue(false);
  await flushPromises();
  expect(state.value.policy).toEqual({ lan: true, p2p: true, relay: false, auto_upgrade: true });
  expect(page.text()).toContain('仅直连');
  await page.get('[aria-label="启用远程连接"]').trigger('click');
  await flushPromises();
  expect(page.text()).toContain('Alice');
  expect(page.find('[aria-label="允许其他设备连接本机"]').exists()).toBe(false);
  page.unmount();
});

it.each([
  ['https://link.curio.net.cn/connect', 'https://chat.curio.net.cn/'],
  ['https://relay.example:8443/connect', '/'],
])('中转门户仅提供登录，引导到客户端注册并保留官网链接 %s', async (url, home) => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { default: Portal } = await import('@/remote/Portal.vue');
  const original = location.href;
  jsdom.reconfigure({ url });
  const fetch = vi.fn(async (path: string, _init: RequestInit) => {
    if (path.endsWith('/session')) return Response.json({}, { status: 401 });
    if (path.endsWith('/sessions')) return Response.json({ code: 'LOGIN_INVALID' }, { status: 401 });
    return Response.json({ password_login: true, auth_mode: 'invite_code' });
  });
  vi.stubGlobal('fetch', fetch);
  const page = mount(Portal);
  try {
    await flushPromises();
    expect(page.findAll('a').map((link) => link.attributes('href'))).toEqual([home, home]);
    expect(page.text()).toContain('设置 → 远程连接');
    expect(page.find('fieldset > button[type=button]').exists()).toBe(false);
    expect(page.find('#relay-confirm').exists()).toBe(false);
    const remember = page.get<HTMLInputElement>('input[type=checkbox]');
    expect(remember.element.checked).toBe(true);
    await page.get('#relay-username').setValue('User');
    await page.get('#relay-password').setValue('test password');
    await page.get('form').trigger('submit');
    await flushPromises();
    expect(fetch).toHaveBeenCalledWith(
      '/relay/v1/sessions',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ username: 'User', password: 'test password', client: 'web' }),
      }),
    );
    await remember.setValue(false);
    await page.get('form').trigger('submit');
    await flushPromises();
    expect(JSON.parse(String(fetch.mock.calls.at(-1)?.[1].body)).cookie_lifetime).toBe('session');
    expect(remember.element.checked).toBe(false);
  } finally {
    page.unmount();
    vi.unstubAllGlobals();
    jsdom.reconfigure({ url: original });
  }
});

function accountNode(request: ReturnType<typeof vi.fn>) {
  return {
    state: ref(),
    usage: ref(),
    machines: ref([]),
    open: vi.fn(),
    gateway: vi.fn(),
    request,
    replace: vi.fn(),
    refresh: vi.fn(async () => {}),
  } satisfies NonNullable<Controls['node']>;
}

it('安装端注册只兑换一次邀请码，随后用用户名和原样密码登录中转站', async () => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { default: RelayAccountForm } = await import('@/remote/RelayAccountForm.vue');
  const calls: { path: string; body: Record<string, string> }[] = [];
  const node = accountNode(
    vi.fn(async (path: string, _method: string, body: Record<string, string>) => {
      if (path === '/meta') return { password_login: true, auth_mode: 'invite_code' };
      calls.push({ path, body });
      return {};
    }),
  );
  const page = mount(RelayAccountForm, { props: { node, mode: 'invite_code' } });
  try {
    await flushPromises();
    expect(page.find('#relay-invite').exists()).toBe(false);
    await page.get('fieldset > button[type=button]').trigger('click');
    const password = ' ' + '字'.repeat(126) + ' ';
    await page.get('#relay-username').setValue('User_1');
    await page.get('#relay-password').setValue(password);
    await page.get('#relay-confirm').setValue(password);
    await page.get('#relay-invite').setValue('invite');
    await page.get('form').trigger('submit');
    expect(calls).toHaveLength(0);
    await page.get('#relay-username').setValue('Test_User');
    await page.get('form').trigger('submit');
    await flushPromises();
    const account = { username: 'Test_User', password };
    expect(calls).toEqual([
      {
        path: '/enroll',
        body: { ...account, invite_code: 'invite', enrollment_id: expect.any(String) },
      },
    ]);
    expect(page.find('#relay-invite').exists()).toBe(false);
    expect(page.get<HTMLInputElement>('#relay-password').element.value).toBe('');
    await page.get('#relay-password').setValue(password);
    await page.get('form').trigger('submit');
    await flushPromises();
    expect(calls[1]).toEqual({ path: '/login', body: account });
    expect(node.replace).toHaveBeenCalledOnce();
  } finally {
    page.unmount();
  }
});

it('限额开放时选填邀请码，拒绝无效码，耗尽后保留输入并要求邀请码', async () => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { default: RelayAccountForm } = await import('@/remote/RelayAccountForm.vue');
  const enrollments: object[] = [];
  const node = accountNode(
    vi.fn(async (path: string, _method: string, body: object) => {
      if (path === '/meta')
        return {
          password_login: true,
          auth_mode: enrollments.length === 2 ? 'invite_code' : 'none',
        };
      enrollments.push(body);
      throw new RemoteError(403, 'ADMISSION_DENIED');
    }),
  );
  const page = mount(RelayAccountForm, { props: { node, mode: 'none' } });
  try {
    await page.get('fieldset > button[type=button]').trigger('click');
    await flushPromises();
    expect(page.find('#relay-invite').exists()).toBe(false);
    await page
      .findAll('button')
      .find((button) => button.text().includes('有邀请码'))!
      .trigger('click');
    await page.get('#relay-invite').setValue(' bad ');
    await page.get('#relay-username').setValue('User');
    await page.get('#relay-password').setValue('test password');
    await page.get('#relay-confirm').setValue('test password');
    await page.get('form').trigger('submit');
    await flushPromises();
    expect(enrollments[0]).toMatchObject({ invite_code: 'bad' });
    expect(page.get('[role=alert]').text()).toContain('邀请码');
    expect(page.get<HTMLInputElement>('#relay-invite').element.value).toBe(' bad ');
    await page.get('#relay-invite').setValue('');
    await page.get('form').trigger('submit');
    await flushPromises();
    expect(enrollments).toHaveLength(2);
    expect(enrollments[1]).not.toHaveProperty('invite_code');
    expect(page.get('#relay-invite').attributes('aria-required')).toBe('true');
    expect(page.get('label[for="relay-invite"]').text()).toMatch(/^\*\s*邀请码$/);
    expect(page.get<HTMLInputElement>('#relay-username').element.value).toBe('User');
    expect(page.get<HTMLInputElement>('#relay-confirm').element.value).toBe('test password');
  } finally {
    page.unmount();
  }
});

it('安装端切换注册时仅探测当前地址，不保存设置或发送表单', async () => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { controlsKey } = await import('@/remote/controller');
  const { default: RemoteSettings } = await import('@/remote/RemoteSettings.vue');
  const origin = 'https://custom.example';
  const state = ref({ origin, revision: 1, enabled: false, allow_inbound: false });
  let mode = 'none';
  const request = vi.fn(async () => ({ meta: { auth_mode: mode } }));
  const node = { state, request, refresh: vi.fn(async () => {}) };
  const page = mount(RemoteSettings, { global: { provide: { [controlsKey]: { node } } } });
  try {
    await page.get('#relay-username').setValue('User');
    const toggle = page.get('fieldset > button[type=button]');
    await toggle.trigger('click');
    await flushPromises();
    expect(request.mock.calls).toEqual([['/probe', 'POST', { origin }]]);
    expect(page.find('#relay-invite').exists()).toBe(false);
    await toggle.trigger('click');
    mode = 'invite_code';
    await toggle.trigger('click');
    await flushPromises();
    expect(page.find('#relay-invite').exists()).toBe(true);
  } finally {
    page.unmount();
  }
});

it('安装端注册按预填网址查询，换站后忽略旧响应并显示查询故障', async () => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { controlsKey } = await import('@/remote/controller');
  const { RemoteError } = await import('@/remote/protocol');
  const { default: RemoteSettings } = await import('@/remote/RemoteSettings.vue');
  const state = ref({ origin: '', revision: 1, enabled: false });
  let finish!: (value: unknown) => void;
  const request = vi
    .fn()
    .mockResolvedValueOnce({ meta: { auth_mode: 'invite_code' } })
    .mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)))
    .mockResolvedValueOnce({ meta: { auth_mode: 'none' } })
    .mockRejectedValueOnce(new RemoteError(426, 'WIRE_INCOMPATIBLE'));
  const node = { state, request, refresh: vi.fn(async () => {}) };
  const page = mount(RemoteSettings, { global: { provide: { [controlsKey]: { node } } } });
  try {
    expect(page.find('h2').exists()).toBe(false);
    const toggle = page.get('fieldset > button[type=button]');
    await toggle.trigger('click');
    await flushPromises();
    expect(request.mock.calls).toEqual([
      ['/probe', 'POST', { origin: 'https://link.curio.net.cn' }],
    ]);
    expect(page.get('#relay-invite').attributes('aria-required')).toBe('true');
    const field = page.get('#relay-origin');
    await field.setValue('https://slow.example');
    await field.setValue('https://open.example');
    await flushPromises();
    finish({ meta: { auth_mode: 'invite_code' } });
    await flushPromises();
    expect(page.find('#relay-invite').exists()).toBe(false);
    await field.setValue('https://other.example');
    await flushPromises();
    expect(page.get('[role=status]').text()).toContain('升级');
    await toggle.trigger('click');
    expect(page.find('[role=status]').exists()).toBe(false);
  } finally {
    page.unmount();
  }
});

it('手机先选机，后台连接就绪再切换，独立断开并随宽度恢复标签', async () => {
  const { mount, flushPromises } = await import('@vue/test-utils');
  const { h, provide, defineComponent } = await import('vue');
  const { controlsKey } = await import('@/remote/controller');
  const { default: MachineShell } = await import('@/remote/MachineShell.vue');
  const { default: AppShell } = await import('@/components/layout/AppShell.vue');
  const { default: TreeSelector } = await import('@/components/layout/TreeSelector.vue');
  const { Gateway } = await import('@/remote/protocol');
  mobileViewport(959);
  const hosts = ['A', 'B'].map((machine_id) => ({
    machine_id,
    name: 'Host ' + machine_id,
    platform: 'linux',
  }));
  let receive!: (name: string, data: unknown) => void;
  vi.spyOn(Gateway.prototype, 'events').mockImplementation((handler) => {
    receive = handler;
    return {} as WebSocket;
  });
  const release = vi.spyOn(Gateway.prototype, 'release').mockResolvedValue(undefined);
  let view = '';
  const opened: string[] = [];
  let linkState = 'ready';
  let ready!: () => void;
  const wait = new Promise<void>((resolve) => {
    ready = resolve;
  });
  vi.spyOn(Gateway.prototype, 'call').mockImplementation(async function (
    this: InstanceType<typeof Gateway>,
    path,
    _method,
    body,
  ) {
    if (path === '/machines') return { items: hosts.slice(0, 1) };
    if (path === '/links') {
      const id = (body as { machine_id: string }).machine_id;
      view = this.view;
      opened.push(id);
      return {
        machine_id: id,
        link_id: id,
        view_id: this.view,
        state: linkState,
        mode: 'relay',
        rtt_ms: 42,
      };
    }
    if (path.endsWith('/workspace')) {
      if (path.includes('/B/')) await wait;
      return {
        library_id: 'library', user: { id: 'owner' }, permissions: ['workspace'],
        activity: { revision: 1, generating: true, unread_completed: path.includes('/A/') },
      };
    }
    throw Error(path);
  });
  const pinia = workspacePinia();
  const mock = new MockCurioServer({ persist: false });
  setTransportForTest(mock, pinia);
  const projects = useProjectStore(pinia);
  await projects.refresh();
  const shell = mount(MachineShell, {
    attachTo: document.body,
    props: {
      portal: {
        base: '/relay/v1',
        login: {
          login_id: 'owner',
          site_id: 'site',
          relay_account_id: 'account',
          username: 'owner',
          expires_at: '2099-01-01T00:00:00Z',
          csrf_token: 'csrf',
          mode: 'none',
        },
      },
    },
    global: {
      plugins: [pinia],
      stubs: {
        teleport: true,
        WorkspaceHost: defineComponent({
          props: ['controls'],
          setup(props) {
            provide(controlsKey, props.controls);
            const open = ref(false);
            return () =>
              h(
                AppShell,
                {
                  mobileDrawerOpen: open.value,
                  'onUpdate:mobileDrawerOpen': (value: boolean) => (open.value = value),
                },
                { sidebar: () => h(TreeSelector, { activeBranchId: null }) },
              );
          },
        }),
      },
    },
  });
  try {
    await flushPromises();
    expect(opened).toEqual([]);
    await shell.get('button.pick').trigger('click');
    await flushPromises();
    receive('machine.upsert', hosts[1]);
    const picker = (id: string) => shell.get('#machine-' + id + ' button[aria-label^="切换电脑"]');
    async function drawer(id: string) {
      shell.get('#machine-' + id).getComponent(AppShell).vm.expandSidebar();
      await flushPromises();
    }
    const projectLight = (id: string) =>
      shell.get('#machine-' + id + ' #project-default').find('.device-light');
    await drawer('A');
    expect(projectLight('A').exists()).toBe(false);
    const project = projects.projects.find((p) => p.id === 'default')!;
    project.unread_completed_count = 1;
    await flushPromises();
    expect(projectLight('A').attributes('aria-label')).toBe('未读完成');
    project.unread_completed_count = 0;
    expect(picker('A').text()).toBe('Host A');
    expect(picker('A').attributes('aria-label')).toContain('已连接');
    await picker('A').trigger('click');
    const menu = shell.get('[aria-label="切换电脑"]');
    expect(menu.text()).toContain('42 ms');
    expect(menu.text()).toContain('加密中转');
    await menu.get('[aria-label="连接详情 Host A"]').trigger('click');
    const connectionDetails = shell.get('[role="dialog"][aria-label="连接详情"]');
    expect(connectionDetails.text()).toContain('加密中转 · 42 ms');
    expect(connectionDetails.text()).not.toContain('首次直连成功率');
    expect(connectionDetails.text()).not.toContain('立即尝试直连');
    await connectionDetails.get('[aria-label="关闭"]').trigger('click');
    await picker('A').trigger('click');
    await shell.get('[aria-expanded="false"].pick').trigger('click');
    expect(shell.find('.machine-menu [aria-label="未连接"]').exists()).toBe(true);
    await shell
      .findAll('.machine-menu .pick')
      .find((button) => button.text().includes('Host B'))!
      .trigger('click');
    await flushPromises();
    expect(shell.get('#machine-A').isVisible()).toBe(true);
    expect(shell.find('.machine-menu [aria-label="连接中"]').exists()).toBe(true);
    expect(shell.find('[role=tablist]').exists()).toBe(false);
    ready();
    await flushPromises();
    expect(shell.get('#machine-A').isVisible()).toBe(true);
    expect(picker('A').text()).toBe('全部设备');
    await picker('A').trigger('click');
    await shell.findAll('.machine-menu .pick').find(b=>b.text().includes('Host B'))!.trigger('click');
    expect(shell.get('#machine-B').isVisible()).toBe(true);
    expect(shell.get('#machine-A').isVisible()).toBe(false);
    await drawer('B');
    expect(projectLight('B').exists()).toBe(false);
    vi.stubGlobal('innerWidth', 960);
    window.dispatchEvent(new Event('resize'));
    await flushPromises();
    expect(shell.findAll('[role=tab]')).toHaveLength(3);
    expect(projectLight('B').exists()).toBe(false);
    const tabs = shell.findAll('[role=tab]');
    expect(tabs[0]!.text()).toBe('全部设备');
    expect(tabs[0]!.find('.device-light').exists()).toBe(false);
    expect(tabs[1]!.text()).toBe('Host A');
    expect(tabs[1]!.attributes('title')).toBe('Host A');
    await shell.get('[aria-label="添加电脑"]').trigger('click');
    const info = () =>
      shell
        .findAll('.machine-menu .pick')
        .find((button) => button.text().includes('Host A'))!
        .findAll('small')
        .map((cell) => cell.text());
    expect(info()).toEqual(['Linux', '中转', '42 ms']);
    const connected = { machine_id: 'A', link_id: 'A', view_id: view, state: 'ready' };
    receive('link.changed', { ...connected, mode: 'p2p' });
    await flushPromises();
    expect(info()).toEqual(['Linux', 'P2P', '—']);
    receive('link.changed', { ...connected, mode: 'lan', rtt_ms: 0 });
    await flushPromises();
    expect(info()).toEqual(['Linux', '局域网', '0 ms']);
    await shell.get('[aria-label="添加电脑"]').trigger('click');
    const indicators = () =>
      tabs.slice(1).map((tab) => {
        const light = tab.get('.device-light');
        return light.attributes('data-status-indicator') ?? light.attributes('data-color');
      });
    expect(indicators()).toEqual(['unread', 'green']);
    await tabs[0]!.trigger('click');
    expect(indicators()).toEqual(['green', 'green']);
    await tabs[1]!.trigger('click');
    expect(indicators()).toEqual(['green', 'green']);
    await tabs[2]!.trigger('click');
    expect(indicators()).toEqual(['unread', 'green']);
    vi.stubGlobal('innerWidth', 390);
    window.dispatchEvent(new Event('resize'));
    await flushPromises();
    await drawer('B');
    await picker('B').trigger('click');
    await shell.findAll('.machine-menu .pick').find(b=>b.text().includes('Host A'))!.trigger('click');
    expect(opened).toEqual(['A', 'B']);
    await drawer('A');
    await picker('A').trigger('click');
    await shell.get('[aria-label="断开 Host B"]').trigger('click');
    expect(release).toHaveBeenCalledWith('B');
    expect(shell.get('#machine-A').isVisible()).toBe(true);
    expect(projectLight('A').exists()).toBe(false);
    await picker('A').trigger('click');
    vi.useFakeTimers();
    const changeLink = (state: string) =>
      receive('link.changed', { machine_id: 'A', link_id: 'A', view_id: view, state });
    const offlineNotice = () => shell.get('#machine-A').find('[role="status"]');
    changeLink('reconnecting');
    await flushPromises();
    expect(offlineNotice().exists()).toBe(false);
    await vi.advanceTimersByTimeAsync(1000); // 自动重连成功
    expect(picker('A').attributes('aria-label')).toContain('已连接');

    linkState = 'offline';
    changeLink('offline');
    await flushPromises();
    await vi.advanceTimersByTimeAsync(9999);
    expect(offlineNotice().exists()).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(offlineNotice().text()).toContain('Host A');
    changeLink('ready');
    await flushPromises();
    expect(offlineNotice().exists()).toBe(false);

    for (const [state, label] of [
      ['reconnecting', '正在恢复'],
      ['offline', '离线'],
      ['incompatible', '版本不兼容'],
    ]) {
      changeLink(state);
      await flushPromises();
      expect(picker('A').attributes('aria-label')).toContain(label);
      expect(shell.get('.machine-menu [aria-current="true"] [role=img]').attributes('aria-label')).toBe(label);
    }
    await shell.get('[aria-label="断开 Host A"]').trigger('click');
    expect(shell.get('h1').text()).toBe('我的在线电脑');
  } finally {
    shell.unmount();
    mock.clearAllTimers();
    disposePinia(pinia);
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});
