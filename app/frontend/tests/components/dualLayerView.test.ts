import { workspacePinia } from '../workspaceAccount';
import App from '@/Workspace.vue';
import * as transitions from '@/lib/layerTransition';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { createMemoryHistory, createRouter } from 'vue-router';
import { ref } from 'vue';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import BranchWorkspaceView from '@/components/views/BranchWorkspaceView.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { useBranchStore, useRunStore, useSettingsStore, useTreeStore, useUsageStore } from '@/stores';

async function waitFor(predicate: () => boolean, timeoutMs = 5000): Promise<void> {
  const start = performance.now();
  while (performance.now() - start < timeoutMs) {
    await flushPromises();
    if (predicate()) return;
    await new Promise((r) => setTimeout(r, 25));
  }
  throw new Error('Timed out waiting for condition');
}

describe('single and dual-layer workspace view', () => {
  let mock: MockCurioServer;
  let pinia: ReturnType<typeof workspacePinia>;

  beforeEach(() => {
    localStorage.clear();
    Element.prototype.scrollIntoView = () => undefined;
    Element.prototype.scrollTo = () => undefined;
    pinia = workspacePinia();
    setActivePinia(pinia);
    // 双栏交互只依赖生成事件的顺序，跳过模拟服务的准备延迟。
    mock = new MockCurioServer({ persist: false, prepareDelayMs: 0, chunkIntervalMs: 1 });
    setTransportForTest({ api: mock.api, ws: mock.ws });
  });

  afterEach(() => {
    useRunStore().disposeWs();
    mock.clearAllTimers();
    setTransportForTest(null);
  });

  it('WorkspaceHeader renders icon-only single/dual toggle that toggles from any click position and hides on mobile', async () => {
    const tree = await mock.api.getTree('tree-recursion');
    const root = tree.branches.find((node) => node.id === tree.root_branch_id)!;
    const child = tree.branches.find((node) => node.parent_branch_id === root.id)!;
    const wrapper = mount(WorkspaceHeader, {
      global: { plugins: [pinia] },
      props: {
        ancestorPath: [root, child],
        isMobile: false,
        isSidebarCollapsed: false,
        viewMode: 'single',
        childrenMap: {},
        hasParent: true,
        parentAnchor: { kind: 'answer', message_version_id: 'v' },
        canOpenPanorama: true,
      },
    });

    const toggleBtn = wrapper.get('[data-testid="view-mode-toggle"]');
    const back = wrapper.get('[data-testid="jump-parent-button"]');
    expect(back.element.nextElementSibling).toBe(toggleBtn.element);
    expect(back.text().trim()).toBe('');
    expect(back.attributes('aria-label')).toBe('返回上级对话');
    expect(back.get('svg').attributes('width')).toBe('24');
    expect(back.get('svg').attributes('height')).toBe('16');
    expect(toggleBtn.element.tagName).toBe('BUTTON');
    expect(toggleBtn.text().trim()).toBe('');
    expect(toggleBtn.attributes('data-view-mode')).toBe('single');
    expect(toggleBtn.attributes('aria-pressed')).toBe('false');
    const singleLabel = toggleBtn.attributes('aria-label');
    expect(toggleBtn.attributes('disabled')).toBeUndefined();
    const panorama = '[data-testid="open-panorama-button"]';
    const panoramaBtn = wrapper.get(panorama);
    expect(toggleBtn.element.nextElementSibling).toBe(panoramaBtn.element);
    expect(panoramaBtn.classes()).toContain('size-9');

    expect(toggleBtn.findAll('svg')).toHaveLength(1);
    const singleIcon = toggleBtn.get('svg').html();
    await toggleBtn.get('svg').trigger('click');
    expect(wrapper.emitted('update:viewMode')).toEqual([['dual']]);

    await wrapper.setProps({ viewMode: 'dual' });
    expect(toggleBtn.findAll('svg')).toHaveLength(1);
    expect(toggleBtn.get('svg').html()).not.toBe(singleIcon);
    expect(toggleBtn.attributes('data-view-mode')).toBe('dual');
    expect(toggleBtn.attributes('aria-pressed')).toBe('true');
    expect(toggleBtn.attributes('aria-label')).not.toBe(singleLabel);
    expect(wrapper.find('[data-testid="locate-source-in-parent"]').exists()).toBe(false);
    for (const action of [back, toggleBtn, panoramaBtn]) {
      expect(action.classes()).toEqual(
        expect.arrayContaining([
          'bg-transparent',
          'hover:bg-[var(--bg-subtle)]',
          'rounded-[var(--workspace-control-radius)]',
          'text-[var(--text-secondary)]',
          'hover:text-[var(--text-primary)]',
        ]),
      );
      expect(action.classes()).not.toContain('border');
    }
    await toggleBtn.trigger('click');
    expect(wrapper.emitted('update:viewMode')).toEqual([['dual'], ['single']]);

    // 窄屏不保留切换按钮的位置，返回和全景图仍可用。
    await wrapper.setProps({ isMobile: true });
    expect(wrapper.find('[data-testid="view-mode-toggle"]').exists()).toBe(false);
    expect(back.element.nextElementSibling).toBe(panoramaBtn.element);
    await back.trigger('click');
    expect(wrapper.emitted('jump-parent')).toHaveLength(1);
    expect(panoramaBtn.attributes('disabled')).toBeUndefined();
    await panoramaBtn.trigger('click');
    expect(wrapper.emitted('open-panorama')).toHaveLength(1);
    await wrapper.setProps({ composingChild: true });
    expect(wrapper.find(panorama).exists()).toBe(false);
    await wrapper.setProps({ hasParent: false });
    await wrapper.setProps({ ancestorPath: [root], composingChild: false, parentAnchor: undefined });
    expect(wrapper.find('[data-testid="jump-parent-button"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="view-mode-toggle"]').exists()).toBe(false);
    expect(wrapper.find(panorama).exists()).toBe(false);
    await wrapper.setProps({ childrenMap: { [root.id]: [child] } });
    expect(wrapper.find(panorama).exists()).toBe(true);
    await wrapper.setProps({ isMobile: false });
    expect(wrapper.find('[data-testid="view-mode-toggle"]').exists()).toBe(false);
    expect(wrapper.find(panorama).exists()).toBe(true);
    await wrapper.setProps({ childrenMap: { [root.id]: [] } });
    expect(wrapper.find(panorama).exists()).toBe(false);
    await wrapper.setProps({ hasParent: true, ancestorPath: [root, child] });
    expect(wrapper.get('[data-testid="view-mode-toggle"]').attributes('aria-pressed')).toBe('true');
    expect(wrapper.emitted('update:viewMode')).toEqual([['dual'], ['single']]);
    wrapper.unmount();
  });

  it('persists workspaceViewMode preference and resets to single', () => {
    const store1 = useSettingsStore();
    expect(store1.localPrefs.workspaceViewMode).toBe('single');
    store1.setWorkspaceViewMode('dual');
    expect(store1.localPrefs.workspaceViewMode).toBe('dual');

    pinia = workspacePinia();
    setActivePinia(pinia);
    const store2 = useSettingsStore();
    expect(store2.localPrefs.workspaceViewMode).toBe('dual');

    store2.resetLocalPreferences();
    expect(store2.localPrefs.workspaceViewMode).toBe('single');
  });

  it('supports switching to dual view, continuing questions in left parent pane without changing right pane, and branching from left pane onto right pane', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();
    runStore.setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));
    runStore.initWs();

    await settingsStore.init();
    await settingsStore.confirmChoice('codex','gpt-6-luna','low');
    const trees = await treeStore.fetchTrees();
    const treeDetail = await treeStore.loadTree(trees[0].id);
    const rootBranch = treeDetail.branches.find((b) => b.parent_branch_id === null)!;
    const childBranch = treeDetail.branches.find((b) => b.parent_branch_id === rootBranch.id)!;

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { template: '<div />' } },
        {
          path: '/trees/:treeId/branches/:branchId',
          name: 'branch',
          component: BranchWorkspaceView,
          props: true,
        },
      ],
    });
    await router.push({
      name: 'branch',
      params: { treeId: treeDetail.id, branchId: childBranch.id },
    });
    await router.isReady();

    const wrapper = mount(App, {
      global: {
        plugins: [pinia, router],
        stubs: { Teleport: true, PopoverPortal: { props: ['to'], template: '<slot />' } },
      },
    });

    await waitFor(() => Boolean(branchStore.branchesById[childBranch.id]));
    expect(wrapper.find('[data-testid="branch-pane-single"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="branch-pane-parent"]').exists()).toBe(false);

    // 1. 点击右上角「双层」切换按钮，左侧展示上一层父分支，右侧展示当前子分支
    await wrapper.get('[data-testid="view-mode-toggle"]').trigger('click');
    await waitFor(
      () =>
        wrapper.find('[data-testid="branch-pane-parent"]').exists() &&
        Boolean(branchStore.branchesById[rootBranch.id]),
    );

    const parentPane = wrapper.get('[data-testid="branch-pane-parent"]');
    const currentPane = wrapper.get('[data-testid="branch-pane-current"]');
    expect(parentPane.attributes('data-branch-id')).toBe(rootBranch.id);
    expect(currentPane.attributes('data-branch-id')).toBe(childBranch.id);
    expect(parentPane.find('[data-testid="parent-pane-header"]').exists()).toBe(false);
    expect(currentPane.find('[data-testid="current-pane-header"]').exists()).toBe(false);
    expect(wrapper.find('[aria-label="来源锚点"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="pane-title-badge"]').exists()).toBe(false);
    expect(wrapper.get('header nav').text()).toContain(rootBranch.title);
    expect(wrapper.get('header nav [aria-current="page"]').text()).toBe(childBranch.title);
    expect(parentPane.find('[data-testid="source-quote-content"]').exists()).toBe(false);
    expect(currentPane.findAll('[data-testid="source-quote-content"]')).toHaveLength(1);

    // 逐个打开加号浮层，只能看到当前面板的上下文，原有提问选项不变。
    expect(wrapper.find('[data-testid="workspace-status-bar"]').exists()).toBe(false);
    for (const [pane, branch] of [[parentPane, rootBranch], [currentPane, childBranch]] as const) {
      useUsageStore().contextByBranch[branch.id] = {
        generation: branchStore.branchesById[branch.id].session_generation,
        seq: 1,
        remaining_percent: 60,
      };
      const toggle = pane.get('[data-testid="composer-toggle"]');
      const harness = pane.get('[data-testid="composer-harness"]').element;
      await toggle.trigger('click');
      await flushPromises();
      expect(pane.get('[data-testid="composer-harness"]').element).toBe(harness);
      expect(pane.get('[data-testid="context-remaining-badge"]').attributes('data-branch-id'))
        .toBe(pane.attributes('data-branch-id'));
      await toggle.trigger('click');
    }

    // 2. 双层自动定位来源，顶栏不再提供手动定位按钮。
    expect(wrapper.find('header [aria-label="定位原文"]').exists()).toBe(false);
    expect(wrapper.find('header [data-testid="locate-source-in-parent"]').exists()).toBe(false);
    expect(router.currentRoute.value.params.branchId).toBe(childBranch.id);

    // 3. 在左侧上一层继续提问，右侧当前会话内容和路由保持不变
    const parentTurnsBefore = branchStore.branchesById[rootBranch.id].turns.length;
    const childTurnsBefore = branchStore.branchesById[childBranch.id].turns.length;

    const parentTextarea = parentPane.get('textarea');
    await parentTextarea.setValue('在上一层继续追问一个新问题');
    await parentPane.get('[data-testid="composer-send-button"]').trigger('click');

    await waitFor(
      () => branchStore.branchesById[rootBranch.id].turns.length === parentTurnsBefore + 1,
    );
    expect(branchStore.currentBranchId).toBe(childBranch.id);
    expect(wrapper.get('[data-testid="branch-pane-current"]').attributes('data-branch-id')).toBe(
      childBranch.id,
    );
    expect(branchStore.branchesById[childBranch.id].turns.length).toBe(childTurnsBefore);

    // 等待左侧生成任务结束，确保不会产生残留计时器
    await waitFor(() => runStore.getActiveRunForBranch(rootBranch.id) === null);

    // 4. 在左侧上一层划词开新分支：创建完成后路由切到新分支，右侧展示新对话，左侧保持原父分支
    const snapshot = vi.spyOn(transitions, 'captureTransitionGhost');
    const rootFirstAnswer = branchStore.branchesById[rootBranch.id].turns[0].answer_versions[0];
    const sampleText = rootFirstAnswer.normalized_text.slice(0, 8);
    branchStore.setActiveSelection({
      branchId: rootBranch.id,
      anchor: {
        message_version_id: rootFirstAnswer.id,
        start_offset: 0,
        end_offset: sampleText.length,
        exact_text: sampleText,
        prefix: '',
        suffix: rootFirstAnswer.normalized_text.slice(sampleText.length, sampleText.length + 12),
        normalization_version: 1,
      },
      rect: { top: 200, left: 200, width: 80, height: 20 },
    });
    await flushPromises();

    // 点击划词浮条「新建分支」
    const createTrigger = wrapper
      .findAll('button')
      .find((btn) => btn.text().includes('新建分支'));
    expect(createTrigger).toBeDefined();
    await createTrigger!.trigger('click');
    await flushPromises();

    expect(branchStore.childSession?.parentBranchId).toBe(rootBranch.id);
    const pane = wrapper.get('[data-testid="child-pane"]');
    const centered = pane.get('[data-testid="first-question-layout"]');
    expect(centered.get('h1').text()).toBe('我们从哪里开始？');
    expect(centered.get('[data-testid="source-quote-content"]').text()).toBe(sampleText.trim());
    expect(centered.get('textarea').element.value).toBe('');
    expect(wrapper.findAll('[data-testid="first-question-layout"]')).toHaveLength(1);
    await pane.get('textarea').setValue('请详细解释这个概念');
    await pane.get('[data-testid="composer-send-button"]').trigger('click');
    await waitFor(
      () =>
        !!router.currentRoute.value.params.branchId &&
        !router.currentRoute.value.query.draft &&
        ![rootBranch.id, childBranch.id].includes(
          String(router.currentRoute.value.params.branchId),
        ),
    );
    const createdBranchId = String(router.currentRoute.value.params.branchId);
    await waitFor(() => Boolean(branchStore.branchesById[createdBranchId]));

    expect(wrapper.find('[data-testid="first-question-layout"]').exists()).toBe(false);
    expect(wrapper.get('[data-testid="branch-pane-current"] blockquote').text()).toBe(
      sampleText.trim(),
    );

    // 从左侧开同层分支再发送，整个过程不推挤，也不卸载左侧阅读面板。
    expect(snapshot).not.toHaveBeenCalled();
    expect(wrapper.get('[data-testid="branch-pane-parent"]').element).toBe(parentPane.element);
    snapshot.mockRestore();

    expect(wrapper.get('[data-testid="branch-pane-current"]').attributes('data-branch-id')).toBe(
      createdBranchId,
    );
    expect(wrapper.get('[data-testid="branch-pane-parent"]').attributes('data-branch-id')).toBe(
      rootBranch.id,
    );

    await waitFor(() => runStore.getActiveRunForBranch(createdBranchId) === null);
    wrapper.unmount();
  });

  it('in dual-layer view, clicking 返回上一层 moves parent to right without jumping it and auto-locates grandparent source once on left', async () => {
    const scrollTo = vi.spyOn(Element.prototype, 'scrollTo');

    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();
    runStore.setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));
    runStore.initWs();

    await settingsStore.init();
    const trees = await treeStore.fetchTrees();
    const treeDetail = await treeStore.loadTree(trees[0].id);
    const grandParent = treeDetail.branches.find((b) => b.parent_branch_id === null)!;
    const parentBranch = treeDetail.branches.find((b) => b.parent_branch_id === grandParent.id)!;
    const childBranch = treeDetail.branches.find((b) => b.parent_branch_id === parentBranch.id)!;

    // 开启双层视图，当前处于第 3 层（左：第 2 层 parentBranch，右：第 3 层 childBranch）
    settingsStore.setWorkspaceViewMode('dual');

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { template: '<div />' } },
        {
          path: '/trees/:treeId/branches/:branchId',
          name: 'branch',
          component: BranchWorkspaceView,
          props: true,
        },
      ],
    });
    await router.push({
      name: 'branch',
      params: { treeId: treeDetail.id, branchId: childBranch.id },
    });
    await router.isReady();

    const wrapper = mount(BranchWorkspaceView, {
      props: {
        treeId: treeDetail.id,
        branchId: childBranch.id,
      },
      global: {
        plugins: [pinia, router],
        stubs: {
          Teleport: { template: '<div><slot /></div>' },
        },
        provide: {
          workspaceActions: {
            isMobile: ref(false),
            isSidebarCollapsed: ref(false),
            openSidebar: () => undefined,
          },
        },
      },
    });

    await waitFor(
      () =>
        wrapper.find('[data-testid="branch-pane-parent"]').exists() &&
        Boolean(branchStore.branchesById[parentBranch.id]) &&
        Boolean(branchStore.branchesById[childBranch.id]),
    );
    // 单层与双层共用顶栏的返回按钮，两个面板中都不再重复显示。
    const backButton = () =>
      wrapper.getComponent(WorkspaceHeader).get('[data-testid="jump-parent-button"]');
    expect(wrapper.findAll('[data-testid="jump-parent-button"]')).toHaveLength(1);
    scrollTo.mockClear();

    // 第一次点击「返回上一层」：parentBranch 移到右侧不动，左侧切到 grandParent 并自动定位 parentBranch 的来源原文一次
    await backButton().trigger('click');

    await waitFor(() => router.currentRoute.value.params.branchId === parentBranch.id);
    await wrapper.setProps({ branchId: parentBranch.id });
    await waitFor(
      () =>
        wrapper.get('[data-testid="branch-pane-parent"]').attributes('data-branch-id') ===
          grandParent.id && scrollTo.mock.calls.length === 1,
    );

    expect(wrapper.get('[data-testid="branch-pane-current"]').attributes('data-branch-id')).toBe(
      parentBranch.id,
    );
    // 左侧再上一层（grandParent）自动定位并闪烁来源原文；右侧（parentBranch）不发生回跳闪烁
    expect(scrollTo.mock.contexts).toEqual([
      wrapper.get('[data-testid="branch-pane-parent"] [data-message-scroll]').element,
    ]);
    expect(wrapper.find('[data-testid="branch-pane-parent"] .curio-anchor-flash').exists()).toBe(
      true,
    );
    expect(wrapper.find('[data-testid="branch-pane-current"] .curio-anchor-flash').exists()).toBe(
      false,
    );
    expect(branchStore.jumpHighlightTarget).toBeNull();

    // 再次进入第 3 层并第二次点击「返回上一层」，左侧应再次定位一次、右侧仍保持不动
    await router.push({
      name: 'branch',
      params: { treeId: treeDetail.id, branchId: childBranch.id },
    });
    await wrapper.setProps({ branchId: childBranch.id });
    await waitFor(
      () =>
        wrapper.get('[data-testid="branch-pane-current"]').attributes('data-branch-id') ===
        childBranch.id,
    );
    scrollTo.mockClear();

    await backButton().trigger('click');

    await waitFor(() => router.currentRoute.value.params.branchId === parentBranch.id);
    await wrapper.setProps({ branchId: parentBranch.id });
    await waitFor(() => scrollTo.mock.calls.length === 1);
    expect(scrollTo.mock.contexts).toEqual([
      wrapper.get('[data-testid="branch-pane-parent"] [data-message-scroll]').element,
    ]);
    expect(wrapper.find('[data-testid="branch-pane-parent"] .curio-anchor-flash').exists()).toBe(
      true,
    );
    expect(wrapper.find('[data-testid="branch-pane-current"] .curio-anchor-flash').exists()).toBe(
      false,
    );

    // 切回单层视图后点击「返回上一层」：仍按单层子跳父行为在主面板定位来源原文一次
    settingsStore.setWorkspaceViewMode('single');
    await flushPromises();
    scrollTo.mockClear();

    await backButton().trigger('click');

    await waitFor(() => router.currentRoute.value.params.branchId === grandParent.id);
    await wrapper.setProps({ branchId: grandParent.id });
    await waitFor(() => scrollTo.mock.calls.length === 1);
    expect(wrapper.find('[data-testid="branch-pane-single"] .curio-anchor-flash').exists()).toBe(
      true,
    );

    wrapper.unmount();
  });

  it('auto-locates left parent source once when opening a node in dual view, or on first switch from single to dual without repeating on subsequent toggles', async () => {
    const scrollTo = vi.spyOn(Element.prototype, 'scrollTo');

    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();
    runStore.setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));
    runStore.initWs();

    await settingsStore.init();
    const trees = await treeStore.fetchTrees();
    const treeDetail = await treeStore.loadTree(trees[0].id);
    const rootBranch = treeDetail.branches.find((b) => b.parent_branch_id === null)!;
    const childBranch = treeDetail.branches.find((b) => b.parent_branch_id === rootBranch.id)!;
    const grandChildBranch = treeDetail.branches.find(
      (b) => b.parent_branch_id === childBranch.id,
    )!;

    // 1. 以单层视图打开 childBranch：此时不触发左侧定位
    settingsStore.setWorkspaceViewMode('single');

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { template: '<div />' } },
        {
          path: '/trees/:treeId/branches/:branchId',
          name: 'branch',
          component: BranchWorkspaceView,
          props: true,
        },
      ],
    });
    await router.push({
      name: 'branch',
      params: { treeId: treeDetail.id, branchId: childBranch.id },
    });
    await router.isReady();

    const wrapper = mount(BranchWorkspaceView, {
      props: {
        treeId: treeDetail.id,
        branchId: childBranch.id,
      },
      global: {
        plugins: [pinia, router],
        stubs: {
          Teleport: { template: '<div><slot /></div>' },
        },
        provide: {
          workspaceActions: {
            isMobile: ref(false),
            isSidebarCollapsed: ref(false),
            openSidebar: () => undefined,
          },
        },
      },
    });

    await waitFor(() => Boolean(branchStore.branchesById[childBranch.id]));
    expect(scrollTo).not.toHaveBeenCalled();

    // 2. 打开该节点后第一次切换为双层视图：左侧自动定位来源原文一次
    await wrapper.get('[data-testid="view-mode-toggle"]').trigger('click');
    await waitFor(
      () =>
        wrapper.find('[data-testid="branch-pane-parent"]').exists() &&
        scrollTo.mock.calls.length === 1,
    );
    expect(scrollTo.mock.contexts).toEqual([
      wrapper.get('[data-testid="branch-pane-parent"] [data-message-scroll]').element,
    ]);
    expect(wrapper.find('[data-testid="branch-pane-parent"] .curio-anchor-flash').exists()).toBe(
      true,
    );
    expect(wrapper.find('[data-testid="branch-pane-current"] .curio-anchor-flash').exists()).toBe(
      false,
    );

    // 3. 停留在同一节点切回单层再切回双层：不再重复触发左侧自动定位
    scrollTo.mockClear();
    await wrapper.get('[data-testid="view-mode-toggle"]').trigger('click');
    await flushPromises();
    expect(wrapper.find('[data-testid="branch-pane-parent"]').exists()).toBe(false);

    await wrapper.get('[data-testid="view-mode-toggle"]').trigger('click');
    await waitFor(() => wrapper.find('[data-testid="branch-pane-parent"]').exists());
    await new Promise((r) => setTimeout(r, 80));
    expect(scrollTo).not.toHaveBeenCalled();

    // 4. 在双层视图下打开另一个节点 grandChildBranch：左侧自动定位该新节点在父分支中的来源原文一次
    scrollTo.mockClear();
    await router.push({
      name: 'branch',
      params: { treeId: treeDetail.id, branchId: grandChildBranch.id },
    });
    await wrapper.setProps({ branchId: grandChildBranch.id });
    await waitFor(
      () =>
        wrapper.get('[data-testid="branch-pane-parent"]').attributes('data-branch-id') ===
          childBranch.id && scrollTo.mock.calls.length === 1,
    );
    expect(scrollTo.mock.contexts).toEqual([
      wrapper.get('[data-testid="branch-pane-parent"] [data-message-scroll]').element,
    ]);
    expect(wrapper.find('[data-testid="branch-pane-parent"] .curio-anchor-flash').exists()).toBe(
      true,
    );
    expect(wrapper.find('[data-testid="branch-pane-current"] .curio-anchor-flash').exists()).toBe(
      false,
    );

    wrapper.unmount();
  });
});
