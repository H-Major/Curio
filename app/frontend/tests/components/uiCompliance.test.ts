import { workspacePinia } from '../workspaceAccount';
import { openChild } from '../openChild';
import { nextTick } from 'vue';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { createMemoryHistory, createRouter } from 'vue-router';
import App from '@/Workspace.vue';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import AppShell from '@/components/layout/AppShell.vue';
import Sidebar from '@/components/layout/Sidebar.vue';
import TreeSelector from '@/components/layout/TreeSelector.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import ApprovalCard from '@/components/workspace/ApprovalCard.vue';
import ChildPane from '@/components/workspace/ChildPane.vue';
import Composer from '@/components/workspace/Composer.vue';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import SelectionPopover from '@/components/workspace/SelectionPopover.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { computeFloatingCardPosition } from '@/lib/floatingPosition';
import {
  captureTransitionGhost,
  computeSlideDistancePx,
  playLayerSlideTransition,
  resolveLayerTransitionDirection,
} from '@/lib/layerTransition';
import { useBranchStore, useProjectStore, useSettingsStore, useTreeStore, useUsageStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

function makeNode(id: string, title: string, depth: number, parentId: string | null): BranchNodeSummary {
  return {
    id,
    tree_id: 't1',
    parent_branch_id: parentId,
    source_message_version_id: null,
    title,
    depth,
    created_at: '2026-12-14T00:00:00.000Z',
    updated_at: '2026-12-14T00:00:00.000Z',
    active_run: null,
    last_visible_status: 'completed',
  };
}

beforeEach(() => {
  localStorage.clear();
  setActivePinia(workspacePinia());
});

describe('工作区导航和审批', () => {
  it('WorkspaceHeader shows full breadcrumb when depth <= 4 and collapses middle ancestors when depth > 4', async () => {
    const shallowPath = [
      makeNode('b1', '根分支', 0, null),
      makeNode('b2', '二层', 1, 'b1'),
      makeNode('b3', '三层', 2, 'b2'),
      makeNode('b4', '四层', 3, 'b3'),
    ];

    const wrapper = mount(WorkspaceHeader, {
      props: {
        ancestorPath: shallowPath,
        childrenMap: {},
        isMobile: false,
        isSidebarCollapsed: false,
      },
    });
    expect(wrapper.find('[data-testid="breadcrumb-ellipsis"]').exists()).toBe(false);
    expect(wrapper.text()).toContain('根分支');
    expect(wrapper.get('nav').classes()).toContain('text-sm');
    expect(wrapper.text()).toContain('四层');

    // >= 6 层时折叠中间 3 层，保留 根分支 / … / 父分支 / 当前分支
    const deepPath = [
      ...shallowPath,
      makeNode('b5', '五层父节点', 4, 'b4'),
      makeNode('b6', '六层当前节点', 5, 'b5'),
    ];
    await wrapper.setProps({ ancestorPath: deepPath });

    const ellipsisBtn = wrapper.find('[data-testid="breadcrumb-ellipsis"]');
    expect(ellipsisBtn.exists()).toBe(true);
    expect(wrapper.text()).toContain('根分支');
    expect(wrapper.text()).toContain('五层父节点');
    expect(wrapper.text()).toContain('六层当前节点');

    await ellipsisBtn.trigger('click');
    expect(wrapper.text()).toContain('二层');
    expect(wrapper.text()).toContain('三层');
    expect(wrapper.get('[role="menuitem"] span').classes()).toContain('text-[13px]');
    expect(wrapper.text()).toContain('四层');
    wrapper.unmount();
  });

  it('顶栏与分支菜单保持中性色，视图切换按钮反映当前模式', async () => {
    const root = makeNode('root', '根分支', 0, null);
    const current = makeNode('current', '当前分支', 1, root.id);
    current.active_run = {
      run_id: 'run-1',
      status: 'running',
      visible_status: 'running',
      has_pending_approval: false,
    };
    const wrapper = mount(WorkspaceHeader, {
      props: {
        ancestorPath: [root, current],
        childrenMap: { root: [current] },
        hasParent: true,
        parentAnchor: { kind: 'answer', message_version_id: 'v' },
        isMobile: false,
        isSidebarCollapsed: true,
        canOpenPanorama: true,
      },
    });
    const tab = wrapper.get('[data-testid="breadcrumb-root"]');
    await tab.trigger('mouseenter');
    expect(wrapper.find('[role="menu"]').exists()).toBe(false);
    await tab.trigger('mousemove');
    const item = wrapper.get('[role="menuitem"][aria-current="page"]');
    expect(item.classes()).toContain('bg-[var(--bg-subtle)]');
    expect(item.get('.curio-status-pulse').classes()).toContain('bg-[var(--text-secondary)]');
    for (const viewMode of ['single', 'dual'] as const) {
      await wrapper.setProps({ viewMode });
      const accents = wrapper.findAll('[class*="--accent-"], [class*="--anchor-"]');
      expect(accents).toHaveLength(0);
      const toggle = wrapper.get('[data-testid="view-mode-toggle"]');
      expect(toggle.attributes('data-view-mode')).toBe(viewMode);
      expect(toggle.attributes('aria-pressed')).toBe(String(viewMode === 'dual'));
    }
    wrapper.unmount();
  });

  it('shows only current session title on mobile and restores breadcrumb path on desktop', async () => {
    const b1 = makeNode('b1', '根分支', 0, null);
    const b2 = makeNode('b2', '二层', 1, 'b1');
    const b3 = makeNode('b3', '当前会话', 2, 'b2');
    const child = makeNode('b4', '子分支', 3, 'b3');
    const wrapper = mount(WorkspaceHeader, {
      props: {
        ancestorPath: [b1, b2, b3],
        isMobile: true,
        isSidebarCollapsed: true,
        childrenMap: { b3: [child] },
        parentAnchor: { kind: 'answer', message_version_id: 'v' },
        composingChild: false,
      },
    });
    const nav = wrapper.get('nav');
    expect(nav.attributes('aria-label')).toBe('当前会话');
    expect(nav.text()).toBe('当前会话');
    expect(nav.find('[data-testid="breadcrumb-b1"]').exists()).toBe(false);
    expect(nav.find('[data-testid="breadcrumb-b2"]').exists()).toBe(false);
    expect(nav.find('[data-testid="breadcrumb-ellipsis"]').exists()).toBe(false);
    expect(nav.findAll('svg')).toHaveLength(0);

    // 点击当前会话名仍可查看并进入直接子分支
    await nav.get('[data-testid="breadcrumb-b3"]').trigger('click');
    const items = nav.findAll('[role="menuitem"]');
    expect(items.map((item) => item.text())).toEqual(['子分支']);
    await items[0].trigger('click');
    expect(wrapper.emitted('select-branch')).toEqual([['b4']]);

    // 手机端新建分支首问页只显示「新建分支」，无路径和箭头
    await wrapper.setProps({ composingChild: true });
    expect(nav.text()).toBe('新建分支');
    expect(nav.find('button').exists()).toBe(false);
    expect(nav.findAll('svg')).toHaveLength(0);

    // 回到桌面端恢复完整路径
    await wrapper.setProps({ isMobile: false, composingChild: false });
    expect(nav.attributes('aria-label')).toBe('对话路径');
    expect(nav.find('[data-testid="breadcrumb-b1"]').exists()).toBe(true);
    expect(nav.find('[data-testid="breadcrumb-b2"]').exists()).toBe(true);
    expect(nav.find('[data-testid="breadcrumb-b3"]').exists()).toBe(true);
    wrapper.unmount();
  });

  it('opens one reusable blank session without a dialog and keeps renaming independent', async () => {
    const mock = new MockCurioServer({ persist: false });
    const create = vi.spyOn(mock.api, 'catalog');
    setTransportForTest({ api: mock.api, ws: mock.ws });
    await useSettingsStore().init();
    await useSettingsStore().confirmChoice('codex', 'gpt-6-luna', 'low');
    const component = { template: '<div />' };
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { name: 'home', path: '/', component },
        { name: 'branch', path: '/trees/:treeId/branches/:branchId', component },
      ],
    });
    await router.push('/');
    const wrapper = mount(App, { global: { plugins: [router] } });
    try {
      await flushPromises();
      const body = new DOMWrapper(document.body);
      const sidebar = wrapper.getComponent(Sidebar);
      const picker = '[data-testid="harness-picker-trigger"]';
      sidebar.vm.$emit('create-tree', 'default');
      sidebar.vm.$emit('create-tree', 'default');
      await flushPromises();
      expect(body.find('form').exists()).toBe(false);
      expect(create).toHaveBeenCalledTimes(1);
      expect(create).toHaveBeenCalledWith(
        {
          kind: 'create_tree',
          body: { project_id: 'default', title: '新建对话', harness_id: 'codex', reuse_blank: true },
        },
        expect.anything(),
      );
      const tree = useTreeStore().trees[0];
      expect(tree.title).toBe('新建对话');
      expect(router.currentRoute.value.params.branchId).toBe(tree.root_branch_id);
      const branches = useBranchStore();
      await branches.loadBranch(tree.root_branch_id);
      branches.setDraft(tree.root_branch_id, '保留草稿');
      sidebar.vm.$emit('create-tree', 'default');
      await flushPromises();
      expect(router.currentRoute.value.params.branchId).toBe(tree.root_branch_id);
      expect(branches.getDraft(tree.root_branch_id)).toBe('保留草稿');
      expect(useTreeStore().trees.filter((t) => t.title === '新建对话')).toHaveLength(1);
      branches.resetAll();
      sidebar.vm.$emit('rename-branch', useTreeStore().trees[0].root);
      await nextTick();
      expect(body.find('[aria-label="重命名对话"]').exists()).toBe(true);
      expect(body.find(picker).exists()).toBe(false);
    } finally {
      wrapper.unmount();
      setTransportForTest(null);
    }
  });

  it.each([true, false])('follows a promoted active row only when previously visible (%s)', async (visible) => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    const trees = useTreeStore();
    const [, older] = await trees.fetchTrees();
    useProjectStore().toggleTreeMode();
    trees.activate(older.id);
    const wrapper = mount(TreeSelector, { props: { activeBranchId: older.root_branch_id } });
    try {
      await flushPromises();
      const pane = wrapper.get('.branch-tree').element;
      const row = wrapper.get('#branch-row-' + older.root_branch_id).element;
      pane.scrollTop = 420;
      pane.getBoundingClientRect = () => new DOMRect(0, 80, 260, 400);
      row.getBoundingClientRect = () => {
        const first = pane.querySelector('[id^="branch-row-"]') === row;
        return new DOMRect(0, first ? -340 : visible ? 360 : 500, 240, 36);
      };
      const branches = useBranchStore();
      branches.setDraft(older.root_branch_id, '继续编辑');
      await branches.flushQuestionDraftSync(older.root_branch_id);
      await useProjectStore().list(older.project_id);
      await flushPromises();
      expect(trees.trees[0].id).toBe(older.id);
      expect(pane.scrollTop).toBe(visible ? 0 : 420);
      expect(row.querySelector('[aria-current="page"]')).not.toBeNull();
    } finally {
      wrapper.unmount();
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('expands a sidebar destination and toggles the current root or branch without navigating', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    await useSettingsStore().init();
    await useSettingsStore().confirmChoice('codex', 'gpt-6-luna', 'low');
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        {
          name: 'branch',
          path: '/trees/:treeId/branches/:branchId',
          component: { template: '<div />' },
        },
      ],
    });
    await router.push('/trees/tree-raft/branches/b-raft-root');
    await useProjectStore().refresh();
    useProjectStore().toggleTreeMode();
    const wrapper = mount(App, { global: { plugins: [router] } });
    const row = (id: string) => wrapper.find('#branch-row-' + id);
    const title = (id: string) => row(id).get('button:not([aria-label])');
    const click = async (id: string) => {
      await title(id).trigger('click');
      await flushPromises();
      expect(router.currentRoute.value.params.branchId).toBe(id);
      expect(title(id).attributes('aria-current')).toBe('page');
      expect(row(id).classes()).toContain('bg-[var(--bg-sidebar-selected)]');
      expect(row(id).classes()).toContain('text-[var(--text-primary)]');
      expect(row(id).find('.absolute.left-0').exists()).toBe(false);
    };
    try {
      await flushPromises();
      const push = vi.spyOn(router, 'push');
      await row('b-raft-root').get('[aria-label="展开下级分支"]').trigger('click');
      expect(row('b-root').find('[draggable="true"]').exists()).toBe(true);
      await row('b-root').trigger('contextmenu');
      const menu = document.querySelector('[data-testid="panorama-context-menu"]');
      expect(menu?.textContent).toContain('移动到项目');
      expect(menu?.textContent).not.toMatch(/上移|下移/);
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
      expect(push).not.toHaveBeenCalled();
      expect(row('b-tco').exists()).toBe(false);

      await click('b-root');
      expect(router.currentRoute.value.params.treeId).toBe('tree-recursion');
      expect(row('b-raft-election').exists()).toBe(true);
      expect(row('b-raft-root').classes()).toContain('text-[var(--sidebar-node-text)]');
      expect(row('b-tco').classes()).toContain('text-[var(--sidebar-node-text)]');
      await row('b-tco').get('[aria-haspopup="menu"]').trigger('click');
      expect(document.querySelector('[role="menu"]')?.textContent).toContain('重命名分支');
      expect(document.querySelector('[role="menu"]')?.textContent).toContain('删除分支');
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
      expect(router.currentRoute.value.params.branchId).toBe('b-root');
      expect(row('b-tco').get('[aria-expanded]').attributes('aria-expanded')).toBe('false');
      expect(row('b-stack').exists()).toBe(false);
      await click('b-tco');
      expect(row('b-stack').exists()).toBe(true);
      await click('b-tco');
      expect(row('b-stack').exists()).toBe(false);
      await click('b-tco');
      expect(row('b-stack').exists()).toBe(true);
      await click('b-tco');
      expect(row('b-stack').exists()).toBe(false);
      expect(push).toHaveBeenCalledTimes(2);

      await click('b-root');
      expect(row('b-tco').exists()).toBe(true);
      await click('b-root');
      expect(row('b-tco').exists()).toBe(false);
      await click('b-root');
      expect(row('b-tco').exists()).toBe(true);
      expect(push).toHaveBeenCalledTimes(3);
      expect(row('b-tco').get('[aria-expanded]').attributes('aria-expanded')).toBe('false');
      await row('b-raft-root').get('[aria-label="折叠下级分支"]').trigger('click');
      expect(row('b-tco').exists()).toBe(true);
      expect(row('b-raft-election').exists()).toBe(false);
      await row('b-raft-root').get('[aria-label="展开下级分支"]').trigger('click');
      expect(router.currentRoute.value.params.branchId).toBe('b-root');
      await click('b-raft-election');
      await click('b-raft-election');
      expect(push).toHaveBeenCalledTimes(4);
      expect(row('b-tco').exists()).toBe(true);

      await router.push('/trees/tree-recursion/branches/b-ast');
      await flushPromises();
      expect(title('b-ast').attributes('aria-current')).toBe('page');
      expect(row('b-raft-election').exists()).toBe(true);
      expect(row('b-tco').get('[aria-expanded]').attributes('aria-expanded')).toBe('false');
      await router.push('/trees/tree-raft/branches/b-raft-root');
      await flushPromises();
      expect(row('b-tco').exists()).toBe(true);
      expect(row('b-raft-election').exists()).toBe(true);
    } finally {
      wrapper.unmount();
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('首问准备期间冻结输入和 Harness，Esc 不丢弃问题', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const session = await openChild('b-root', { kind: 'answer', message_version_id: 'v1' });
      session.status = 'preparing';
      session.stageMessage = '正在整理上下文并创建分支…';
      const wrapper = mount(ChildPane, { props: { session, dual: false } });
      expect(wrapper.get('[data-testid="composer-send-button"]').attributes('aria-busy')).toBe('true');
      expect(wrapper.get('textarea').attributes('disabled')).toBeDefined();
      expect(wrapper.get('[data-testid="composer-harness"]').attributes('disabled')).toBeDefined();
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
      expect(useBranchStore().childSession).toBe(session);
      wrapper.unmount();
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('ApprovalCard only sends explicit persistent consent for a persistent request', async () => {
    const card = mount(ApprovalCard, {
      props: {
        approval: {
          approval_id: 'long',
          run_id: 'run-1',
          branch_id: 'b-1',
          capability: 'attachment',
          persistent: true,
          expires_at: new Date(Date.now() + 30_000).toISOString(),
        },
      },
    });
    const grant = card.findAll('button').find((button) => button.text() === '始终允许')!;
    await grant.trigger('click');
    expect(card.emitted('reply')).toEqual([['allow_always']]);
    card.unmount();
  });

  it('ApprovalCard disables decision buttons when approval expires', () => {
    const expiredWrapper = mount(ApprovalCard, {
      props: {
        approval: {
          approval_id: 'appr-1',
          run_id: 'run-1',
          branch_id: 'b-1',
          capability: 'web_search',
          expires_at: new Date(Date.now() - 5_000).toISOString(),
        },
      },
    });

    expect(expiredWrapper.get('[data-testid="approval-countdown"]').text()).toContain('已超时');
    const buttons = expiredWrapper.findAll('button');
    expect(buttons.length).toBe(2);
    for (const btn of buttons) {
      expect(btn.attributes('disabled')).toBeDefined();
    }
    expiredWrapper.unmount();
  });
});

it('悬停路径节点仅列出其直接分支，当前分支和祖先均可跳转', async ({ onTestFinished }) => {
  const root = makeNode('root', '根分支', 0, null);
  const parent = makeNode('parent', '上一层', 1, root.id);
  const current = makeNode('current', '当前分支', 2, parent.id);
  const sibling = makeNode('sibling', '兄弟分支', 2, parent.id);
  const child = makeNode('child', '下一层', 3, current.id);
  const wrapper = mount(WorkspaceHeader, {
    attachTo: document.body,
    props: {
      ancestorPath: [root, parent, current],
      childrenMap: { root: [parent], parent: [current, sibling], current: [child] },
      isMobile: false,
      isSidebarCollapsed: false,
    },
  });
  onTestFinished(() => {
    wrapper.unmount();
    // jsdom 在键盘聚焦时留下折叠选区，避免后续划词测试收到额外的 selectionchange。
    window.getSelection()?.removeAllRanges();
  });
  const menu = '[data-testid="child-branches-popover"]';
  const parentTab = wrapper.get('[data-testid="breadcrumb-parent"]');
  const currentTab = wrapper.get('nav [aria-current="page"]');
  await parentTab.trigger('mousemove');
  expect(wrapper.get(menu).findAll('[role="menuitem"]').map((item) => item.text())).toEqual([
    current.title,
    sibling.title,
  ]);
  expect(wrapper.get(menu).get('[aria-current="page"]').text()).toBe(current.title);
  await parentTab.trigger('mouseleave');
  await currentTab.trigger('mousemove');
  expect(wrapper.findAll(menu)).toHaveLength(1);
  expect(wrapper.get(menu).findAll('[role="menuitem"]')).toHaveLength(1);
  await currentTab.trigger('mouseleave');
  await wrapper.get(menu).trigger('mouseenter');
  await wrapper.get('[data-testid="child-branch-item-child"]').trigger('click');
  expect(wrapper.find(menu).exists()).toBe(false);
  await parentTab.trigger('mousemove');
  await wrapper.get('[data-testid="child-branch-item-sibling"]').trigger('click');
  await parentTab.trigger('click');
  expect(wrapper.emitted('select-branch')).toEqual([[child.id], [sibling.id], [parent.id]]);

  await currentTab.trigger('keydown', { key: 'ArrowDown' });
  await flushPromises();
  expect(document.activeElement).toBe(wrapper.get('[role="menuitem"]').element);
  await wrapper.get('[role="menuitem"]').trigger('keydown', { key: 'Escape' });
  expect(wrapper.find(menu).exists()).toBe(false);
  expect(document.activeElement).toBe(currentTab.element);

  await wrapper.setProps({ childrenMap: {}, isMobile: true });
  await currentTab.trigger('click');
  expect(wrapper.find('[data-testid="child-branches-empty"]').exists()).toBe(true);
  document.body.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true }));
  await nextTick();
  expect(wrapper.find(menu).exists()).toBe(false);
});

describe('sidebar minimum width and floating tooltip', () => {
  it('工作区共享左栏宽度，网页刷新恢复默认，桌面端读取并保存本机宽度', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 1280, configurable: true });

    const root = document.documentElement;
    delete root.dataset.curioSidebarWidth;
    localStorage.setItem('curio.desktop.sidebar.width', '180');
    // 首次无缓存时默认为 260px，而非被 Number(null) 误压到最小值
    const wrapper1 = mount(AppShell, { global: { plugins: [workspacePinia()] } });
    const aside1 = wrapper1.get('[data-testid="desktop-sidebar"]');
    expect(aside1.attributes('style')).toContain('width: 260px');

    const other = mount(AppShell, { global: { plugins: [workspacePinia()] } });
    // 向左拖拽到小于最小宽度时，夹紧至 240px
    await wrapper1.get('[data-testid="sidebar-resizer"]').trigger('pointerdown', { button: 0 });
    window.dispatchEvent(new MouseEvent('pointermove', { clientX: 100 }));
    await flushPromises();
    expect(aside1.attributes('style')).toContain('width: 240px');
    window.dispatchEvent(new MouseEvent('pointerup'));
    expect(other.get('[data-testid="desktop-sidebar"]').attributes('style')).toContain('width: 240px');
    expect(localStorage.getItem('curio.desktop.sidebar.width')).toBe('180');
    other.unmount();
    wrapper1.unmount();

    // 旧缓存小于 240px 时加载后自动提升到 240px
    delete root.dataset.curioSidebarWidth;
    const wrapper2 = mount(AppShell, { global: { plugins: [workspacePinia()] } });
    expect(wrapper2.get('[data-testid="desktop-sidebar"]').attributes('style')).toContain('260px');
    root.dataset.curioDesktop = '';
    await flushPromises();
    expect(wrapper2.get('[data-testid="desktop-sidebar"]').attributes('style')).toContain(
      'width: 240px',
    );
    await wrapper2.get('[data-testid="sidebar-resizer"]').trigger('keydown', { key: 'End' });
    expect(localStorage.getItem('curio.desktop.sidebar.width')).toBe('420');
    wrapper2.unmount();
    delete root.dataset.curioDesktop;
    delete root.dataset.curioSidebarWidth;
    localStorage.removeItem('curio.desktop.sidebar.width');
  });

  it('keeps project actions independent of expansion and the confirmed selection', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    const directory = useProjectStore();
    await useTreeStore().fetchTrees();
    const current = directory.currentId;
    const title = '非常长的项目名'.repeat(12);
    const { target_id: other } = await directory.command({ kind: 'create_project', title });
    await directory.refresh();
    const wrapper = mount(Sidebar, { props: { activeBranchId: null } });
    try {
      const toggle = wrapper.get('#project-' + other);
      expect(toggle.element.parentElement?.classList.contains('select-none')).toBe(true);
      expect(toggle.attributes('title')).toBe(title);
      expect(toggle.text()).toBe(title);
      expect(toggle.attributes('aria-expanded')).toBe('false');
      await wrapper.get('[aria-label="在' + title + '中新建会话"]').trigger('click');
      expect(wrapper.emitted('create-tree')).toEqual([[other]]);
      expect(toggle.attributes('aria-expanded')).toBe('false');
      for (const open of [
        () => toggle.trigger('contextmenu'),
        () => wrapper.get('[aria-label="' + title + ' 的项目操作"]').trigger('click'),
      ]) {
        await open();
        const menu = document.querySelector('[role="menu"]');
        expect(menu?.textContent).toContain('归档项目');
        expect(menu?.textContent).not.toMatch(/上移|下移/);
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await nextTick();
      }
      await toggle.trigger('click');
      await flushPromises();
      expect(wrapper.text()).toContain('暂无会话');
      expect(directory.currentId).toBe(current);
      expect(wrapper.find('[id^="branch-row-"]').exists()).toBe(true);
      await wrapper.get('#projects-heading').trigger('click');
      expect(wrapper.find('[id^="branch-row-"]').exists()).toBe(false);
      expect(wrapper.find('[aria-label="新建项目"]').exists()).toBe(true);
    } finally {
      wrapper.unmount();
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('Tooltip teleports to body with fixed high-z positioning and hover delay so sidebar overflow cannot clip it', async () => {
    vi.useFakeTimers();
    const host = document.createElement('div');
    document.body.appendChild(host);

    const wrapper = mount(Tooltip, {
      attachTo: host,
      props: {
        text: '这是一个完整分支标题悬浮提示内容',
        position: 'right',
      },
      slots: {
        default: '<span class="trigger-text">截断标题</span>',
      },
    });

    try {
      const trigger = wrapper.element as HTMLElement;
      trigger.getBoundingClientRect = () =>
        ({
          left: 24,
          right: 210,
          top: 120,
          bottom: 140,
          width: 186,
          height: 20,
          x: 24,
          y: 120,
          toJSON: () => ({}),
        }) as DOMRect;

      // 鼠标刚移入时不瞬闪，满悬停延迟后才挂载至 body
      await wrapper.trigger('mouseenter');
      await flushPromises();
      expect(document.body.querySelector('[data-testid="floating-tooltip"]')).toBeNull();

      vi.advanceTimersByTime(260);
      await flushPromises();

      // 浮层挂载于 body 下而非组件内部 DOM，不受父容器 overflow 裁剪
      expect(wrapper.find('[role="tooltip"]').exists()).toBe(false);
      const floating = document.body.querySelector('[data-testid="floating-tooltip"]') as HTMLElement | null;
      expect(floating).not.toBeNull();
      expect(floating?.textContent?.trim()).toBe('这是一个完整分支标题悬浮提示内容');
      expect(floating?.className).toContain('fixed');
      expect(floating?.className).toContain('z-[60]');
      expect(floating?.style.left).toBe('218px');

      await wrapper.trigger('mouseleave');
      await flushPromises();
      expect(document.body.querySelector('[data-testid="floating-tooltip"]')).toBeNull();

      // 键盘聚焦立即显示，不等待悬停延迟
      await wrapper.trigger('focusin');
      await flushPromises();
      expect(document.body.querySelector('[data-testid="floating-tooltip"]')).not.toBeNull();
      await wrapper.trigger('focusout');
      await flushPromises();
    } finally {
      wrapper.unmount();
      host.remove();
      vi.useRealTimers();
    }
  });

  it('keeps one text area and hides missing context when tools open', async ({ onTestFinished }) => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    const branches = useBranchStore();
    const wrapper = mount(Composer, {
      props: { branchId: 'b-root' },
    });
    onTestFinished(() => {
      wrapper.unmount();
      branches.resetAll();
      mock.clearAllTimers();
      setTransportForTest(null);
    });
    const input = wrapper.get('textarea');
    const toggle = wrapper.get('[data-testid="composer-toggle"]');
    const send = '[data-testid="composer-send-button"]';
    expect(input.element.placeholder).toBe('输入你的问题…');
    expect(input.attributes('aria-label')).toBe('输入问题');
    expect(input.classes()).toContain('composer-text');
    expect(wrapper.get('[data-testid="composer-harness"]').classes()).toContain('text-sm');
    expect(wrapper.find(send).exists()).toBe(false);
    await input.trigger('focus');
    expect(input.element.placeholder).toBe('');
    await input.setValue('  ');
    expect(wrapper.find(send).exists()).toBe(false);
    await input.setValue('保留草稿');
    await input.trigger('blur');
    expect(wrapper.get(send).attributes('aria-label')).toBe('发送问题');
    expect(wrapper.get(send).text()).toBe('');
    expect(wrapper.get(send).classes()).toContain('rounded-full');
    expect(wrapper.get('[data-testid="composer-harness"]').attributes('disabled')).toBeUndefined();
    expect(wrapper.find('[data-testid="composer-quota"]').exists()).toBe(false);
    expect(toggle.attributes('aria-expanded')).toBe('false');
    expect(toggle.classes()).toContain('size-9');
    expect(wrapper.get(send).classes()).toContain('size-9');
    expect(wrapper.get(send).classes()).toContain('bg-[var(--accent-primary)]');
    expect(toggle.classes()).toContain('text-[var(--text-primary)]');
    expect(toggle.classes()).toContain('aria-expanded:bg-[var(--bg-subtle)]');
    await toggle.trigger('click');
    await flushPromises();
    const tools = new DOMWrapper(document.body).get('[data-testid="composer-tools"]');
    expect(tools.find('[data-testid="context-remaining-badge"]').exists()).toBe(false);
    expect(wrapper.get('[data-testid="composer-right-actions"]').text()).toBe(wrapper.get('[data-testid="composer-harness"]').text());
    expect(wrapper.get('textarea').element).toBe(input.element);
    await tools.trigger('keydown', { key: 'Escape' });
    expect(toggle.attributes('aria-expanded')).toBe('false');
    expect(input.element.value).toBe('保留草稿');
    await input.setValue('');
    expect(wrapper.find('[data-testid="composer-harness"]').exists()).toBe(true);
  });

  it('layerTransition resolves direction, computes single/dual slide distances, preserves scroll, and cleans up ghost layer', () => {
    expect(resolveLayerTransitionDirection({ depth: 0 }, { depth: 1 }, true)).toBe('deeper');
    expect(resolveLayerTransitionDirection({ depth: 2 }, { depth: 1 }, true)).toBe('shallower');
    expect(resolveLayerTransitionDirection({ depth: 1 }, { depth: 1 }, true)).toBe('none');
    expect(resolveLayerTransitionDirection({ depth: 0 }, { depth: 2 }, false)).toBe('none');

    // 单层与单/双互切推动整宽；双层 -> 双层按分栏比例推动
    expect(computeSlideDistancePx(1000, 'deeper', false, false, 50)).toBe(1000);
    expect(computeSlideDistancePx(1000, 'deeper', false, true, 50)).toBe(1000);
    expect(computeSlideDistancePx(1000, 'deeper', true, true, 40)).toBe(600);
    expect(computeSlideDistancePx(1000, 'shallower', true, true, 40)).toBe(400);

    // 验证快照清除 id/data-testid、同步滚动位置、以 translate3d 推挤并在结束后立即移除
    const stage = document.createElement('div');
    const content = document.createElement('div');
    content.id = 'content-root';
    content.setAttribute('data-testid', 'content-root');
    const scroller = document.createElement('div');
    scroller.setAttribute('data-testid', 'inner-scroller');
    scroller.scrollTop = 180;
    content.appendChild(scroller);
    stage.appendChild(content);
    document.body.appendChild(stage);

    const ghost = captureTransitionGhost(content);
    expect(ghost.element.getAttribute('id')).toBeNull();
    expect(ghost.element.getAttribute('data-testid')).toBeNull();
    expect(ghost.element.querySelector('[data-testid]')).toBeNull();

    const calls: Array<{ keyframes: Keyframe[] }> = [];
    let onFinishCb: (() => void) | null = null;
    const mockAnimate = (keyframes: Keyframe[]) => {
      calls.push({ keyframes });
      const anim = {
        cancel: () => undefined,
        set onfinish(fn: (() => void) | null) {
          onFinishCb = fn;
        },
        set oncancel(_fn: (() => void) | null) {
          // noop
        },
      };
      return anim as unknown as Animation;
    };
    content.animate = mockAnimate as unknown as typeof content.animate;
    ghost.element.animate = ((keyframes: Keyframe[]) => {
      calls.push({ keyframes });
      return { cancel: () => undefined } as unknown as Animation;
    }) as unknown as typeof ghost.element.animate;

    let settled = false;
    playLayerSlideTransition({
      stageEl: stage,
      contentEl: content,
      ghost,
      direction: 'deeper',
      distancePx: 600,
      onSettled: () => {
        settled = true;
      },
    });

    expect(stage.querySelector('[data-transition-ghost="true"]')).not.toBeNull();
    expect((ghost.element.firstElementChild as HTMLElement).scrollTop).toBe(180);
    expect(calls).toHaveLength(2);
    expect(calls[0].keyframes[0].transform).toBe('translate3d(600px, 0, 0)');
    expect(calls[1].keyframes[1].transform).toBe('translate3d(-600px, 0, 0)');

    // 动画结束后清理克隆节点并触发回调
    (onFinishCb as (() => void) | null)?.();
    expect(settled).toBe(true);
    expect(stage.querySelector('[data-transition-ghost="true"]')).toBeNull();
    stage.remove();
  });

  it('SelectionPopover dismisses when clicking outside or clearing text selection, while clicking inside triggers create-child', async () => {
    const outside = document.createElement('div');
    outside.textContent = '尾调用优化';
    document.body.appendChild(outside);
    const selection = window.getSelection()!;
    const selectionChange = () =>
      new Promise<void>((resolve) => {
        document.addEventListener('selectionchange', () => resolve(), { once: true });
      });
    const selected = selectionChange();
    selection.selectAllChildren(outside);
    await selected;
    expect(selection.toString()).toBe('尾调用优化');

    const wrapper = mount(SelectionPopover, {
      attachTo: outside,
      props: {
        selection: {
          branchId: 'b1',
          anchor: {
            message_version_id: 'v1',
            start_offset: 0,
            end_offset: 4,
            exact_text: '尾调用优化',
            prefix: '',
            suffix: '',
            normalization_version: 1,
          },
          rect: { top: 200, left: 200, width: 80, height: 20 },
        },
      },
    });

    const popoverEl = document.body.querySelector('[data-testid="selection-popover"]') as HTMLElement;
    expect(popoverEl).not.toBeNull();

    // 点击浮条内部按钮：触发 create-child，不误触发 dismiss
    const createBtn = popoverEl.querySelector('button') as HTMLButtonElement;
    createBtn.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    createBtn.click();
    await flushPromises();
    expect(wrapper.emitted('create-child')).toHaveLength(1);
    expect(wrapper.emitted('dismiss')).toBeUndefined();

    // 点击页面别处取消划词：立即触发 dismiss
    outside.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    await flushPromises();
    expect(wrapper.emitted('dismiss')).toHaveLength(1);

    // jsdom 与浏览器一样异步派发 selectionchange，手动再派发会重复取消。
    const cleared = selectionChange();
    selection.removeAllRanges();
    await cleared;
    await flushPromises();
    expect(wrapper.emitted('dismiss')).toHaveLength(2);

    wrapper.unmount();
    outside.remove();
  });

  it('computeFloatingCardPosition places popover near selection and avoids viewport clipping', () => {
    const card = { width: 392, height: 400 };
    const viewport = { width: 1280, height: 800 };

    // 选区靠上：优先放选区正下方
    const below = computeFloatingCardPosition(
      { top: 180, left: 420, width: 120, height: 22 },
      card,
      viewport,
    );
    expect(below.placement).toBe('bottom');
    expect(below.top).toBe(212);
    expect(below.left).toBe(284);

    // 选区靠下：下方放不下时自动翻转到选区上方
    const above = computeFloatingCardPosition(
      { top: 620, left: 420, width: 120, height: 22 },
      card,
      viewport,
    );
    expect(above.placement).toBe('top');
    expect(above.top).toBe(210);

    // 选区垂直居中且上下都不够 400px 时：自动放到右侧（或左侧）避开选文
    const right = computeFloatingCardPosition(
      { top: 360, left: 260, width: 120, height: 24 },
      card,
      viewport,
    );
    expect(right.placement).toBe('right');
    expect(right.left).toBe(390);

    // 贴近视口左缘时水平安全 clamp
    const clampedLeft = computeFloatingCardPosition(
      { top: 120, left: 8, width: 40, height: 20 },
      card,
      viewport,
    );
    expect(clampedLeft.left).toBeGreaterThanOrEqual(12);

    // 无锚点矩形时居中兜底
    const centered = computeFloatingCardPosition(null, card, viewport);
    expect(centered.placement).toBe('center');
    expect(centered.left).toBe(Math.round((1280 - 392) / 2));
  });

  it('单层首问工具默认收起，引用不预填，失焦和 Esc 不丢弃', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const session = await openChild('b-root', {
        message_version_id: 'v1',
        start_offset: 0,
        end_offset: 2,
        exact_text: '递归',
        prefix: '',
        suffix: '',
        normalization_version: 1,
      });
      const wrapper = mount(ChildPane, { props: { session, dual: false } });
      expect(wrapper.text()).toContain('我们从哪里开始？');
      expect(wrapper.get('[data-testid="source-quote-content"]').text()).toBe('递归');
      expect(wrapper.find('input[type="text"]').exists()).toBe(false);
      const input = wrapper.get('textarea');
      expect(input.element.value).toBe('');
      await input.trigger('keydown', { key: 'Escape' });
      await input.trigger('blur');
      expect(wrapper.get('[data-testid="composer-toggle"]').attributes('aria-expanded')).toBe(
        'false',
      );
      expect(useBranchStore().childSession).toBe(session);
      expect(Object.keys(mock.state.drafts)).toHaveLength(0);
      wrapper.unmount();
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('MessageBubble shows the current reply activity as visible status text', async () => {
    vi.useFakeTimers();
    try {
      const wrapper = mount(MessageBubble, {
        props: {
          branchId: 'b-stream',
          questionMessageId: 'q-1',
          questionText: '测试流式回复状态',
          questionCreatedAt: '2026-12-14T00:00:00.000Z',
          version: null,
          activeRun: {
            run_id: 'r-1',
            branch_id: 'b-stream',
            message_id: 'q-1',
            status: 'running',
            pending_approval: null,
            completed_version_id: null,
            updated_at: new Date().toISOString(),
            answer_version_id: 'av-1',
            visible_status: 'running',
            seq: 1,
            text: '',
            error: null,
            model: 'gpt-6-luna',
            effort: 'medium',
          },
        },
      });
      await flushPromises();
      const status = () => wrapper.get('[role="status"]');
      const row = () => wrapper.get('[data-execution-status-row]');
      expect(status().text()).toBe('正在思考');
      expect(row().find('.curio-status-pulse').exists()).toBe(false);
      const spinner = status().get('svg').element;
      expect(spinner.parentElement?.classList).toContain('motion-safe:animate-spin');
      expect(spinner.closest('.wave-part')).toBeNull();
      const movingText = () => row().findAll('.wave-part').map((part) => part.text()).join('');
      expect(movingText()).toBe('正在思考·0s');
      expect(row().html()).not.toContain('--accent-primary');
      expect(row().find('button').exists()).toBe(false);
      expect(row().text()).toContain('0s');
      await vi.advanceTimersByTimeAsync(12000);
      expect(movingText()).toBe('正在思考·12s');
      expect(status().get('svg').element).toBe(spinner);
      const run = wrapper.props('activeRun')!;
      await wrapper.setProps({ activeRun: { ...run, tool_activity: 'search' } });
      expect(status().text()).toBe('网页搜索中');
      expect(row().find('.wave-part').exists()).toBe(false);
      expect(status().find('svg').exists()).toBe(true);
      await wrapper.setProps({ activeRun: { ...run, tool_activity: 'attachment' } });
      expect(status().text()).toBe('读取附件中');
      await wrapper.setProps({ activeRun: { ...run, tool_activity: null } });
      expect(status().text()).toBe('正在思考');
      await wrapper.setProps({
        activeRun: { ...run, visible_status: 'queued', tool_activity: 'search' },
      });
      expect(status().text()).toBe('排队中');
      expect(status().find('svg').exists()).toBe(false);
      expect(row().text()).not.toContain('12s');
      expect(row().text()).not.toContain('0s');
      await wrapper.setProps({
        activeRun: { ...run, visible_status: 'cancelling', tool_activity: 'attachment' },
      });
      expect(status().text()).toBe('取消中');
      expect(status().find('svg').exists()).toBe(true);
      expect(status().get('[aria-hidden="true"]').classes()).toContain('motion-safe:animate-spin');
      await wrapper.setProps({ activeRun: { ...run, visible_status: 'completed' } });
      expect(wrapper.find('[role="status"]').exists()).toBe(false);
      expect(wrapper.find('[data-execution-status-row]').exists()).toBe(false);
      wrapper.unmount();
    } finally {
      vi.useRealTimers();
    }
  });

  it('侧栏找回首问，普通输入框独立，显式丢弃只删除这份首问', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const settingsStore = useSettingsStore();
      await settingsStore.init();
      const treeStore = useTreeStore();
      const branchStore = useBranchStore();
      const trees = await treeStore.fetchTrees();
      const rootId = trees[0].root_branch_id;
      await treeStore.loadTree(trees[0].id);
      await branchStore.loadBranch(rootId);

      const turn0 = branchStore.branchesById[rootId].turns[0];
      const ver = turn0.answer_versions.find((v) => v.id === turn0.active_answer_version_id)!;

      const composerWrapper = mount(Composer, {
        props: { branchId: rootId },
      });
      await flushPromises();
      expect(composerWrapper.find('[data-testid="resume-child-drafts-trigger"]').exists()).toBe(false);
      expect(composerWrapper.text()).not.toContain('恢复子分支草稿');
      composerWrapper.unmount();

      const session = await openChild(rootId, { kind: 'answer', message_version_id: ver.id });
      branchStore.updateChild({ question: '保留到显式丢弃' });
      await branchStore.flushChildDraftSync();
      branchStore.activateChild(null);
      expect(branchStore.childRows(rootId, trees[0].id)).toHaveLength(1);
      branchStore.activateChild(session);
      expect(await branchStore.discardChild()).toBe(true);
      expect(branchStore.childRows(rootId, trees[0].id)).toHaveLength(0);
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('keeps settings directly at the bottom of the sidebar and persists model changes in the node composer', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    const previousScroll = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = vi.fn();
    try {
      const settingsStore = useSettingsStore();
      const usageStore = useUsageStore();
      await settingsStore.init();

      const wrapper = mount(Sidebar, {
        props: { activeBranchId: null },
      });
      await flushPromises();

      const bottomPanel = wrapper.get('[data-testid="sidebar-bottom-panel"]');
      expect(wrapper.getComponent(TreeSelector).classes()).not.toContain('border-b');
      expect(bottomPanel.classes()).not.toContain('border-t');
      const childrenIds = Array.from(bottomPanel.element.children).map((el) =>
        el.getAttribute('data-testid'),
      );
      expect(childrenIds).toEqual(['sidebar-settings-section']);
      expect(bottomPanel.text()).toBe('设置');
      expect(bottomPanel.find('[aria-haspopup="menu"]').exists()).toBe(false);
      const tree = useTreeStore();
      const branch = useBranchStore();
      const [root] = await tree.fetchTrees();
      await tree.loadTree(root.id);
      await branch.loadBranch(root.root_branch_id);
      usageStore.applyUsageSnapshot({
        branch_id: root.root_branch_id,
        generation: 1,
        context: { seq: 9, remaining_percent: 18 },
        quota: { pool_id: mock.state.quota.pool_id, seq: 16, five_hour_percent: 64, week_percent: 0 },
      });
      const next = settingsStore.registered.get('codex')!.models.find((m) => m.id === 'gpt-5.4')!;
      next.native_id = 'provider/claude-opus-5';
      const composer = mount(Composer, { props: { branchId: root.root_branch_id } });
      const capsule = composer.get('[data-testid="composer-box"]');
      const label = capsule.get('[data-testid="composer-harness"]');
      expect(label.text()).toBe('Low');
      expect(label.find('[data-model-icon="chatgpt"]').exists()).toBe(true);
      expect(label.classes()).toContain('text-[var(--text-muted)]');
      const actions = capsule.get('[data-testid="composer-right-actions"]');
      expect(actions.text()).toBe('Low');
      expect(actions.find('[role="progressbar"]').exists()).toBe(false);
      await capsule.get('[data-testid="composer-toggle"]').trigger('click');
      const box = composer.get('[data-testid="composer-box"]');
      await flushPromises();
      expect(box.get('[data-testid="composer-harness"]').element).toBe(label.element);
      const tools = new DOMWrapper(document.body).get('[data-testid="composer-tools"]');
      expect(tools.get('[data-testid="context-remaining-value"]').text()).toBe('18%');
      expect(tools.text()).toContain('本周');
      expect(tools.text()).toContain('0%');
      expect(actions.find('[role="progressbar"]').exists()).toBe(false);
      await box.get('[data-testid="composer-toggle"]').trigger('click');
      await box.get('[data-testid="composer-harness"]').trigger('click');
      await flushPromises();
      const options = new DOMWrapper(document.body).get('[data-testid="composer-options"]');
      await options.get('[data-testid="model-picker-trigger"]').trigger('click');
      await options.get('[data-testid="model-option-gpt-5.4"]').trigger('click');
      await flushPromises();
      expect(label.text()).toBe('选强度');
      expect(label.find('[data-model-icon="claude"]').exists()).toBe(true);
      await options.get('input[type="range"]').setValue('1');
      await flushPromises();
      expect(settingsStore.defaultsFor('codex').model).toBe('gpt-5.4');
      expect(label.text()).toBe('Medium');
      expect(label.find('[data-model-icon="claude"]').exists()).toBe(true);
      expect((await mock.api.getBranch(root.root_branch_id)).next_model).toBe('gpt-5.4');
      composer.unmount();
      const settingsButton = bottomPanel.get('button.sidebar-settings');
      expect(settingsButton.text()).toBe('设置');
      expect(settingsButton.classes()).toContain('text-sm');
      await settingsButton.trigger('click');
      expect(wrapper.emitted('open-settings')).toHaveLength(1);
      expect(wrapper.find('[aria-label="项目和聊天"]').exists()).toBe(true);
      wrapper.unmount();
    } finally {
      HTMLElement.prototype.scrollIntoView = previousScroll;
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('allows choosing response_verbosity in Composer, ChildPane, and MessageBubble regenerate menu', async () => {
    const mock = new MockCurioServer({ persist: false, chunkIntervalMs: 5, prepareDelayMs: 10 });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    const previousScroll = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = vi.fn();
    try {
      const body = new DOMWrapper(document.body);
      const settingsStore = useSettingsStore();
      const treeStore = useTreeStore();
      const branchStore = useBranchStore();
      await settingsStore.init();
      await settingsStore.confirmChoice('codex','gpt-6-luna','low');
      await settingsStore.savePreferences({harness_preferences:{codex:{hidden_models:['gpt-5.4']}}});
      const trees = await treeStore.fetchTrees();
      const rootId = trees[0].root_branch_id;
      await treeStore.loadTree(trees[0].id);
      await branchStore.loadBranch(rootId);

      // 1. 从加号菜单选择回答篇幅，再输入续问。
      const composer = mount(Composer, {
        props: { branchId: rootId },
        attachTo: document.body,
      });
      const tools = composer.get('[data-testid="composer-toggle"]');
      await tools.trigger('click');
      await flushPromises();
      const menu = body.get('[data-testid="composer-tools-main"]');
      expect(menu.text()).toMatch(/上下文.*默认.*已引用的会话.*添加文件$/s);
      expect(menu.findAll('button').some((button) => button.text() === '引用会话')).toBe(true);
      const optionsList = menu.findAll('[data-testid^="verbosity-option-"]');
      expect(optionsList.map((option) => option.text())).toEqual(['默认', '简洁', '均衡', '详尽']);
      expect(optionsList[0].attributes('aria-pressed')).toBe('true');
      await menu.get('[data-testid="verbosity-option-concise"]').trigger('click');
      await tools.trigger('click');
      await composer.get('textarea').setValue('在输入框中选择简洁模式');
      expect(branchStore.getQuestionVerbosity(rootId)).toBe('concise');
      await composer.get('[data-testid="composer-send-button"]').trigger('click');
      await flushPromises();
      const latestRunId = Object.keys(mock.state.runs).pop()!;
      expect(mock.runVerbosityById[latestRunId]).toBe('concise');
      expect(settingsStore.globalSettings.response_verbosity).toBe('default');
      composer.unmount();

      // 2. 划词新建子分支时选择回答详略度「详尽」
      const turn0 = branchStore.branchesById[rootId].turns[0];
      const ver0 = turn0.answer_versions[0];
      await openChild(rootId, {
        message_version_id: ver0.id,
        start_offset: 0,
        end_offset: 2,
        exact_text: ver0.normalized_text.slice(0, 2),
        prefix: '',
        suffix: '',
        normalization_version: 1,
      });
      const childPaneWrapper = mount(ChildPane, {
        props: { session: branchStore.childSession!, dual: false },
        attachTo: document.body,
      });
      await flushPromises();
      const childOptionsRow = childPaneWrapper.get('[data-testid="composer-box"]');
      const harness = childOptionsRow.get('[data-testid="composer-harness"]');
      expect(harness.text()).toBe('Low');
      const key = branchStore.childSession!.idempotencyKey;
      await harness.trigger('click');
      await flushPromises();
      const options = body.get('[data-testid="composer-options"]');
      await options.get('[data-testid="harness-picker-trigger"]').trigger('click');
      const codex = options.get('[data-testid="harness-option-codex"]');
      expect(codex.attributes('aria-pressed')).toBe('true');
      await codex.trigger('click');
      await options.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(options.find('[data-testid="model-option-gpt-5.4"]').exists()).toBe(false);
      await options.get('button').trigger('click');
      expect(branchStore.childSession!.idempotencyKey).toBe(key);
      expect(branchStore.childSession!.model).toBe('gpt-6-luna');
      expect(branchStore.childSession!.effort).toBe('low');
      const createChild = vi.spyOn(mock.api, 'createChildBranch');
      await harness.trigger('click');
      await childOptionsRow.get('[data-testid="composer-toggle"]').trigger('click');
      await body
        .get('[data-testid="composer-tools"]')
        .get('[data-testid="verbosity-option-detailed"]')
        .trigger('click');
      expect(branchStore.childSession!.responseVerbosity).toBe('detailed');
      branchStore.updateChild({ question: '新建分支详尽追问' });
      const created = await branchStore.submitChild();
      expect(created?.runId).toBeTruthy();
      expect(createChild.mock.calls[0][1].harness_id).toBe('codex');
      expect(mock.runVerbosityById[created!.runId!]).toBe('detailed');
      childPaneWrapper.unmount();

      // 3. 重新回答配置菜单中选择回答详略度「简洁」并触发 regenerate 事件
      const combo = vi.spyOn(branchStore, 'combo').mockReturnValue(branchStore.combo(rootId));
      const bubble = mount(MessageBubble, {
        attachTo: document.body,
        props: {
          branchId: 'b-regen-verbosity-test',
          questionMessageId: turn0.question_message_id,
          questionText: turn0.question_text,
          questionCreatedAt: turn0.question_created_at,
          version: ver0,
          allVersions: turn0.answer_versions,
          canRegenerate: true,
          isLastTurn: false,
        },
      });
      await bubble.get('button[aria-label="更多操作"]').trigger('click');
      await flushPromises();
      const firstPanel = body.get('[role="dialog"][aria-label="更多操作"]');
      await firstPanel.get('button[aria-label="重新回答"]').trigger('click');
      expect(firstPanel.find('[data-testid="model-option-gpt-5.4"]').exists()).toBe(false);
      await firstPanel.get('[data-testid="model-option-gpt-6-luna"]').trigger('click');
      await firstPanel.findAll('button').find((button) => button.text() === '取消')!.trigger('click');
      await flushPromises();
      await bubble.get('button[aria-label="更多操作"]').trigger('click');
      await flushPromises();
      const panel = body.get('[role="dialog"][aria-label="更多操作"]');
      await panel.get('button[aria-label="重新回答"]').trigger('click');
      expect(panel.find('[data-testid="confirm-custom-regenerate"]').exists()).toBe(false);
      await panel.get('[data-testid="model-option-gpt-6-luna"]').trigger('click');
      const regenHarness = settingsStore.registered.get('codex')!;
      expect(regenHarness.harness_id).toBe('codex');
      const regenModel = regenHarness.models.find((m) => m.id === 'gpt-6-luna')!;
      for (const source of [regenHarness, regenModel]) {
        Object.assign(source, { search_available: false });
        await flushPromises();
        expect(panel.text()).not.toContain('联网搜索不可用');
        expect(
          panel.get('[data-testid="confirm-custom-regenerate"]').attributes('disabled'),
        ).toBeUndefined();
        Object.assign(source, { search_available: true });
        await flushPromises();
        expect(panel.text()).not.toContain('联网搜索不可用');
      }
      await panel.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(panel.find('[data-testid="model-option-gpt-5.4"]').exists()).toBe(false);
      await panel.get('[data-testid="model-picker-trigger"]').trigger('click');
      await panel.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
      await panel.get('[data-testid="verbosity-option-concise"]').trigger('click');
      await panel.get('[data-testid="confirm-custom-regenerate"]').trigger('click');
      expect(bubble.emitted('regenerate')?.[0]?.[0]).toMatchObject({
        responseVerbosity: 'concise',
      });
      expect(settingsStore.globalSettings.response_verbosity).toBe('default');
      bubble.unmount();
      combo.mockRestore();
    } finally {
      HTMLElement.prototype.scrollIntoView = previousScroll;
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });
});
