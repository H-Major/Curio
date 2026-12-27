import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, it, expect, vi } from 'vitest';
import { defineComponent, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';
import { flushPromises, mount } from '@vue/test-utils';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useAuthStore } from '@/stores/auth';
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
import { mockHarness, mockAccount } from '@/api/mock/accountHarness';

const id = () => crypto.randomUUID();
function account(role: 'admin' | 'demo' = 'admin'): Authenticated {
  return {
    state: 'authenticated',
    entry: role === 'demo' ? 'public' : 'local',
    user_access_enabled: false,
    csrf_token: id(),
    user: { id: id(), role, email: role === 'demo' ? '' : 'test@example.invalid' },
    permissions: role === 'demo' ? ['workspace','demo.preview'] : ['workspace'],
    session: {
      id: id(),
      remember: role !== 'demo',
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
  let current = account('demo');
  const a = bindDevice(() => current);
  const accountB = account('demo');
  const b = bindDevice(() => accountB);
  function old() {
    return JSON.stringify({ theme: 'light', question: 'not a portable field' });
  }
  localStorage.setItem(uiKey, old());
  expect(a.preference(uiKey)).toBeNull();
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
    'curio.panorama.v1.' + old + '.' + treeId,
    JSON.stringify({
      collapsedIds: [branch, stranger],
      manualOffsets: { [branch]: { dx: 1, dy: 3, body: 'hidden' }, [stranger]: { dx: 1, dy: 2 } },
    }),
  );
  const oldCatalog = 'curio.catalog.' + old;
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
  const oldExpanded = 'curio.expanded.' + old + '.' + treeId;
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
  expect(projects.recent(pid)).toBeUndefined();
  expect(localStorage.getItem(oldCatalog)).toContain('hidden');
  await trees.loadTree(treeId);
  trees.activate(treeId);
  const device = useDevicePreferences();
  expect(device.read('curio.expanded.' + library + '.' + treeId)).toBeNull();
  const ids = new Set([branch]);
  const key = library + '.' + treeId;
  expect(loadPanoramaTreeState(key, device, ids).collapsedIds).toEqual([]);
  savePanoramaTreeState(key, {viewport:null,collapsedIds:[branch,stranger],manualOffsets:{[branch]:{dx:1,dy:3}}}, device, ids);
  expect(loadPanoramaTreeState(key, device, ids).collapsedIds).toEqual([branch]);
  expect(loadPanoramaTreeState(id() + '.' + treeId, device, ids).collapsedIds).toEqual([]);
  const switched = vi.fn();
  window.addEventListener(libraryChanged, switched, { once: true });
  expect(() => projects.check({ ...directory, library_id: id() })).toThrow();
  expect(switched).toHaveBeenCalledOnce();
});

function ownedApi() {
  const auth = useAuthStore();
  auth.view = account('demo');
  auth.masked = false;
  const capabilities = { harnesses: ['codex', 'opencode', 'dsh', 'antigravity'].map(id => {
    const h = mockHarness(id);
    h.available = h.global_enabled = id !== 'codex';
    h.models = [{ id, label: id, connection_id: 'connection', supports_effort: false, efforts: [],
      supports_title: true, supports_summary: true, available: true, files: null }];
    return h;
  }) };
  const { settings: pref } = mockAccount(capabilities.harnesses);
  pref.first_use_confirmed = true;
  pref.last_root_harness_id = 'codex';
  pref.harness_preferences.opencode.default = {model:'opencode', effort: null};
  const api = Object.assign(mock.api, {
    getAccountCapabilities: vi.fn(async () => capabilities),
    getPersonalSettings: vi.fn(async () => pref),
    patchPersonalSettings: vi.fn(async () => pref),
  });
  return { api, auth, capabilities };
}

it('uses account DTOs, never probes a host or silently replaces the user’s chosen connection', async () => {
  const { api, capabilities } = ownedApi();
  const settings = useSettingsStore();
  await settings.init();
  expect(settings.configuredHarnessIds).toEqual(['codex', 'opencode', 'dsh', 'antigravity']);
  expect(settings.askableHarnessIds).toEqual(['opencode', 'dsh', 'antigravity']);
  expect(settings.newSessionHarnessId).toBe('codex');
  expect(settings.modelsFor('codex')).toHaveLength(0);
  await settings.patchGlobalSettings({ search_enabled: false });
  expect(api.patchPersonalSettings).toHaveBeenCalledOnce();
  capabilities.harnesses.forEach((h) => (h.personal_enabled = false));
  await settings.recheckConnection();
  expect(settings.askableHarnessIds).toEqual([]);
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
  const fixture=mock.state.capabilities;
  Object.assign(primary, { global_enabled: true, available: true, files: fixture.files });
  const store = useBranchStore();
  await useSettingsStore().init();
  const bid = (await useTreeStore().createTree('synthetic', 'codex')).root_branch.id;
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
