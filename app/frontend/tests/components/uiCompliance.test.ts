import { useDevicePreferences } from '@/lib/devicePreferences';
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
import BranchTree from '@/components/layout/BranchTree.vue';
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

  it('顶栏与分支菜单只在当前单层或双层图标上使用主题色', async () => {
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
      expect(accents.map((el) => el.attributes('data-testid'))).toEqual([`view-mode-${viewMode}`]);
    }
    wrapper.unmount();
  });

  it('keeps all ancestors reachable when a narrow draft header folds the path', async () => {
    const wrapper = mount(WorkspaceHeader, {
      props: {
        ancestorPath: [
          makeNode('b1', '根分支', 0, null),
          makeNode('b2', '二层', 1, 'b1'),
          makeNode('b3', '父分支', 2, 'b2'),
        ],
        isMobile: true,
        isSidebarCollapsed: true,
        childrenMap: {},
        parentAnchor: { kind: 'answer', message_version_id: 'v' },
        composingChild: true,
      },
    });
    const nav = wrapper.get('nav');
    expect(nav.text()).toBe('根分支新建分支');
    await nav.get('[data-testid="breadcrumb-ellipsis"]').trigger('click');
    const items = nav.findAll('[role="menuitem"]');
    expect(items).toHaveLength(2);
    await items[1].trigger('click');
    expect(wrapper.emitted('select-branch')).toEqual([['b3']]);
    wrapper.unmount();
  });

  it('opens one reusable blank session without a dialog and keeps renaming independent', async () => {
    const mock = new MockCurioServer({ persist: false });
    const create = vi.spyOn(mock.api, 'catalog');
    setTransportForTest({ api: mock.api, ws: mock.ws });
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
      sidebar.vm.$emit('create-tree');
      sidebar.vm.$emit('create-tree');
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
      sidebar.vm.$emit('create-tree');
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
    trees.activate(older.id);
    const wrapper = mount(BranchTree, { props: { activeBranchId: older.root_branch_id } });
    try {
      const pane = wrapper.get('.branch-tree').element;
      const row = wrapper.get('#branch-row-' + older.root_branch_id).element;
      pane.scrollTop = 420;
      pane.getBoundingClientRect = () => new DOMRect(0, 80, 260, 400);
      row.getBoundingClientRect = () => {
        const first = !row.parentElement?.previousElementSibling;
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
    const wrapper = mount(App, { global: { plugins: [router] } });
    const row = (id: string) => wrapper.find('#branch-row-' + id);
    const title = (id: string) => row(id).get('button:not([aria-label])');
    const click = async (id: string) => {
      await title(id).trigger('click');
      await flushPromises();
      expect(router.currentRoute.value.params.branchId).toBe(id);
      expect(title(id).attributes('aria-current')).toBe('page');
      expect(row(id).classes()).toContain('bg-[var(--accent-primary-soft)]');
      expect(row(id).classes()).toContain('text-[var(--text-primary)]');
      expect(row(id).find('.absolute.left-0').exists()).toBe(false);
    };
    try {
      await flushPromises();
      const push = vi.spyOn(router, 'push');
      await row('b-raft-root').get('[aria-label="展开下级分支"]').trigger('click');
      expect(row('b-root').find('[draggable]').exists()).toBe(false);
      await row('b-root').trigger('contextmenu');
      const menu = document.querySelector('[data-testid="panorama-context-menu"]');
      expect(menu?.textContent).toContain('移动到项目');
      expect(menu?.textContent).not.toMatch(/上移|下移/);
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
      expect(push).not.toHaveBeenCalled();
      expect(row('b-tco').exists()).toBe(false);

      await click('b-root');
      expect(router.currentRoute.value.params.treeId).toBe('tree-recursion');
      expect(row('b-raft-election').exists()).toBe(false);
      expect(row('b-raft-root').classes()).toContain('text-[var(--sidebar-node-text)]');
      expect(row('b-tco').classes()).toContain('text-[var(--sidebar-node-text)]');
      await row('b-tco').get('[aria-label="折叠下级分支"]').trigger('click');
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
      await row('b-raft-root').get('[aria-label="展开下级分支"]').trigger('click');
      expect(row('b-tco').exists()).toBe(false);
      expect(row('b-raft-election').exists()).toBe(true);
      expect(router.currentRoute.value.params.branchId).toBe('b-root');
      await click('b-raft-election');
      await click('b-raft-election');
      expect(push).toHaveBeenCalledTimes(4);
      expect(row('b-tco').exists()).toBe(false);

      await router.push('/trees/tree-recursion/branches/b-ast');
      await flushPromises();
      expect(title('b-ast').attributes('aria-current')).toBe('page');
      expect(row('b-raft-election').exists()).toBe(false);
      expect(row('b-tco').get('[aria-expanded]').attributes('aria-expanded')).toBe('false');
      await router.push('/trees/tree-raft/branches/b-raft-root');
      await flushPromises();
      expect(row('b-tco').exists()).toBe(false);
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
      expect(wrapper.text()).toContain(session.stageMessage);
      expect(wrapper.get('textarea').attributes('disabled')).toBeDefined();
      await wrapper.get('[data-testid="composer-toggle"]').trigger('click');
      expect(
        wrapper.get('[data-testid="harness-picker-trigger"]').attributes('disabled'),
      ).toBeDefined();
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
      expect(useBranchStore().childSession).toBe(session);
      wrapper.unmount();
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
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
  it('defaults desktop sidebar to 260px and enforces 240px minimum width on drag and stored value', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 1280, configurable: true });

    // 首次无缓存时默认为 260px，而非被 Number(null) 误压到最小值
    const wrapper1 = mount(AppShell);
    const aside1 = wrapper1.get('[data-testid="desktop-sidebar"]');
    expect(aside1.attributes('style')).toContain('width: 260px');

    // 向左拖拽到小于最小宽度时，夹紧至 240px
    await wrapper1.get('[data-testid="sidebar-resizer"]').trigger('pointerdown', { button: 0 });
    window.dispatchEvent(new MouseEvent('pointermove', { clientX: 100 }));
    await flushPromises();
    expect(aside1.attributes('style')).toContain('width: 240px');
    window.dispatchEvent(new MouseEvent('pointerup'));
    expect(useDevicePreferences().read('curiotree.sidebar.width')).toBe('240');
    wrapper1.unmount();

    // 旧缓存小于 240px 时加载后自动提升到 240px
    useDevicePreferences().write('curiotree.sidebar.width', '180');
    const wrapper2 = mount(AppShell);
    expect(wrapper2.get('[data-testid="desktop-sidebar"]').attributes('style')).toContain(
      'width: 240px',
    );
    wrapper2.unmount();
  });

  it('TreeSelector keeps the new tree button beside a shrinkable project selector', async () => {
    const directory = useProjectStore();
    directory.projects = [
      {
        id: 'p1',
        title: '非常长的项目名称'.repeat(12),
        state: 'active',
        tree_count: 0,
        branch_count: 0,
        created_at: '',
        updated_at: '',
        archived_at: null,
      },
    ];
    directory.currentId = 'p1';
    const wrapper = mount(TreeSelector);
    const switcherRow = wrapper.get('[data-testid="tree-switcher-row"]');
    const switcher = switcherRow.get('button[aria-label="切换项目"]');
    const createBtn = switcherRow.get('button[aria-label="新建对话"]');
    expect(switcherRow.classes()).toContain('flex');
    expect(switcher.classes()).toContain('text-sm');
    expect(switcher.get('span').classes()).toContain('truncate');
    expect(switcher.attributes('title')).toBe(directory.projects[0].title);
    expect(createBtn.classes()).toContain('shrink-0');
    expect(createBtn.classes()).toContain('size-9');
    expect(createBtn.classes()).toContain('bg-[var(--accent-primary-soft)]');
    expect(createBtn.classes()).toContain('text-[var(--accent-primary)]');
    expect(switcher.classes()).toContain('h-9');

    expect(wrapper.find('[data-testid="open-panorama-button"]').exists()).toBe(false);

    const switcherWrapper = switcherRow.element.firstElementChild;
    expect(switcherWrapper?.contains(switcher.element)).toBe(true);
    expect(switcherWrapper?.className).toContain('min-w-0');
    expect(switcherWrapper?.className).toContain('flex-1');
    expect(switcherWrapper?.nextElementSibling).toBe(createBtn.element);
    await createBtn.trigger('click');
    expect(wrapper.emitted('create-tree')).toHaveLength(1);
    expect(wrapper.find('[role="menu"]').exists()).toBe(false);
    await switcher.trigger('click');
    expect(wrapper.get('[role="menu"]').text()).toContain('新建项目');
    expect(wrapper.emitted('create-tree')).toHaveLength(1);
    wrapper.unmount();
  });

  it('orders projects from right-click or the action button without selecting or dragging', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    const directory = useProjectStore();
    await useTreeStore().fetchTrees();
    const current = directory.currentId;
    const { target_id: other } = await directory.command({ kind: 'create_project', title: '其他项目' });
    await directory.refresh();
    const wrapper = mount(TreeSelector);
    const action = (label: string) => wrapper.findAll('button').find((b) => b.text() === label)!;
    const order = () => directory.projects.map((p) => p.id);
    try {
      await wrapper.get('[aria-label="切换项目"]').trigger('click');
      expect(wrapper.find('[draggable], [title="拖动排序"]').exists()).toBe(false);
      const more = wrapper.get('[aria-label="其他项目 的项目操作"]');
      await wrapper.get('[role="menuitem"][title="其他项目"]').trigger('contextmenu');
      expect(more.attributes('aria-expanded')).toBe('true');
      expect(action('上移').element.disabled).toBe(true);
      await action('下移').trigger('click');
      await flushPromises();
      expect(order()).toEqual([current, other]);
      expect(action('下移').element.disabled).toBe(true);
      await more.trigger('click');
      expect(more.attributes('aria-expanded')).toBe('false');
      await more.trigger('click');
      await action('上移').trigger('click');
      await flushPromises();
      expect(order()).toEqual([other, current]);
      expect(directory.currentId).toBe(current);
      expect(wrapper.get('[role="menuitem"]').text()).toBe('新建项目');
    } finally {
      wrapper.unmount();
      directory.dispose();
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('Tooltip teleports to body with fixed high-z positioning so sidebar overflow cannot clip it', async () => {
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

    await wrapper.trigger('mouseenter');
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

    wrapper.unmount();
    host.remove();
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
    expect(wrapper.find('[data-testid="composer-harness"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="composer-quota"]').exists()).toBe(false);
    expect(toggle.attributes('aria-expanded')).toBe('false');
    expect(toggle.classes()).toContain('size-9');
    expect(wrapper.get(send).classes()).toContain('size-9');
    expect(wrapper.get(send).classes()).toContain('bg-[var(--accent-primary)]');
    expect(toggle.classes()).toContain('text-[var(--accent-primary)]');
    expect(toggle.classes()).toContain('aria-expanded:bg-[var(--accent-primary-soft)]');
    await toggle.trigger('click');
    expect(wrapper.find('[data-testid="context-remaining-badge"]').exists()).toBe(false);
    expect(wrapper.get('[data-testid="composer-right-actions"]').text()).toBe('');
    expect(wrapper.get('textarea').element).toBe(input.element);
    await input.trigger('keydown', { key: 'Escape' });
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
      expect(wrapper.text()).toContain('想聊点什么？');
      expect(wrapper.get('[data-testid="source-quote-content"]').text()).toBe('递归');
      expect(wrapper.find('input[type="text"]').exists()).toBe(false);
      const input = wrapper.get('textarea');
      expect(input.element.value).toBe('');
      await input.trigger('keydown', { key: 'Escape' });
      await input.trigger('blur');
      expect(wrapper.get('[data-testid="composer-section"]').attributes('data-expanded')).toBe(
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

  it('MessageBubble shows 生成中 badge without waiting-first-chunk text while streaming empty response', async () => {
    const wrapper = mount(MessageBubble, {
      props: {
        branchId: 'b-stream',
        questionMessageId: 'q-1',
        questionText: '测试流式等待文案移除',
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
    expect(wrapper.text()).toContain('生成中…');
    expect(wrapper.text()).not.toContain('正在等待模型返回首个片段…');
    const run = wrapper.props('activeRun')!;
    await wrapper.setProps({ activeRun: { ...run, tool_activity: 'search' } });
    expect(wrapper.get('[role="status"]').text()).toBe('正在联网搜索…');
    await wrapper.setProps({ activeRun: { ...run, tool_activity: 'attachment' } });
    expect(wrapper.get('[role="status"]').text()).toBe('正在读取附件…');
    await wrapper.setProps({ activeRun: { ...run, tool_activity: null } });
    expect(wrapper.get('[role="status"]').text()).toBe('生成中…');
    wrapper.unmount();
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
      // 未展开时不显示文件及数量图标；展开后才展示可用资料按钮
      expect(composerWrapper.find('[data-testid="composer-materials-trigger-collapsed"]').exists()).toBe(false);
      await composerWrapper.get('[data-testid="composer-toggle"]').trigger('click');
      await flushPromises();
      expect(composerWrapper.get('[data-testid="composer-materials-trigger"]').isVisible()).toBe(true);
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

  it('keeps only settings in sidebar and persists model changes in the node composer', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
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
      const tree = useTreeStore();
      const branch = useBranchStore();
      const [root] = await tree.fetchTrees();
      await tree.loadTree(root.id);
      await branch.loadBranch(root.root_branch_id);
      usageStore.applyUsageSnapshot({
        branch_id: root.root_branch_id,
        generation: 1,
        context: { seq: 1, remaining_percent: 18 },
        quota: { pool_id: 'composer', seq: 1, five_hour_percent: 64, week_percent: 82 },
      });
      const before = settingsStore.defaultsFor('codex').model;
      const composer = mount(Composer, { props: { branchId: root.root_branch_id } });
      const capsule = composer.get('[data-testid="composer-box"]');
      const label = capsule.get('[data-testid="composer-harness"]');
      expect(label.text()).toBe('Codex');
      expect(label.classes()).toContain('text-[var(--text-muted)]');
      const actions = capsule.get('[data-testid="composer-right-actions"]');
      expect(actions.text()).toBe('Codex');
      expect(actions.find('[role="progressbar"]').exists()).toBe(false);
      await capsule.get('[data-testid="composer-toggle"]').trigger('click');
      const box = composer.get('[data-testid="composer-box"]');
      await flushPromises();
      expect(box.findAll('[data-testid="composer-harness"]')).toHaveLength(1);
      expect(box.get('[data-testid="composer-harness"]').text()).toBe('Codex');
      expect(box.find('[data-testid="harness-picker-trigger"]').exists()).toBe(false);
      expect(box.find('[data-testid="composer-quota"]').exists()).toBe(false);
      const context = box.get('[data-testid="context-remaining-badge"]');
      expect(context.text()).toContain('剩余容量');
      expect(context.text()).not.toContain('上下文剩余');
      expect(context.get('[role="progressbar"]').attributes('aria-label')).toBe('剩余容量');
      expect(actions.findAll('[role="progressbar"]')).toHaveLength(1);
      const toolbar = box.get('[data-testid="composer-harness"]').element.parentElement!;
      const controls = Array.from(toolbar.querySelectorAll('[data-testid$="-picker-trigger"]'));
      expect(controls.map((el) => el.getAttribute('data-testid'))).toEqual([
        'model-picker-trigger',
        'effort-picker-trigger',
        'verbosity-picker-trigger',
      ]);
      expect(toolbar.textContent?.replace(/\s/g, '').split('·')).toHaveLength(4);
      for (const control of ['model', 'effort', 'verbosity']) {
        expect(box.get(`[data-testid="${control}-picker-trigger"]`).classes()).toContain(
          'text-[var(--composer-picker-text)]',
        );
      }
      await box.get('[data-testid="model-picker-trigger"]').trigger('click');
      await box.get('[data-testid="model-option-gpt-5.4"]').trigger('click');
      await flushPromises();
      await box.get('[data-testid="effort-picker-trigger"]').trigger('click');
      await box.get('[data-testid="effort-option-medium"]').trigger('click');
      await flushPromises();
      expect(settingsStore.defaultsFor('codex').model).toBe(before);
      expect((await mock.api.getBranch(root.root_branch_id)).next_model).toBe('gpt-5.4');
      composer.unmount();
      const settingsSection = wrapper.get('[data-testid="sidebar-settings-section"]');
      expect(settingsSection.text()).toContain('设置');
      expect(settingsSection.get('button').classes()).toContain('text-sm');
      expect(wrapper.get('[aria-label="对话列表"]').classes()).toContain('text-sm');
      wrapper.unmount();
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('allows choosing response_verbosity in Composer, ChildPane, and MessageBubble regenerate menu', async () => {
    const mock = new MockCurioServer({ persist: false, chunkIntervalMs: 5, prepareDelayMs: 10 });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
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

      // 1. 输入框展开时上下文剩余标识紧邻发送按钮左侧，并可选择回答详略度「简洁」并发送
      const composer = mount(Composer, {
        props: { branchId: rootId },
      });
      await composer.get('[data-testid="composer-toggle"]').trigger('click');
      await composer.get('textarea').setValue('在输入框中选择简洁模式');
      await flushPromises();
      const rightActions = composer.get('[data-testid="composer-right-actions"]');
      const rightActionTestIds = Array.from(rightActions.element.children).map((el) =>
        el.getAttribute('data-testid'),
      );
      expect(rightActionTestIds).toEqual([
        'context-remaining-badge',
        'composer-send-button',
      ]);
      await composer.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
      await composer.get('[data-testid="verbosity-option-concise"]').trigger('click');
      expect(branchStore.getQuestionVerbosity(rootId)).toBe('concise');
      await composer.get('[data-testid="composer-send-button"]').trigger('click');
      await flushPromises();
      const latestRunId = Object.keys(mock.state.runs).pop()!;
      expect(mock.runVerbosityById[latestRunId]).toBe('concise');
      expect(settingsStore.globalSettings.response_verbosity).toBe('balanced');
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
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await childPaneWrapper.get('[data-testid="composer-toggle"]').trigger('click');
      const childOptionsRow = childPaneWrapper.get('[data-testid="composer-box"]');
      const childOptionTriggers = childOptionsRow
        .findAll('[data-testid$="-picker-trigger"]')
        .map((el) => el.attributes('data-testid'));
      expect(childOptionTriggers).toEqual([
        'harness-picker-trigger',
        'model-picker-trigger',
        'effort-picker-trigger',
        'verbosity-picker-trigger',
      ]);
      await childOptionsRow.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(childOptionsRow.find('[data-testid="model-option-gpt-5.4"]').exists()).toBe(false);
      await childOptionsRow.get('[data-testid="model-picker-trigger"]').trigger('click');
      const harness = childOptionsRow.get('[data-testid="harness-picker-trigger"]');
      expect(harness.text()).toBe('Codex');
      const key = branchStore.childSession!.idempotencyKey;
      await harness.trigger('click');
      const options = childOptionsRow.findAll('[role="menuitemradio"]');
      expect(options.map((opt) => opt.text())).toEqual(['Codex']);
      expect(options[0].attributes('aria-checked')).toBe('true');
      await options[0].trigger('click');
      expect(harness.attributes('aria-expanded')).toBe('false');
      expect(branchStore.childSession!.idempotencyKey).toBe(key);
      expect(branchStore.childSession!.model).toBe('gpt-6-luna');
      expect(branchStore.childSession!.effort).toBe('low');
      const createChild = vi.spyOn(mock.api, 'createChildBranch');
      await childPaneWrapper.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
      await childPaneWrapper.get('[data-testid="verbosity-option-detailed"]').trigger('click');
      expect(branchStore.childSession!.responseVerbosity).toBe('detailed');
      branchStore.updateChild({ question: '新建分支详尽追问' });
      const created = await branchStore.submitChild();
      expect(created?.runId).toBeTruthy();
      expect(createChild.mock.calls[0][1].harness_id).toBe('codex');
      expect(mock.runVerbosityById[created!.runId!]).toBe('detailed');
      childPaneWrapper.unmount();

      // 3. 重新回答配置菜单中选择回答详略度「简洁」并触发 regenerate 事件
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
      await bubble.get('button[aria-label="换个模型重新回答"]').trigger('click');
      // 配置浮层挂在 body 下，避免被消息滚动容器裁切。
      const panel = await vi.waitFor(() => {
        const el = document.querySelector<HTMLElement>('[role="dialog"][aria-label="换个模型重新回答"]');
        expect(el?.querySelector('[data-testid="confirm-custom-regenerate"]')).toBeTruthy();
        return new DOMWrapper(el!);
      });
      const regenHarness = settingsStore.harness('codex')!;
      expect(regenHarness.harness_id).toBe('codex');
      const searchHint = '当前模型暂不支持联网搜索。可以去 Codex 设置里点「检查连接」刷新，或换个模型。';
      regenHarness.search_available = false;
      await flushPromises();
      expect(panel.text()).toContain(searchHint);
      expect(
        panel.get('[data-testid="confirm-custom-regenerate"]').attributes('disabled'),
      ).toBeUndefined();
      regenHarness.search_available = true;
      await flushPromises();
      expect(panel.text()).not.toContain(searchHint);
      const regenModel = regenHarness.models.find((m) => m.id === branchStore.combo(rootId).model)!;
      regenModel.search_available = false;
      await flushPromises();
      expect(panel.text()).toContain(searchHint);
      regenModel.search_available = true;
      await flushPromises();
      expect(panel.text()).not.toContain(searchHint);
      await panel.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(panel.find('[data-testid="model-option-gpt-5.4"]').exists()).toBe(false);
      await panel.get('[data-testid="model-picker-trigger"]').trigger('click');
      await panel.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
      await panel.get('[data-testid="verbosity-option-concise"]').trigger('click');
      await panel.get('[data-testid="confirm-custom-regenerate"]').trigger('click');
      expect(bubble.emitted('regenerate')?.[0]?.[0]).toMatchObject({
        responseVerbosity: 'concise',
      });
      expect(settingsStore.globalSettings.response_verbosity).toBe('balanced');
      bubble.unmount();
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });
});
