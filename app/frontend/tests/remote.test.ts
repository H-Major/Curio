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
