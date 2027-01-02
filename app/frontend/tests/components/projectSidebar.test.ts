import { mobileViewport } from '../mobileViewport';
import { DOMWrapper, flushPromises } from '@vue/test-utils';
import { nextTick, ref } from 'vue';
import { startWorkspaceReads } from '@/api/transport';
import { sidebarLibraryKey, useSidebarLists } from '@/composables/useSidebarLists';
import { expect, it, vi } from 'vitest';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';
import { useDevicePreferences } from '@/lib/devicePreferences';
import type { TreeList } from '@/types/api';
import { deferred, workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture();
const treeMode = 'header [role="switch"][aria-label="树形排列"]';
const more = '[aria-label="展开更多项目"]';
const less = '[aria-label="收起项目"]';
const plus = (title: string) => '[aria-label="在' + title + '中新建会话"]';

async function add(title: string) {
  const projects = useProjectStore();
  return (await projects.command({ kind: 'create_project', title })).target_id;
}

const chatGroup = 'section[aria-labelledby="chats-heading"]';
const chatRows = chatGroup + ' [id^="branch-row-"]';

it('MP-10 renders the initial project rows with the directory without a second read', async () => {
  const list = vi.spyOn(workspace.mock.api, 'listTrees');
  const { app } = await workspace.open('/app');
  const group = app.get('[data-project-id="default"]');
  expect(group.find('[id^="branch-row-"]').exists()).toBe(true);
  expect(group.find('[aria-busy="true"]').exists()).toBe(false);
  expect(list).not.toHaveBeenCalled();
});

it('MP-10 reuses saved tree mode and skips folded projects in the early directory read', async () => {
  const { api } = workspace.mock;
  const { library_id: library } = await api.listProjects();
  const device = useDevicePreferences();
  device.write(sidebarLibraryKey, library);
  const lists = useSidebarLists(ref(library));
  lists.initial('default');
  lists.toggleTreeMode();
  const projects = useProjectStore();
  await projects.refresh('active', startWorkspaceReads());
  expect(projects.treeMode).toBe(true);
  expect(projects.rowsReady('default')).toBe(true);
  expect(projects.order.default).toContain('tree-recursion');
  lists.toggleList('default');
  const next = await startWorkspaceReads().directory;
  expect(next.sidebar?.some((group) => group.project_id === 'default')).toBe(false);
});

it('MP-10 keeps partial rows visible until the full membership arrives', async () => {
  const api = workspace.mock.api;
  const directory = api.listProjects;
  vi.spyOn(api, 'listProjects').mockImplementationOnce(async (...args) => {
    const data = await directory(...args);
    data.sidebar![0].partial = true;
    return data;
  });
  const gate = deferred<void>();
  const read = api.listTrees;
  vi.spyOn(api, 'listTrees').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return read(...args);
  });
  const { app } = await workspace.open('/app');
  const group = app.get('[data-project-id="default"]');
  const row = group.get('[id^="branch-row-"]').element;
  expect(group.find('[aria-busy="true"]').exists()).toBe(false);
  expect(useProjectStore().isCurrent('default')).toBe(false);
  gate.resolve();
  await flushPromises();
  expect(useProjectStore().isCurrent('default')).toBe(true);
  expect(group.get('[id^="branch-row-"]').element).toBe(row);
});

it('MP-10 distinguishes a pending directory from a confirmed empty chat group', async () => {
  vi.useFakeTimers();
  const api = workspace.mock.api;
  const directory = deferred<void>();
  const listProjects = api.listProjects;
  vi.spyOn(api, 'listProjects').mockImplementationOnce(async () => {
    await directory.promise;
    return listProjects();
  });
  const list = vi.spyOn(api, 'listTrees');
  const { app } = await workspace.open('/app');
  const chats = app.get(chatGroup);
  await vi.advanceTimersByTimeAsync(179);
  expect(chats.find('.skeleton').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1);
  expect(chats.find('[aria-busy="true"] .skeleton').exists()).toBe(true);
  directory.resolve();
  await flushPromises();
  expect(chats.find('[aria-busy="true"]').exists()).toBe(false);
  expect(list.mock.calls.some(([pid]) => pid === 'chats')).toBe(false);
});

it('MP-11 keeps the draft on New chat across visits and rejection, publishing only on acceptance', async () => {
  const { app, router, mock } = await workspace.open();
  const input = '[data-testid="composer-section"] textarea';
  const send = '[data-testid="composer-send-button"]';
  const start = async () => {
    await app.get('#new-chat').trigger('click');
    await flushPromises();
    expect(app.get('#new-chat').attributes('aria-current')).toBe('page');
    expect(app.findAll(chatRows)).toHaveLength(0);
  };
  await start();
  const first = router.currentRoute.value.fullPath;
  await app.get(input).setValue('[超限] 草稿');
  await app.get('#branch-row-b-root').trigger('click');
  await flushPromises();
  await start();
  expect(router.currentRoute.value.fullPath).toBe(first);
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('[超限] 草稿');
  await app.get(send).trigger('click');
  await flushPromises();
  expect(app.findAll(chatRows)).toHaveLength(0);
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('[超限] 草稿');
  await app.get(input).setValue('独立聊天首问');
  await app.get(send).trigger('click');
  await vi.waitFor(() => expect(app.findAll(chatRows)).toHaveLength(1));
  expect(app.get(chatRows + ' [aria-current="page"]').text()).toContain('独立聊天首问');
  expect(app.get('#new-chat').attributes('aria-current')).toBeUndefined();
  expect((await mock.api.listTrees('default')).trees).toHaveLength(2);
  await app.get('#new-chat').trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.fullPath).not.toBe(first);
  expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('');
  expect(app.findAll(chatRows)).toHaveLength(1);
});

async function seedChats(count: number) {
  const projects = useProjectStore();
  await projects.refresh();
  for (let i = 0; i < count; i++) {
    const { root_branch: root } = await useTreeStore().openSession('chats', 'codex');
    await workspace.mock.api.submitQuestion(
      root.id,
      {
        harness_id: 'codex',
        question: '聊天' + i,
        tip_version_id: null,
        model: 'gpt-6-luna',
        effort: 'low',
      },
      'seed-' + i,
    );
    await projects.refresh();
  }
}

it('MP-10 replaces each sidebar placeholder independently and keeps loaded rows on refresh', async () => {
  await seedChats(1);
  vi.useFakeTimers();
  const api = workspace.mock.api;
  const listTrees = api.listTrees;
  let project = deferred<void>();
  const chat = deferred<void>();
  vi.spyOn(api, 'listTrees').mockImplementation(async (...args) => {
    await (args[0] === 'chats' ? chat : project).promise;
    return listTrees(...args);
  });
  const { app } = await workspace.open('/app');
  const group = app.get('[data-project-id="default"]');
  const loading = '[aria-busy="true"] .skeleton';
  await vi.advanceTimersByTimeAsync(180);
  expect(group.find(loading).exists()).toBe(true);
  expect(group.text()).not.toContain('暂无会话');
  expect(app.get(chatGroup).find(loading).exists()).toBe(true);
  await app.get('#project-default').trigger('click');
  expect(group.find(loading).exists()).toBe(false);
  chat.resolve();
  await flushPromises();
  expect(app.findAll(chatRows)).toHaveLength(1);
  expect(app.get(chatGroup).find(loading).exists()).toBe(false);
  await app.get('#project-default').trigger('click');
  await vi.advanceTimersByTimeAsync(180);
  expect(group.find(loading).exists()).toBe(true);
  project.resolve();
  await flushPromises();
  const row = group.get('[id^="branch-row-"]').element;
  expect(group.find(loading).exists()).toBe(false);

  project = deferred<void>();
  useProjectStore().expireLists();
  await vi.advanceTimersByTimeAsync(180);
  expect(group.get('[id^="branch-row-"]').element).toBe(row);
  expect(app.findAll(chatRows)).toHaveLength(1);
  expect(group.find(loading).exists()).toBe(false);
  project.resolve();
  await flushPromises();
});

it('MOB-02 returns to the current conversation when its mobile sidebar title is tapped', async ({
  onTestFinished,
}) => {
  mobileViewport(390);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  const { app, router } = await workspace.open();
  const route = router.currentRoute.value;
  const composer = app.get('[data-testid="composer-section"] textarea').element;
  useProjectStore().toggleTreeMode();
  await flushPromises();

  await app.get('[data-sidebar-trigger]').trigger('click');
  const drawer = new DOMWrapper(document.body).get('[data-sidebar-drawer]');
  const row = drawer.get('#branch-row-b-root');
  const active = row.get('[aria-current="page"]');
  const title = active.get('.sidebar-title');

  const arrow = row.get('button[aria-expanded]');
  const expanded = arrow.attributes('aria-expanded');
  await arrow.trigger('click');
  expect(arrow.attributes('aria-expanded')).not.toBe(expanded);
  expect(drawer.attributes('aria-modal')).toBe('true');

  await title.trigger('focusin');
  expect(document.body.querySelector('[role="tooltip"]')).toBeNull();
  await title.trigger('click');
  await flushPromises();

  expect(document.body.querySelector('[data-sidebar-drawer]')).toBeNull();
  expect(router.currentRoute.value).toBe(route);
  expect(app.get('[data-testid="composer-section"] textarea').element).toBe(composer);
});

it('MOB-06 keeps the mobile header action in the current group', async ({ onTestFinished }) => {
  mobileViewport(390);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  await seedChats(1);
  const { app, router, mock } = await workspace.open('/trees/tree-recursion/branches/b-tco');
  const projects = useProjectStore();
  expect(app.find(treeMode).exists()).toBe(false);
  const projectButton = app.get('header [aria-label="在当前项目中新建会话"]');
  const panorama = 'header [aria-label="全景图"]';
  expect(app.get(panorama).element.nextElementSibling).toBe(projectButton.element);
  expect(projectButton.text()).toBe('');
  await projectButton.trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.params.treeId).not.toBe('tree-recursion');
  expect(projects.currentId).toBe('default');

  const [chat] = (await mock.api.listTrees('chats')).trees;
  await router.push(`/trees/${chat.id}/branches/${chat.root_branch_id}`);
  await flushPromises();
  const newChat = 'header [aria-label="新聊天"]';
  expect(app.find(panorama).exists()).toBe(false);
  await app.get(newChat).trigger('click');
  await flushPromises();
  expect(projects.currentId).toBe('chats');
  expect(router.currentRoute.value.params.treeId).not.toBe(chat.id);

  expect(app.find(treeMode).exists()).toBe(false);
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  expect(app.find(newChat).exists()).toBe(false);
  expect(app.find(treeMode).exists()).toBe(false);
  await router.push('/trees/tree-recursion/branches/b-tco');
  await flushPromises();
  await app.get(treeMode).trigger('click');
  await flushPromises();
  vi.stubGlobal('innerWidth', 959);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  expect(app.find(treeMode).exists()).toBe(false);
  vi.stubGlobal('innerWidth', 960);
  window.dispatchEvent(new Event('resize'));
  await nextTick();
  expect(app.get(treeMode).attributes('aria-checked')).toBe('true');
});

it('MP-12 pages chats 10/20/all/10 even with projects folded and a pending draft', async () => {
  await seedChats(21);
  await useTreeStore().openSession('chats', 'codex');
  const { app } = await workspace.open('/app');
  await app.get('#projects-heading').trigger('click');
  const more = chatGroup + ' [aria-label="展开更多聊天"]';
  const less = chatGroup + ' [aria-label="收起聊天"]';
  expect(app.get('#chats-heading').attributes('aria-expanded')).toBeUndefined();
  expect(app.findAll(chatRows)).toHaveLength(10);
  expect(app.find(less).exists()).toBe(false);
  await app.get(more).trigger('click');
  await flushPromises();
  expect(app.findAll(chatRows)).toHaveLength(20);
  expect(app.find(less).exists()).toBe(true);
  await app.get(more).trigger('click');
  await flushPromises();
  expect(app.findAll(chatRows)).toHaveLength(21);
  expect(app.find(more).exists()).toBe(false);
  await app.get(less).trigger('click');
  expect(app.findAll(chatRows)).toHaveLength(10);
  expect(app.get('#projects-heading').attributes('aria-expanded')).toBe('false');
});

it('MP-13 deletes the last standalone chat and restores it on undo', async () => {
  await seedChats(1);
  const { app, router } = await workspace.open('/app');
  const body = new DOMWrapper(document.body);
  await app.get(chatRows).trigger('click');
  await flushPromises();
  await app.get(chatRows + ' [aria-haspopup="menu"]').trigger('click');
  await body.get('[data-testid="panorama-ctx-delete"]').trigger('click', {
    clientX: 210,
    clientY: 435,
  });
  await flushPromises();
  const dialog = body.get('[role="dialog"]');
  expect(dialog.text()).toContain('聊天0');
  expect(dialog.text()).not.toMatch(/5\s*秒/);
  const panel = dialog.get<HTMLElement>('.curio-modal-panel').element;
  expect(panel.style.getPropertyValue('--anchor-x')).toBe('210px');
  expect(panel.style.getPropertyValue('--anchor-y')).toBe('435px');
  await dialog.findAll('button').find((b) => b.text() === '确认删除')!.trigger('click');
  await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/app'));
  expect(app.findAll(chatRows)).toHaveLength(0);
  await body.findAll('button').find((b) => b.text() === '撤销')!.trigger('click');
  await vi.waitFor(() => expect(app.findAll(chatRows)).toHaveLength(1));
});

it('MP-13 selects a neighboring chat before the unsent draft after archiving', async () => {
  await seedChats(2);
  const draft = await useTreeStore().openSession('chats', 'codex');
  const { app, router } = await workspace.open('/app');
  const archive = async (index: number) => {
    const chat = app.findAll(chatRows)[index];
    await chat.trigger('click');
    await flushPromises();
    await chat.get('[aria-haspopup="menu"]').trigger('click');
    const menu = new DOMWrapper(document.body).findAll('[role="menuitem"]');
    await menu.find((b) => b.text() === '归档')!.trigger('click');
  };
  await archive(1);
  await vi.waitFor(() => {
    expect(app.findAll(chatRows)).toHaveLength(1);
    expect(app.find(chatRows + ' [aria-current="page"]').exists()).toBe(true);
  });
  await archive(0);
  await vi.waitFor(() =>
    expect(router.currentRoute.value.params.branchId).toBe(draft.root_branch.id),
  );
  expect(app.get('#new-chat').attributes('aria-current')).toBe('page');
});

it('MP-13 archives, restores and moves through a hover menu listing even hidden projects', async () => {
  await seedChats(1);
  const projects = useProjectStore();
  for (let i = 0; i < 7; i++) await add('项目' + i);
  const { app, mock, router } = await workspace.open('/app');
  const body = new DOMWrapper(document.body);
  const menu = (label: string) =>
    body.findAll('[role="menuitem"]').find((b) => b.text() === label)!;
  const actions = chatRows + ' [aria-haspopup="menu"]';
  await app.get(chatRows).trigger('click');
  await flushPromises();
  const url = router.currentRoute.value.fullPath;
  await app.get(actions).trigger('click');
  expect(menu('重命名')).toBeDefined();
  await menu('归档').trigger('click');
  await vi.waitFor(() => expect(app.findAll(chatRows)).toHaveLength(0));
  await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe('/app'));
  await projects.refreshArchive();
  expect(projects.archivedChats).toHaveLength(1);
  const chat = projects.archivedChats[0];
  await projects.command({
    kind: 'move_tree',
    id: chat.id,
    from: 'archived-chats',
    to: 'chats',
    revision: chat.revision,
  });
  await vi.waitFor(() => expect(app.findAll(chatRows)).toHaveLength(1));
  await app.get(chatRows).trigger('click');
  await flushPromises();
  expect(app.find('[data-project-id="default"]').exists()).toBe(false);
  await app.get(actions).trigger('click');
  await menu('移至项目').trigger('mouseenter');
  expect(body.findAll('[aria-label="移至项目"] [role="menuitem"]')).toHaveLength(8);
  expect(menu('默认项目').get<SVGElement>('.project-folder').element.style.getPropertyValue('--folder-light')).toMatch(/^#[0-9A-F]{6}$/);
  await menu('默认项目').trigger('click');
  await vi.waitFor(() => expect(projects.currentId).toBe('default'));
  expect(app.findAll(chatRows)).toHaveLength(0);
  expect((await mock.api.listTrees('default')).trees[0].id).toBe(chat.id);
  expect(router.currentRoute.value.fullPath).toBe(url);
});

it('MP-02/04 locates a deep link, pages each group separately and preserves focus and hidden selection', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  projects.toggleTreeMode();
  for (let i = 0; i < 4; i++) await add('旧项目' + i);
  const pid = await add('学习');
  const trees = useTreeStore();
  await projects.command({
    kind: 'move_tree',
    from: 'default',
    to: pid,
    id: 'tree-recursion',
    revision: (await workspace.mock.api.getTree('tree-recursion')).revision,
  });
  for (let i = 0; i < 12; i++) await trees.createTree('根' + i, 'codex', pid);
  for (let i = 0; i < 7; i++) await add('项目' + i);
  const list = vi.spyOn(workspace.mock.api, 'listTrees');
  const { app, router } = await workspace.open('/trees/tree-recursion/branches/b-stack');
  const projectCount = () => app.findAll('[data-project-id]').length;
  const roots = () => app.findAll('[id^="branch-row-"]');
  const innerMore = '[aria-label="展开学习的更多会话"]';
  const innerLess = '[aria-label="收起学习的会话"]';
  expect(projectCount()).toBe(12);
  expect(app.find('#branch-row-b-stack [aria-current="page"]').exists()).toBe(true);
  expect(projects.sidebar.projects[pid].limit).toBe(18);
  expect(app.find(innerMore).exists()).toBe(false);
  const click = async (selector: string) => {
    const button = app.get<HTMLButtonElement>(selector);
    button.element.focus();
    await button.trigger('click');
    await nextTick();
  };
  const projectLight = () => app.find(`#project-${pid} .device-light`);
  useRunStore().machineActivity = {
    revision: 1,
    generating: true,
    pending_approval: false,
    unread_completed: false,
    unread_failed: false,
    running: { 'b-stack': { project_id: pid, pending_approval: false } },
  };
  await nextTick();
  expect(projectLight().exists()).toBe(false);
  const spinner = '#branch-row-b-stack [data-status-indicator="running"]';
  expect(app.get(spinner).attributes('aria-label')).toBe('正在生成');
  await click(innerLess);
  expect(roots()).toHaveLength(6);
  expect(projectLight().exists()).toBe(false);
  expect(document.activeElement).toBe(app.get(innerMore).element);
  expect(app.find('.branch-tree [aria-current]').exists()).toBe(false);
  await click(innerMore);
  expect(roots()).toHaveLength(12);
  expect(projectLight().exists()).toBe(false);
  await click(more);
  expect(projectCount()).toBe(13);
  expect(document.activeElement).toBe(app.get(less).element);
  await click(less);
  expect(projectCount()).toBe(6);
  expect(roots()).toHaveLength(0);
  await click(more);
  expect(projectCount()).toBe(12);
  expect(roots()).toHaveLength(12);
  await click(innerMore);
  expect(app.find(spinner).exists()).toBe(true);
  expect(projectLight().exists()).toBe(false);
  expect(document.activeElement).toBe(app.get(innerLess).element);
  expect(list.mock.calls).toEqual([[pid]]);
  expect(router.currentRoute.value.params.branchId).toBe('b-stack');
  const saved = JSON.parse(
    useDevicePreferences().read('curio.sidebarLists.v1.' + projects.libraryId)!,
  );
  expect(saved.projects[pid]).toEqual({ open: true, limit: 18 });
  expect(saved.outer).toEqual({ open: true, limit: 12 });
});

it('MP-03/10 browses another project without navigation, handles a local failure and expands a root with only a draft', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  projects.toggleTreeMode();
  const pid = await add('其他项目');
  const api = workspace.mock.api;
  const raft = await api.getTree('tree-raft');
  await api.deleteBranch('b-raft-election', raft.revision);
  const t = await api.getTree(raft.id);
  await projects.refresh();
  await projects.command({
    kind: 'move_tree',
    from: 'default',
    to: pid,
    id: t.id,
    revision: t.revision,
  });
  const draft = await api.createBranchDraft(t.root_branch_id, {
    kind: 'child',
    anchor: { kind: 'answer', message_version_id: 'v-raft-root-a1' },
  });
  await api.patchDraft(draft.draft_id, { question: '稍后追问' }, draft.draft_revision);
  const { app, router } = await workspace.open();
  const list = vi.spyOn(api, 'listTrees').mockRejectedValueOnce(new Error('失败'));
  const read = vi.spyOn(api, 'getBranch');
  const topology = vi.spyOn(api, 'getTree');
  const index = vi.spyOn(api, 'listChildDrafts');
  const original = router.currentRoute.value;
  await app.get('#project-' + pid).trigger('click');
  await flushPromises();
  const section = app.get('[data-project-id="' + pid + '"]');
  await section
    .findAll('button')
    .find((b) => b.text().includes('重试'))!
    .trigger('click');
  await flushPromises();
  expect(list).toHaveBeenCalledTimes(2);
  expect(index).not.toHaveBeenCalled();
  expect(topology).not.toHaveBeenCalled();
  await section.get('[aria-label="展开下级分支"]').trigger('click');
  await flushPromises();
  expect(section.find('[data-testid="child-draft-row"]').exists()).toBe(true);
  expect(index).toHaveBeenCalledTimes(1);
  expect(app.find('#branch-row-b-root').exists()).toBe(true);
  expect(read).not.toHaveBeenCalled();
  expect(router.currentRoute.value).toBe(original);
  expect(projects.currentId).toBe('default');
});

it('MP-08 only hands input to the requested project across reversed receipts and returning to home', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  const a = await add('工作');
  const b = await add('旅行');
  const c = await add('笔记');
  await projects.refresh();
  const { app, mock, router } = await workspace.open('/projects/' + a);
  const input = '[data-testid="composer-section"] textarea';
  await app.get(input).setValue('主页草稿');
  const gate = deferred<void>();
  const original = mock.api.catalog;
  vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    const receipt = await original(...args);
    await gate.promise;
    return receipt;
  });
  await app.get(plus('旅行')).trigger('click');
  const temp = '[data-testid="pending-session"] textarea';
  await app.get(temp).setValue('只属于旅行');
  await app.get(plus('笔记')).trigger('click');
  await flushPromises();
  await vi.waitFor(() => expect(projects.currentId).toBe(c));
  const route = router.currentRoute.value;
  gate.resolve();
  await flushPromises();
  expect(router.currentRoute.value).toBe(route);
  expect(useBranchStore().getDraft(String(route.params.branchId))).toBe('');
  await app.get(plus('旅行')).trigger('click');
  await flushPromises();
  await vi.waitFor(() => {
    expect(projects.currentId).toBe(b);
    expect(app.get<HTMLTextAreaElement>(input).element.value).toBe('只属于旅行');
  });
  await app.get(plus('工作')).trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe('/app');
  expect(projects.currentId).toBe(a);
  await vi.waitFor(() =>
    expect(
      app.get<HTMLTextAreaElement>('[data-testid="home-workspace"] textarea').element.value,
    ).toBe('主页草稿'),
  );
  expect(mock.api.catalog).toHaveBeenCalledTimes(2);
});

it('MP-06 rejects foreign rows and ignores older responses after a move', async () => {
  const projects = useProjectStore();
  const trees = useTreeStore();
  const [tree] = await trees.fetchTrees();
  const pid = await add('目标');
  await projects.refresh();
  const api = workspace.mock.api;
  const old = await api.listTrees('default');
  const slow = deferred<TreeList>();
  const read = vi.spyOn(api, 'listTrees').mockReturnValueOnce(slow.promise);
  const late = projects.list('default');
  await projects.command({
    kind: 'move_tree',
    from: 'default',
    to: pid,
    id: tree.id,
    revision: tree.revision,
  });
  await projects.list(pid);
  slow.resolve(old);
  await late;
  expect(trees.rootsFor(pid).map((t) => t.id)).toEqual([tree.id]);
  expect(trees.rootsFor('default').map((t) => t.id)).not.toContain(tree.id);
  read.mockResolvedValueOnce({ ...old, catalog_revision: projects.revision, project_id: pid });
  await expect(projects.list(pid)).rejects.toThrow();
  expect(trees.rootsFor(pid)).toHaveLength(1);
});

it('MP-04 uses the full previous order to replace a deleted seventh root', async () => {
  const projects = useProjectStore();
  const trees = useTreeStore();
  const [first, next] = await trees.fetchTrees();
  for (let i = 0; i < 6; i++) await trees.createTree('最近的对话' + i, 'codex');
  const { app, router } = await workspace.open();
  expect(app.find('#branch-row-' + first.root_branch_id).exists()).toBe(true);
  await projects.command({
    kind: 'confirm',
    impact: await projects.impact('delete_tree', first.id),
  });
  await vi.waitFor(() => expect(router.currentRoute.value.params.treeId).toBe(next.id));
  await flushPromises();
  expect(app.find('#branch-row-' + next.root_branch_id + ' [aria-current]').exists()).toBe(true);
});

it('MP-06 coalesces duplicate notices and refreshes only expanded groups, including after a gap', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  const a = await add('展开');
  const b = await add('折叠');
  projects.remember('default');
  const { app, mock } = await workspace.open('/app');
  await app.get('#project-' + a).trigger('click');
  await flushPromises();
  const read = vi.spyOn(mock.api, 'listTrees');
  const version = () => ({
    library_id: projects.libraryId,
    catalog_revision: mock.state.catalog!.revision,
    project_ids: [a, b],
    tree_ids: [],
  });
  mock.state.catalog!.revision++;
  projects.invalidate(version());
  projects.invalidate(version());
  await flushPromises();
  expect(read.mock.calls.map(([id]) => id)).toEqual([a]);
  mock.state.catalog!.revision += 2;
  projects.invalidate(version());
  const afterGap = projects.invalidation;
  projects.invalidate(version());
  expect(projects.invalidation).toBe(afterGap);
  await flushPromises();
  expect(read.mock.calls.map(([id]) => id).sort()).toEqual([a, a, 'default'].sort());
  await app.get('#project-' + b).trigger('click');
  await flushPromises();
  expect(read.mock.calls.at(-1)?.[0]).toBe(b);
});

it('MP-01/07 reuses the seventh blank and preserves its draft even if device storage is unavailable', async () => {
  const projects = useProjectStore();
  await projects.refresh();
  const trees = useTreeStore();
  const { tree } = await trees.openSession('default', 'codex');
  const api = workspace.mock.api;
  const draft = await api.createBranchDraft(tree.root_branch_id, {
    kind: 'question',
    anchor: null,
  });
  await api.patchDraft(draft.draft_id, { question: '第七个根的原稿' }, draft.draft_revision);
  for (let i = 0; i < 6; i++) await trees.createTree('后来创建的对话' + i, 'codex', 'default');
  const { app, router } = await workspace.open('/app');
  const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new DOMException('unavailable', 'QuotaExceededError');
  });
  try {
    const before = projects.revision;
    expect(app.find('#branch-row-' + tree.root_branch_id).exists()).toBe(false);
    await app.get(plus('默认项目')).trigger('click');
    await flushPromises();
    expect(projects.revision).toBe(before);
    expect(router.currentRoute.value.params.treeId).toBe(tree.id);
    expect(app.find('#branch-row-' + tree.root_branch_id + ' [aria-current]').exists()).toBe(true);
    expect(
      app.get<HTMLTextAreaElement>('[data-testid="composer-section"] textarea').element.value,
    ).toBe('第七个根的原稿');
  } finally {
    write.mockRestore();
  }
});

it('TAB-01/02/06 starts flat, reveals the active path on toggle and preserves the editor and independent limits', async () => {
  const { app, router, mock } = await workspace.open('/trees/tree-recursion/branches/b-linear');
  const path = router.currentRoute.value.fullPath;
  const rows = () => app.findAll('[id^="branch-row-"]');
  expect(app.get(treeMode).attributes('aria-checked')).toBe('false');
  expect(app.get(treeMode).findAll('svg')).toHaveLength(1);
  const flatIcon = app.get(treeMode).get('svg').html();
  expect(rows()).toHaveLength(6);
  expect(rows()[0].attributes('id')).toBe('branch-row-b-linear');
  expect(new Set(rows().map((row) => row.attributes('style'))).size).toBe(1);
  expect(app.find('[aria-label="折叠下级分支"]').exists()).toBe(false);
  const input = app.get<HTMLTextAreaElement>('textarea');
  await input.setValue('继续写');
  const read = vi.spyOn(mock.api, 'getBranch');
  await app.get(treeMode).trigger('click');
  await flushPromises();
  expect(app.get(treeMode).attributes('aria-checked')).toBe('true');
  expect(app.get(treeMode).get('svg').html()).not.toBe(flatIcon);
  expect(app.find('#branch-row-b-linear [aria-current]').exists()).toBe(true);
  expect(app.find('[aria-label="折叠下级分支"]').exists()).toBe(true);
  await app.get(treeMode).trigger('click');
  await flushPromises();
  expect(rows()).toHaveLength(6);
  expect(router.currentRoute.value.fullPath).toBe(path);
  expect(app.get('textarea').element).toBe(input.element);
  expect(input.element.value).toBe('继续写');
  expect(read).not.toHaveBeenCalled();
  await router.push('/trees/tree-recursion/branches/b-root');
  await flushPromises();
  expect(app.find(treeMode).exists()).toBe(false);
  await router.push('/app');
  await flushPromises();
  expect(app.find(treeMode).exists()).toBe(false);
});

it('TAB-03/05 resolves a flat branch from its menu and navigates without reading other trees', async () => {
  const { app, mock, router } = await workspace.open('/app');
  const node = mock.state.branches['b-linear'];
  const parent = mock.state.branches[node.parent_branch_id!];
  const getTree = vi.spyOn(mock.api, 'getTree');
  const row = app.get('#branch-row-b-linear');
  expect(row.get('.sidebar-title').text()).toBe(node.title);
  expect(useTreeStore().treeDetailsById[node.tree_id]).toBeUndefined();
  await row.get('[aria-haspopup="menu"]').trigger('click');
  await flushPromises();
  const menu = new DOMWrapper(document.body).get('[role="menu"]');
  expect(menu.text()).toContain(parent.title);
  expect(menu.find('[data-testid="panorama-ctx-delete"]:disabled').exists()).toBe(false);
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
  await row.trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.params.branchId).toBe(node.id);
  expect(getTree.mock.calls.every(([id]) => id === node.tree_id)).toBe(true);
});

it('TAB-04 promotes a draft only, keeps reads stable and supports a cold child draft', async () => {
  const api = workspace.mock.api;
  const draft = await api.createBranchDraft('b-raft-root', {
    kind: 'child',
    anchor: { kind: 'answer', message_version_id: 'v-raft-root-a1' },
  });
  await api.patchDraft(draft.draft_id, { question: '继续调查' }, draft.draft_revision);
  const { app, router } = await workspace.open('/app');
  const first = () =>
    app.get('[data-project-id="default"] [id^="branch-row-"], [data-testid="child-draft-row"]');
  expect(first().attributes('data-testid')).toBe('child-draft-row');
  await first().trigger('click');
  await flushPromises();
  expect(router.currentRoute.value.query.draft).toBe(draft.draft_id);
  expect(app.get<HTMLTextAreaElement>('textarea').element.value).toBe('继续调查');
  await app.get('#branch-row-b-linear').trigger('click');
  await flushPromises();
  expect(first().attributes('data-testid')).toBe('child-draft-row');
  const branches = useBranchStore();
  branches.setDraft('b-linear', '续问');
  await branches.flushQuestionDraftSync('b-linear');
  await vi.waitFor(() => expect(first().attributes('id')).toBe('branch-row-b-linear'));
  expect(app.findAll('[data-testid="child-draft-row"]')).toHaveLength(1);
});

it('TAB-06 keeps the latest choice when paging finishes after a switch and restores device preferences', async () => {
  const { app, mock } = await workspace.open('/trees/tree-recursion/branches/b-linear');
  const projects = useProjectStore();
  const read = mock.api.listTrees;
  const gate = deferred<void>();
  vi.spyOn(mock.api, 'listTrees').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return read(...args);
  });
  await app.get('[aria-label="展开默认项目的更多会话"]').trigger('click');
  await flushPromises();
  await app.get(treeMode).trigger('click');
  gate.resolve();
  await flushPromises();
  expect(app.get(treeMode).attributes('aria-checked')).toBe('true');
  await app.get('#branch-row-b-root [aria-label="折叠下级分支"]').trigger('click');
  expect(app.findAll('[id^="branch-row-"]')).toHaveLength(2);
  const prefs = useSidebarLists(ref(projects.libraryId));
  prefs.restore();
  expect(prefs.treeMode.value).toBe(true);
  await app.get(treeMode).trigger('click');
  await flushPromises();
  expect(app.findAll('[id^="branch-row-"]')).toHaveLength(Object.keys(mock.state.branches).length);
  prefs.restore();
  expect(prefs.treeMode.value).toBe(false);
});

it('DEV-01 selects the deployment folder at creation and uses only Curio models', async () => {
  const { app, mock } = await workspace.open();
  const before = useSettingsStore().newSessionCombo('codex');
  const catalog = vi.spyOn(mock.api, 'catalog');
  const body = new DOMWrapper(document.body);
  const click = async (label: string) => {
    await body
      .findAll('button')
      .find((b) => b.text().includes(label))!
      .trigger('click');
    await flushPromises();
  };
  await app.get('[aria-label="新建项目"]').trigger('click');
  await click('工作目录（可选）');
  await vi.waitFor(() => expect(body.find('[aria-label="部署机绝对路径"]').exists()).toBe(true));
  const input = body.get('[aria-label="部署机绝对路径"]');
  await input.setValue('/workspace/sample');
  await body.findAll('form').at(-1)!.trigger('submit');
  await flushPromises();
  await click('选择此目录');
  await click('创建');
  await vi.waitFor(() =>
    expect(useProjectStore().current?.development?.path).toBe('/workspace/sample'),
  );
  expect(catalog).toHaveBeenCalledWith(
    { kind: 'create_project', title: 'sample', working_directory: '/workspace/sample' },
    expect.anything(),
  );
  const settings = useSettingsStore();
  expect(settings.newSessionCombo('codex')).toEqual(before);
  expect(settings.modelsFor('codex').map((m) => m.id)).not.toContain('@native');
  const projects = useProjectStore();
  const pid = projects.currentId;
  const { root_branch: root } = await useTreeStore().openSession(pid, 'codex');
  const choice = { model: 'gpt-5.4', effort: 'high' };
  await mock.api.submitQuestion(
    root.id,
    { harness_id: 'codex', tip_version_id: null, question: '记住组合', ...choice },
    'dev-choice',
  );
  await vi.waitFor(() => expect(settings.newSessionCombo('codex', pid)).toEqual(choice));
  const next = await useTreeStore().openSession(pid, settings.sessionHarness(pid));
  expect(mock.state.branches[next.root_branch.id]).toMatchObject({
    next_model: choice.model,
    next_effort: choice.effort,
  });
  await app.get('#new-chat').trigger('click');
  await vi.waitFor(() => expect(useProjectStore().currentId).toBe('chats'));
  expect(useSettingsStore().newSessionCombo('codex')).toEqual(before);
});

it('shows blue/red unread dots on tabs and collapsed containers, and clears on visible entry', async () => {
  const originalTitle = document.title;
  const { app, mock } = await workspace.open();
  const markSpy = vi.spyOn(mock.api, 'markBranchRead');
  const pid = await add('未读项目');
  await useProjectStore().refresh();
  const { root_branch: root } = await useTreeStore().openSession(pid, 'codex');
  await useProjectStore().refresh();
  await vi.waitFor(() => expect(app.find(`#project-${pid}`).exists()).toBe(true));
  await app.get(`#project-${pid}`).trigger('click');
  await vi.waitFor(() => expect(app.find(`#branch-row-${root.id}`).exists()).toBe(true));

  // Switch back to default branch so the new branch finishes in background.
  await app.get('#branch-row-b-root').trigger('click');
  await flushPromises();

  // Trigger a completed run on the background branch -> blue dot on tab, title unchanged.
  await mock.api.submitQuestion(
    root.id,
    { harness_id: 'codex', tip_version_id: null, question: '后台问题', model: 'gpt-6-luna', effort: 'low' },
    'unread-bg-ok',
  );
  await vi.waitFor(() => {
    const dot = app.find(`#branch-row-${root.id} [data-status-indicator="unread"]`);
    expect(dot.exists()).toBe(true);
    expect(dot.classes()).toContain('bg-[#3988f5]');
  });
  expect(document.title).toBe(originalTitle);

  expect(app.find(`#project-${pid} .device-light`).exists()).toBe(false);
  // Collapse the project -> project row displays aggregated blue dot.
  await app.get(`#project-${pid}`).trigger('click');
  await flushPromises();
  expect(app.get(`#project-${pid} .device-light`).attributes('data-status-indicator')).toBe('unread');

  // Collapse outer Projects heading -> heading shows aggregated blue dot.
  await app.get('#projects-heading').trigger('click');
  await flushPromises();
  expect(app.get('#projects-heading [data-status-indicator="unread"]').classes()).toContain(
    'bg-[#3988f5]',
  );

  // Re-open Projects heading & project, then click the unread branch -> dot clears and API called.
  await app.get('#projects-heading').trigger('click');
  await flushPromises();
  await app.get(`#project-${pid}`).trigger('click');
  await flushPromises();
  await app.get(`#branch-row-${root.id}`).trigger('click');
  await flushPromises();
  await vi.waitFor(() => {
    expect(markSpy).toHaveBeenCalledWith(root.id, 1);
    expect(app.find(`#branch-row-${root.id} [data-status-indicator]`).exists()).toBe(false);
  });

  // Create a child branch that fails in background -> collapsed root in tree mode shows red dot.
  const tip = mock.state.branches[root.id].turns.at(-1)!.active_answer_version_id!;
  await app.get('#branch-row-b-linear').trigger('click');
  await flushPromises();
  await app.get(treeMode).trigger('click');
  await flushPromises();
  if (useTreeStore().isExpanded(root.id)) {
    useTreeStore().toggleExpand(root.id);
    await nextTick();
  }
  const childAcc = await mock.api.createChildBranch(
    root.id,
    {
      revision: mock.state.trees[root.tree_id].summary.revision,
      anchor: { kind: 'answer', message_version_id: tip },
      question: '[失败] 后台失败子分支',
      harness_id: 'codex',
      model: 'gpt-6-luna',
      effort: 'low',
    },
    'unread-bg-fail',
  );
  let childBranchId = '';
  await vi.waitFor(async () => {
    const req = await mock.api.getRequest(childAcc.request_id);
    expect(req.status).toBe('ready');
    const run = await mock.api.getRun(req.run_id!);
    expect(run.visible_status).toBe('failed');
    childBranchId = run.branch_id;
  });

  // Collapsed parent root shows red dot; collapsed project also shows red dot (priority over green).
  await vi.waitFor(() => {
    const dot = app.find(`#branch-row-${root.id} [data-status-indicator="danger"]`);
    expect(dot.exists()).toBe(true);
    expect(dot.classes()).toContain('bg-[var(--status-danger)]');
  });
  await app.get(`#project-${pid}`).trigger('click');
  await flushPromises();
  expect(app.get(`#project-${pid} .device-light`).attributes('data-status-indicator')).toBe('danger');

  // Expand project & root, open failed child -> red dot clears.
  await app.get(`#project-${pid}`).trigger('click');
  await flushPromises();
  await app.get(`#branch-row-${root.id} [aria-label="展开下级分支"]`).trigger('click');
  await flushPromises();
  await vi.waitFor(() =>
    expect(app.find(`#branch-row-${childBranchId} [data-status-indicator="danger"]`).exists()).toBe(
      true,
    ),
  );
  await app.get(`#branch-row-${childBranchId}`).trigger('click');
  await flushPromises();
  await vi.waitFor(() => {
    expect(markSpy).toHaveBeenCalledWith(childBranchId, 1);
    expect(app.find(`#branch-row-${childBranchId} [data-status-indicator]`).exists()).toBe(false);
  });
  expect(document.title).toBe(originalTitle);
});

it('auto-reads actively viewed branch on completion unless tab is hidden or settings overlay is open', async () => {
  const { app, mock } = await workspace.open();
  const viewing = vi.spyOn(mock.ws, 'setViewing');
  const markSpy = vi.spyOn(mock.api, 'markBranchRead');
  const pid = await add('前台已读');
  await useProjectStore().refresh();
  const { root_branch: root } = await useTreeStore().openSession(pid, 'codex');
  await useProjectStore().refresh();
  await vi.waitFor(() => expect(app.find(`#project-${pid}`).exists()).toBe(true));
  await app.get(`#project-${pid}`).trigger('click');
  await vi.waitFor(() => expect(app.find(`#branch-row-${root.id}`).exists()).toBe(true));

  await app.get(`#branch-row-${root.id}`).trigger('click');
  await flushPromises();

  expect(viewing).toHaveBeenLastCalledWith([root.id]);
  viewing.mockClear();
  mock.ws.reconnect();
  await vi.waitFor(() => expect(viewing).toHaveBeenCalledWith([root.id]));

  // Foreground visible run finishes -> immediately auto-marked read, no unread dot left behind.
  await mock.api.submitQuestion(
    root.id,
    { harness_id: 'codex', tip_version_id: null, question: '前台完成', model: 'gpt-6-luna', effort: 'low' },
    'fg-ok',
  );
  await vi.waitFor(() => expect(markSpy).toHaveBeenCalledWith(root.id, 1));
  expect(app.find(`#branch-row-${root.id} [data-status-indicator]`).exists()).toBe(false);

  // When settings overlay obscures the branch, completion stays unread until settings closes.
  const tip = mock.state.branches[root.id].turns.at(-1)!.active_answer_version_id!;
  useBranchStore().setReadingObscured(true);
  await mock.api.submitQuestion(
    root.id,
    { harness_id: 'codex', tip_version_id: tip, question: '遮挡期间完成', model: 'gpt-6-luna', effort: 'low' },
    'obscured-ok',
  );
  await vi.waitFor(() =>
    expect(app.find(`#branch-row-${root.id} [data-status-indicator="unread"]`).exists()).toBe(true),
  );
  expect(markSpy).not.toHaveBeenCalledWith(root.id, 2);
  expect(viewing).toHaveBeenLastCalledWith([]);

  useBranchStore().setReadingObscured(false);
  await flushPromises();
  await vi.waitFor(() => {
    expect(viewing).toHaveBeenLastCalledWith([root.id]);
    expect(markSpy).toHaveBeenCalledWith(root.id, 2);
    expect(app.find(`#branch-row-${root.id} [data-status-indicator]`).exists()).toBe(false);
  });
});

it('changes only the folder color, supports custom and random, and rolls back a failed save', async () => {
  const { app, mock } = await workspace.open('/app');
  const projects = useProjectStore();
  const body = new DOMWrapper(document.body);
  const row = app.get('[data-project-id="default"]');
  const folder = () => row.get<SVGElement>('.project-folder').element.style;
  const current = () => projects.projects.find((p) => p.id === 'default')!.icon_color;
  const openPalette = async () => {
    await row.get('[aria-haspopup="menu"]').trigger('click');
    await body
      .findAll('[role="menuitem"]')
      .find((item) => item.text() === '更改图标颜色')!
      .trigger('click');
    expect(body.findAll('[role="menuitemradio"]')).toHaveLength(12);
  };
  const saved = async () => {
    await vi.waitFor(() => expect(projects.savingColors.size).toBe(0));
    expect((await mock.api.listProjects()).projects[0].icon_color).toBe(current());
  };

  expect(current()).toMatch(/^#[0-9A-F]{6}$/);
  await openPalette();
  await body.get('[role="menuitemradio"][aria-label="宝蓝"]').trigger('click');
  expect(current()).toBe('#4078E5');
  await saved();
  await openPalette();
  expect(body.get('[aria-label="宝蓝"]').attributes('aria-checked')).toBe('true');
  await body.get('input[aria-label="自定义颜色"]').setValue('#ffffff');
  await saved();
  expect(current()).toBe('#FFFFFF');
  expect(folder().getPropertyValue('--folder-dark')).toBe('#FFFFFF');
  expect(folder().getPropertyValue('--folder-light')).not.toBe('#FFFFFF');
  await row.get('#project-default').trigger('click');
  expect(folder().getPropertyValue('--folder-dark')).toBe('#FFFFFF');
  await openPalette();
  await body
    .findAll('[role="menuitem"]')
    .find((item) => item.text() === '随机换一个')!
    .trigger('click');
  await saved();
  const random = current();
  expect(random).not.toBe('#FFFFFF');
  await openPalette();
  vi.spyOn(mock.api, 'catalog').mockRejectedValueOnce(new Error('保存失败'));
  await body.get('[role="menuitemradio"][aria-checked="false"]').trigger('click');
  await saved();
  expect(current()).toBe(random);
});

it('DEV-15 项目菜单按需预览及跨 Harness 多选，隐藏已导入项并保留失败项', async () => {
  const { app, mock } = await workspace.open('/app');
  const body = new DOMWrapper(document.body);
  const projects = useProjectStore();
  const bound = await projects.command({
    kind: 'create_project',
    title: 'CurioTree',
    working_directory: '/workspace/test',
  });
  const project = bound.project!;
  await projects.refresh();
  await flushPromises();
  const rows = ['codex', 'opencode', 'opencode'].map((harness_id, i) => ({
    session_id: String(i).repeat(64),
    title: '会话' + i,
    harness_id,
    updated_at: '2026-12-31T09:00:00Z',
    model: i ? 'claude-sonnet-4' : 'gpt-6-luna',
    count: null,
  }));
  const transfer = deferred<{ imported: string[]; skipped: string[]; failed: string[] }>();
  const dev = vi.spyOn(mock.api, 'development').mockImplementation(async <T>(path: string) => {
    if (path.endsWith('/list')) return { sessions: rows, unavailable: [] } as T;
    if (path.endsWith('/preview'))
      return { turns: [{ question: '原始提问', answer: '历史回答', model: 'gpt-6-luna' }] } as T;
    return (await transfer.promise) as T;
  });
  const open = async () => {
    await app.get('[data-project-id="' + project.id + '"] [aria-haspopup="menu"]').trigger('click');
    await body
      .findAll('[role="menuitem"]')
      .find((b) => b.text() === '导入会话')!
      .trigger('click');
    await vi.waitFor(() => expect(body.find('[aria-label="导入会话"]').exists()).toBe(true));
    await flushPromises();
  };
  const dialog = () => body.get('[aria-label="导入会话"]');
  const click = async (name: string) => {
    await dialog()
      .findAll('button')
      .find((b) => b.text() === name)!
      .trigger('click');
    await flushPromises();
  };
  await open();
  expect(dev).toHaveBeenCalledTimes(1);
  expect(dialog().findAll('article .harness-icon')).toHaveLength(3);
  expect(dialog().findAll('article .model-icon')).toHaveLength(3);
  expect(dialog().findAll('input:checked')).toHaveLength(0);
  expect(dialog().text()).not.toContain('Antigravity');
  await click('会话0');
  expect(dialog().text()).toContain('历史回答');
  await click('选中会话');
  await click('返回列表');
  await click('OpenCode');
  expect(dialog().findAll('article .harness-icon')).toHaveLength(0);
  expect(dialog().findAll('article .model-icon')).toHaveLength(2);
  await click('全选');
  await click('取消全选');
  expect(dialog().text()).toContain('导入（1）');
  await click('选最近 10 条');
  expect(dialog().findAll('input:checked')).toHaveLength(2);
  await dialog().get('[aria-label="选择最近会话条数"]').trigger('click');
  await flushPromises();
  const custom = body.get('[aria-label="自定义条数"]');
  await custom.setValue('0');
  expect(body.get('[aria-label="应用自定义条数"]').attributes('disabled')).toBeDefined();
  await custom.setValue('1');
  await body.get('[aria-label="最近会话条数"] form').trigger('submit');
  await flushPromises();
  expect(dialog().findAll('input:checked').map((el) => el.attributes('aria-label'))).toEqual([
    '导入 会话1',
  ]);
  expect(dialog().text()).toContain('导入（2）');
  await click('全选');
  await click('导入（3）');
  expect(dev).toHaveBeenLastCalledWith(
    '/development/sessions/import',
    {
      project_id: project.id,
      development_id: project.development!.id,
      session_ids: rows.map((r) => r.session_id),
    },
    expect.any(AbortSignal),
  );
  await click('收起');
  expect(body.find('[aria-label="导入会话"]').exists()).toBe(false);
  transfer.resolve({
    imported: [rows[0].session_id],
    skipped: [rows[1].session_id],
    failed: [rows[2].session_id],
  });
  await flushPromises();
  await open();
  expect(dialog().findAll('article')).toHaveLength(1);
  expect(dialog().text()).toContain('会话2');
  expect(dialog().findAll('input:checked')).toHaveLength(1);
});

it('renames desktop sessions inline on Enter or blur and discards blank names', async () => {
  const { app } = await workspace.open();
  const edit = async (id: string) => {
    const row = app.get('#branch-row-' + id);
    await row.get('[draggable="true"]').trigger('dblclick');
    const field = row.get<HTMLInputElement>('input');
    expect(document.activeElement).toBe(field.element);
    expect(field.element.selectionStart).toBe(0);
    expect(field.element.selectionEnd).toBe(field.element.value.length);
    return field;
  };

  const root = await edit('b-root');
  await root.setValue('  新会话  ');
  await root.trigger('keydown', { key: 'Enter', isComposing: true });
  expect(document.activeElement).toBe(root.element);
  await root.trigger('keydown', { key: 'Enter' });
  await flushPromises();
  expect(app.get('#branch-row-b-root').text()).toContain('新会话');

  const blank = await edit('b-root');
  await blank.setValue('   ');
  blank.element.blur();
  await flushPromises();
  expect(app.get('#branch-row-b-root').text()).toContain('新会话');

  const child = await edit('b-stack');
  await child.setValue('新分支');
  child.element.blur();
  await flushPromises();
  expect(app.get('#branch-row-b-stack').text()).toContain('新分支');
});
