import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { runInNewContext } from 'node:vm';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, it, expect, vi } from 'vitest';
import { defineComponent, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';
import { flushPromises, mount } from '@vue/test-utils';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useAuthStore } from '@/stores/auth';
import { listLocalOpenCodeProviders } from '@/stores/settings';
import { useProjectStore, useTreeStore, useBranchStore, useSettingsStore } from '@/stores';
import {
  bindDevice,
  useDevicePreferences,
  uiKey,
  sidebarWidthKey,
  sidebarCollapsedKey,
  splitKey,
} from '@/lib/devicePreferences';
import { loadPanoramaTreeState, savePanoramaTreeState } from '@/lib/panoramaStorage';
import { useWorkspace } from '@/composables/useWorkspace';
import { accessDenied, libraryChanged } from '@/lib/workspaceAccess';
import { pushToast, clearToasts, useToasts } from '@/lib/toast';
import type { Authenticated } from '@/types/auth';
import type { AccountHarness, PersonalSettings } from '@/types/api';

const id = () => crypto.randomUUID();
function account(role: 'admin' | 'user' = 'admin'): Authenticated {
  return {
    state: 'authenticated',
    entry: 'local',
    user_access_enabled: true,
    csrf_token: id(),
    user: { id: id(), role, email: 'test@example.invalid' },
    permissions: ['workspace'],
    session: {
      id: id(),
      remember: true,
      access_expires_at: '',
      idle_expires_at: '',
      absolute_expires_at: '',
      reauth_until: '',
    },
  };
}

let pinia: ReturnType<typeof createPinia>;
let mock: MockCurioServer;
let unmount: (() => void) | undefined;
beforeEach(() => {
  localStorage.clear();
  pinia = createPinia();
  setActivePinia(pinia);
  mock = new MockCurioServer({ persist: false });
  setTransportForTest(mock);
});
afterEach(() => {
  unmount?.();
  unmount = undefined;
  useProjectStore().dispose();
  useSettingsStore().resetBackendCache();
  mock.clearAllTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  clearToasts();
  localStorage.clear();
  setTransportForTest(null);
});

it('keeps portable keys private and rejects writes from switched or retired pages', () => {
  let current = account('user');
  const a = bindDevice(() => current);
  const accountB = account('user');
  const b = bindDevice(() => accountB);
  function old() {
    return JSON.stringify({ theme: 'light', question: 'not a portable field' });
  }
  localStorage.setItem(uiKey, old());
  expect(a.preference(uiKey)).toBeNull();
  expect(a.previous(uiKey)).toBeNull();
  expect(a.importFile.bind(a, '{}')).toThrow();
  const owner = current;
  for (const k of [uiKey, sidebarCollapsedKey, sidebarWidthKey, splitKey])
    expect(a.write(k, 'owner only')).toBe(true);
  current = { ...current, csrf_token: id() };
  expect(a.read(uiKey)).toBe('owner only');
  current = accountB;
  expect(a.read(uiKey)).toBeNull();
  expect(a.write(uiKey, 'late')).toBe(false);
  for (const k of [uiKey, sidebarCollapsedKey, sidebarWidthKey, splitKey])
    expect(b.read(k)).toBeNull();
  current = { ...owner, session: { ...owner.session, id: id() } };
  expect(a.live()).toBe(false);
  const reentered = bindDevice(() => current);
  expect(reentered.read(uiKey)).toBe('owner only');
  reentered.retire();
  expect(reentered.write(uiKey, null)).toBe(false);
  expect(localStorage.getItem(uiKey)).toBe(old());
});

it('migrates only validated admin preferences and deletes old keys only after durable writes', () => {
  const admin = account();
  const device = bindDevice(() => admin);
  localStorage.setItem(
    uiKey,
    JSON.stringify({ theme: 'light', fontSize: 999, question: 'ignored' }),
  );
  expect(device.preference(uiKey)).toBe('{"theme":"light"}');
  expect(localStorage.getItem(uiKey)).toBeNull();
  localStorage.setItem(uiKey, '{"theme":"dark"}');
  expect(device.preference(uiKey)).toBe('{"theme":"light"}');
  expect(localStorage.getItem(uiKey)).not.toBeNull();
  localStorage.setItem(sidebarWidthKey, '999');
  expect(device.preference(sidebarWidthKey)).toBeNull();
  localStorage.setItem(splitKey, '51');
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('private mode');
  });
  expect(device.preference(splitKey)).toBe('51');
  expect(localStorage.getItem(splitKey)).toBe('51');
  expect(device.read(splitKey)).toBeNull();
});

it('exports strictly local, allowlisted values and imports validated preferences without overwriting', () => {
  const script = readFileSync(
    resolve(__dirname, '../../../../scripts/legacy-ui-export.js'),
    'utf8',
  );
  const page = {};
  const click = vi.fn();
  let json = '';
  const environment = {
    window: Object.assign(page, { top: page }),
    localStorage,
    document: { createElement: () => ({ click }) },
    URL: { createObjectURL: () => '' },
    Blob: class {
      constructor(data: string[]) {
        json = data[0];
      }
    },
    setTimeout: vi.fn(),
  };
  localStorage.setItem(
    uiKey,
    JSON.stringify({
      theme: 'light',
      chatWidth: 800,
      credentials: 'ignored',
      customAccentColor: 'invalid',
    }),
  );
  localStorage.setItem(sidebarWidthKey, '301');
  localStorage.setItem(splitKey, '65');
  localStorage.setItem('curiotree.catalog.' + id(), 'sensitive');
  const run = (hostname: string, protocol: string) =>
    runInNewContext(script, { ...environment, location: { hostname, protocol } });
  expect(() => run('example.invalid', 'http:')).toThrow();
  expect(() => run('localhost', 'https:')).toThrow();
  run('127.0.0.1', 'http:');
  expect(click).toHaveBeenCalledOnce();
  expect(JSON.parse(json).values).toEqual({
    [uiKey]: '{"theme":"light","chatWidth":800}',
    [sidebarWidthKey]: '301',
    [splitKey]: '65',
  });
  expect(localStorage.getItem(uiKey)).toContain('ignored');
  localStorage.clear();
  const admin = account();
  const device = bindDevice(() => admin);
  device.write(splitKey, '40');
  const forged = JSON.parse(json);
  forged.values.account = 'sensitive';
  expect(() => device.importFile(JSON.stringify(forged))).toThrow();
  expect(device.read(uiKey)).toBeNull();
  expect(device.importFile(json)).toBe(2);
  expect(device.importFile(json)).toBe(0);
  expect(device.read(splitKey)).toBe('40');
  expect(device.read(sidebarWidthKey)).toBe('301');
});

it('accepts matching library/project/tree/branch chains only, and partitions panorama and expansion on restore', async () => {
  const auth = useAuthStore();
  auth.view = account();
  const library = id(),
    old = id(),
    pid = id(),
    treeId = id(),
    branch = id(),
    stranger = id(),
    draft = id();
  const directory = await mock.api.listProjects('active');
  const [sample] = (await mock.api.listTrees(directory.projects[0].id)).trees;
  const tree = await mock.api.getTree(sample.id);
  localStorage.setItem(
    'curiotree.panorama.v1.' + old + '.' + treeId,
    JSON.stringify({
      collapsedIds: [branch, stranger],
      manualOffsets: { [branch]: { dx: 1, dy: 3, body: 'hidden' }, [stranger]: { dx: 1, dy: 2 } },
    }),
  );
  const oldCatalog = 'curiotree.catalog.' + old;
  localStorage.setItem(
    oldCatalog,
    JSON.stringify({
      last: pid,
      recent: {
        [pid]: { treeId, branchId: branch, draftId: draft, question: 'hidden' },
        [stranger]: { treeId, branchId: branch },
      },
    }),
  );
  const oldExpanded = 'curiotree.expanded.' + old + '.' + treeId;
  localStorage.setItem(oldExpanded, JSON.stringify({ [branch]: true, [stranger]: true }));
  vi.spyOn(mock.api, 'listProjects').mockResolvedValue({
    ...directory,
    library_id: library,
    projects: [{ ...directory.projects[0], id: pid }],
  });
  vi.spyOn(mock.api, 'getTree').mockResolvedValue({
    ...tree,
    id: treeId,
    project_id: pid,
    library_id: library,
    root_branch_id: branch,
    branches: [{ ...sample.root, id: branch, tree_id: treeId }],
  });
  vi.spyOn(mock.api, 'listChildDrafts').mockResolvedValue([]);
  const projects = useProjectStore(),
    trees = useTreeStore();
  await projects.refresh();
  expect(projects.last()).toBe(pid);
  expect(projects.recent(pid)).toEqual({ treeId, branchId: branch });
  expect(projects.recent(stranger)).toBeUndefined();
  expect(localStorage.getItem(oldCatalog)).toBeNull();
  await trees.loadTree(treeId);
  trees.activate(treeId);
  expect(trees.isExpanded(branch)).toBe(true);
  const device = useDevicePreferences();
  expect(JSON.parse(device.read('curiotree.expanded.' + library + '.' + treeId)!)).toEqual({
    [branch]: true,
  });
  const ids = new Set([branch]);
  const key = library + '.' + treeId;
  const state = loadPanoramaTreeState(key, treeId, device, ids);
  expect(state).toEqual({
    viewport: null,
    collapsedIds: [branch],
    manualOffsets: { [branch]: { dx: 1, dy: 3 } },
  });
  savePanoramaTreeState(key, state, device, ids);
  expect(loadPanoramaTreeState(id() + '.' + treeId, treeId, device, ids).collapsedIds).toEqual([]);
  expect(JSON.stringify(localStorage)).not.toMatch(/hidden/);
  const switched = vi.fn();
  window.addEventListener(libraryChanged, switched, { once: true });
  expect(() => projects.check({ ...directory, library_id: id() })).toThrow();
  expect(switched).toHaveBeenCalledOnce();
});

function harness(harness_id: string, enabled = true): AccountHarness {
  return {
    harness_id,
    global_enabled: enabled,
    personal_enabled: true,
    available: enabled,
    reason: null,
    models: [
      {
        id: harness_id,
        connection_id: 'connection',
        label: harness_id,
        supports_effort: false,
        efforts: [],
        available: true,
        files: null,
      },
    ],
    files: null,
    auth_account: null,
    auth_status: 'authenticated',
    connection_status: 'connected',
    connection_message: null,
    checked_at: '',
    default_model: null,
    default_effort: null,
    supported_usage_fields: { context: false, five_hour: false, week: false },
  };
}
function ownedApi() {
  const auth = useAuthStore();
  auth.view = account('user');
  auth.masked = false;
  const pref: PersonalSettings = {
    first_use_confirmed: true,
    search_enabled: true,
    response_verbosity: 'balanced',
    hidden_models: [],
    last_root_harness_id: 'codex',
    model: null,
    effort: null,
    auxiliary_model: null,
    auxiliary_effort: null,
    harness_preferences: {
      opencode: {
        model: 'opencode',
        effort: null,
        hidden_models: [],
        visible_models: { connection: ['opencode'] },
      },
    },
  };
  const primary = harness('codex', false);
  const capabilities = {
    ...primary,
    harnesses: [primary, ...['opencode', 'dsh', 'antigravity'].map((name) => harness(name))],
  };
  const api = Object.assign(mock.api, {
    getAccountCapabilities: vi.fn(async () => capabilities),
    getPersonalSettings: vi.fn(async () => pref),
    patchPersonalSettings: vi.fn(async () => pref),
  });
  return { api, auth, capabilities };
}

it('uses account DTOs, never probes a host or silently replaces the user’s chosen connection', async () => {
  const { api, capabilities } = ownedApi();
  const forbidden = ['getSettings', 'getCapabilities', 'checkConnection', 'patchSettings'] as const;
  expect(() => listLocalOpenCodeProviders()).toThrow('旧版接口不可用');
  const spies = forbidden.map((name) => vi.spyOn(api, name));
  const settings = useSettingsStore();
  await settings.init();
  expect(settings.configuredHarnessIds).toEqual(['codex', 'opencode', 'dsh', 'antigravity']);
  expect(settings.askableHarnessIds).toEqual(['opencode', 'dsh', 'antigravity']);
  expect(settings.newSessionHarnessId).toBe('codex');
  expect(settings.modelsFor('codex')).toHaveLength(0);
  await settings.patchGlobalSettings({ search_enabled: false });
  expect(api.patchPersonalSettings).toHaveBeenCalledOnce();
  await expect(settings.patchGlobalSettings({ lan_access_enabled: true })).rejects.toThrow();
  capabilities.harnesses.forEach((h) => (h.personal_enabled = false));
  await settings.recheckConnection('codex');
  expect(settings.askableHarnessIds).toEqual([]);
  for (const spy of spies) expect(spy).not.toHaveBeenCalled();
});

async function mountWorkspace(path: string) {
  const { auth } = ownedApi();
  const component = { template: '<div />' };
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { name: 'home', path: '/', component },
      { name: 'project', path: '/projects/:projectId', component },
      { name: 'branch', path: '/trees/:treeId/branches/:branchId', component },
    ],
  });
  await router.push(path);
  const view = mount(
    defineComponent({
      setup() {
        return useWorkspace(() => {});
      },
      template: '<div />',
    }),
    { global: { plugins: [pinia, router] } },
  );
  unmount = () => view.unmount();
  await vi.waitFor(() => expect(view.vm.confirmed).toBeDefined());
  return { view, auth, router };
}

it.each(['project', 'tree', 'branch', 'draft'])(
  'discards an invalid external %s target before publishing a private page',
  async (kind) => {
    const projects = await mock.api.listProjects('active');
    const [tree] = (await mock.api.listTrees(projects.projects[0].id)).trees;
    const path =
      kind === 'project'
        ? '/projects/' + id()
        : '/trees/' +
          (kind === 'tree' ? id() : tree.id) +
          '/branches/' +
          (kind === 'branch' ? id() : tree.root_branch_id) +
          (kind === 'draft' ? '?draft=' + id() : '');
    const { router, view } = await mountWorkspace(path);
    expect(router.currentRoute.value.name).toBe('home');
    expect(view.vm.confirmed?.name).toBe('home');
    expect(useBranchStore().currentBranchId).toBeNull();
  },
);

it('waits for foreground authentication, preserves a renewed draft then drops caches and late work on revocation', async () => {
  const connect = vi.spyOn(mock.ws, 'connect');
  const { auth, view } = await mountWorkspace('/');
  const session = auth.view as Authenticated;
  const settings = useSettingsStore();
  const branches = useBranchStore();
  const device = useDevicePreferences();
  settings.setTheme('dark');
  const previous = device.read(uiKey);
  branches.setDraft('local', 'private');
  auth.masked = true;
  window.dispatchEvent(new Event('pagehide'));
  window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
  await nextTick();
  expect(connect).toHaveBeenCalledOnce();
  auth.view = { ...session, csrf_token: id() };
  auth.masked = false;
  await nextTick();
  expect(connect).toHaveBeenCalledTimes(2);
  expect(branches.draftByBranch.local).toBe('private');
  auth.masked = true;
  await nextTick();
  auth.masked = false;
  await nextTick();
  expect(connect).toHaveBeenCalledTimes(2);
  const revoke = vi.fn();
  vi.stubGlobal('URL', { revokeObjectURL: revoke });
  branches.trackObjectUrl('blob:old');
  const preview = branches.fetchBranchPreview('old');
  const backup = settings.loadBackups();
  pushToast('private');
  window.dispatchEvent(new Event(accessDenied));
  expect(view.vm.revoked).toBe(true);
  expect(revoke).toHaveBeenCalledWith('blob:old');
  expect(branches.trackObjectUrl('blob:late')).toBe('');
  expect(revoke).toHaveBeenCalledWith('blob:late');
  expect(document.documentElement.classList.contains('dark')).toBe(false);
  expect(document.documentElement.style.getPropertyValue('--reading-font-size')).toBe('');
  expect(useToasts().items).toHaveLength(0);
  await expect(backup).rejects.toMatchObject({ name: 'AbortError' });
  await expect(preview).resolves.toBeNull();
  await flushPromises();
  branches.setDraft('local', 'late');
  expect(branches.draftByBranch).toEqual({});
  expect(branches.previewLoadingById).toEqual({});
  expect(settings.backups).toEqual([]);
  expect(settings.accountCapabilities).toBeNull();
  expect(useProjectStore().projects).toEqual([]);
  expect(useTreeStore().summaries).toEqual({});
  settings.setTheme('light');
  expect(device.live()).toBe(false);
  expect(bindDevice(() => session).read(uiKey)).toBe(previous);
});

it('does not upload bytes or recover a draft when a reservation completes after account teardown', async () => {
  const { capabilities } = ownedApi();
  const primary = capabilities.harnesses[0];
  const fixture = await mock.api.getCapabilities();
  Object.assign(primary, { global_enabled: true, available: true, files: fixture.files });
  Object.assign(capabilities, primary);
  const store = useBranchStore();
  await useSettingsStore().init();
  const bid = (await useTreeStore().createTree('synthetic')).root_branch.id;
  await store.loadBranch(bid);
  const reserve = mock.api.reserveDraftUpload.bind(mock.api);
  let release: (() => void) | undefined;
  vi.spyOn(mock.api, 'reserveDraftUpload').mockImplementationOnce(async (...args) => {
    const result = await reserve(...args);
    await new Promise<void>((r) => {
      release = r;
    });
    return result;
  });
  const upload = vi.spyOn(mock.api, 'uploadDraftContent');
  const reconcile = vi.spyOn(mock.api, 'getDraft');
  const cancel = vi.spyOn(mock.api, 'deleteDraftUpload');
  expect(
    store.enqueueQuestionFiles(bid, [new File(['hello'], 'read.txt', { type: 'text/plain' })])
      .acceptedCount,
  ).toBe(1);
  await vi.waitFor(() => expect(release).toBeDefined());
  const calls = reconcile.mock.calls.length;
  useDevicePreferences().retire();
  store.resetAll();
  release!();
  await flushPromises();
  expect(upload).not.toHaveBeenCalled();
  expect(cancel).not.toHaveBeenCalled();
  expect(reconcile.mock.calls).toHaveLength(calls);
  expect(store.draftByBranch).toEqual({});
  expect(store.questionDraftsByBranch).toEqual({});
});
