import { readFileSync } from 'node:fs';
import { createPinia, disposePinia, setActivePinia } from 'pinia';
import { ref } from 'vue';
import { it, expect, vi, afterEach } from 'vitest';
import { useProjectStore, useRunStore, useTreeStore } from '@/stores';
import { useAuthStore } from '@/stores/auth';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest, getApiClient, getWsClient } from '@/api/transport';
import { attachMachine, checkedBase, type MachineEndpoint } from '@/remote/scope';
import { useCommandRecovery } from '@/lib/commandRecovery';
import { validVersion } from '@/remote/protocol';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { useDevicePreferences } from '@/lib/devicePreferences';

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
    { site_id: 's', login_id: 'l', relay_account_id: 'a', mode: 'none', expires_at: '' },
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

it('远程连接预填默认站点，保留自建地址与编辑中的草稿，启用时才提交', async () => {
  const { mount } = await import('@vue/test-utils');
  const { controlsKey } = await import('@/remote/controller');
  const { default: RemoteSettings } = await import('@/remote/RemoteSettings.vue');
  const state = ref({ origin: '', revision: 1, enabled: false });
  const request = vi.fn(async () => state.value);
  const node = { state, request, refresh: vi.fn(async () => {}), replace: vi.fn() };
  const page = mount(RemoteSettings, { global: { provide: { [controlsKey]: { node } } } });
  const field = page.get<HTMLInputElement>('input[type=url]');
  const official = 'https://relay.curio.net.cn';
  expect(field.element.value).toBe(official);
  state.value = { ...state.value, origin: 'https://custom.example' };
  await page.vm.$nextTick();
  expect(field.element.value).toBe('https://custom.example');
  state.value = { ...state.value, origin: '' };
  await page.vm.$nextTick();
  await field.setValue('');
  state.value = { ...state.value, revision: 2 };
  await page.vm.$nextTick();
  expect(field.element.value).toBe('');
  await field.setValue(official);
  expect(request).not.toHaveBeenCalled();
  await page.get('button.filled').trigger('click');
  expect(request).toHaveBeenCalledWith(
    '/state', 'PATCH', { origin: official, enabled: true }, { 'If-Match': '"2"' },
  );
  page.unmount();
});
