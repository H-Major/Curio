import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { nextTick } from 'vue';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { createMemoryHistory, createRouter } from 'vue-router';
import App from '@/App.vue';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import AppShell from '@/components/layout/AppShell.vue';
import Sidebar from '@/components/layout/Sidebar.vue';
import TreeSelector from '@/components/layout/TreeSelector.vue';
import CodexLogin from '@/components/CodexLogin.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import Tooltip from '@/components/ui/Tooltip.vue';
import SourceAnchorBar from '@/components/workspace/SourceAnchorBar.vue';
import ApprovalCard from '@/components/workspace/ApprovalCard.vue';
import ChildBranchDrawer from '@/components/workspace/ChildBranchDrawer.vue';
import Composer from '@/components/workspace/Composer.vue';
import ContextRemainingBadge from '@/components/workspace/ContextRemainingBadge.vue';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import SelectionPopover from '@/components/workspace/SelectionPopover.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { contrastRatio, deriveCustomAccentTokens, normalizeHexColor } from '@/lib/accentTheme';
import { formatAppVersion } from '@/lib/appVersion';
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

describe('UI design spec self-check compliance', () => {
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it('UsageBar follows window support across quota updates and preserves real zero', async () => {
    const store = useUsageStore();
    const wrapper = mount(UsageBar, { props: { showContext: false, stacked: true } });
    async function update(seq: number, five_hour: boolean, percent: number | null) {
      store.applyUsageSnapshot({
        branch_id: 'b',
        generation: 1,
        context: { seq, remaining_percent: null },
        quota: {
          pool_id: 'another-harness',
          seq,
          supported_usage_fields: { context: true, five_hour, week: true },
          five_hour_percent: percent,
          week_percent: 75,
        },
      });
      await nextTick();
    }
    await update(2, false, null);
    await update(1, true, 87);
    expect(wrapper.find('[data-testid="usage-item-five_hour"]').exists()).toBe(false);
    expect(wrapper.get('[data-testid="usage-item-week"]').text()).toContain('75%');
    await update(3, true, null);
    expect(wrapper.get('[data-testid="usage-item-five_hour"]').text()).toContain('暂不可用');
    await update(4, true, 0);
    expect(wrapper.get('[data-testid="usage-item-five_hour"]').text()).toContain('0%');
    await update(5, false, 10);
    expect(wrapper.find('[data-testid="usage-item-five_hour"]').exists()).toBe(false);
  });

  it.each(['expanded', 'collapsed'] as const)('shows only the lowest supported quota when %s', async (mode) => {
    const store = useUsageStore();
    const wrapper = mount(UsageBar, { props: { mode, branchId: 'b' } });
    let seq = 0;
    async function update(
      five: number | null,
      week: number | null,
      fiveSupported = true,
      weekSupported = true,
    ) {
      store.applyUsageSnapshot({
        branch_id: 'b',
        generation: 1,
        context: { seq: ++seq, remaining_percent: 1 },
        quota: {
          pool_id: 'b-pool',
          seq,
          supported_usage_fields: { context: true, five_hour: fiveSupported, week: weekSupported },
          five_hour_percent: five,
          week_percent: week,
        },
      });
      await nextTick();
      const bars = wrapper.findAll('[role="progressbar"]');
      expect(bars.length).toBeLessThanOrEqual(1);
      const text = wrapper.text().replace(/\s/g, '');
      if (!bars.length) return text;
      const label = (bars[0].attributes('aria-label') ?? '').replace(/\s/g, '');
      const value = bars[0].attributes('aria-valuenow');
      expect(text).toBe(mode === 'collapsed' ? '' : `${label}${value}%`);
      return [label, value];
    }
    expect(await update(57.4, 57.1)).toEqual(['Week剩余', '57']);
    expect(await update(15, 15)).toEqual(['5h剩余', '15']);
    expect(wrapper.get('[role="progressbar"] span').classes()).toContain('bg-[var(--status-orange)]');
    expect(await update(22, 8)).toEqual(['Week剩余', '8']);
    expect(wrapper.get('[role="progressbar"] span').classes()).toContain('bg-[var(--status-danger)]');
    expect(await update(null, 0)).toEqual(['Week剩余', '0']);
    expect(wrapper.get('[role="progressbar"]').find('span').exists()).toBe(false);
    expect(await update(23, null)).toEqual(['5h剩余', '23']);
    expect(await update(1, 45, false)).toEqual(['Week剩余', '45']);
    expect(wrapper.get('[role="progressbar"] span').classes()).toContain('bg-[var(--status-caution)]');
    expect(await update(null, null)).toBe(mode === 'collapsed' ? '' : '额度暂不可用');
    if (mode === 'collapsed') {
      expect(wrapper.get('[role="img"]').attributes('aria-label')).toBe('额度暂不可用');
    }
    expect(await update(0, 0, false, false)).toBe('');
    wrapper.unmount();
  });

  it('UsageBar renders normal, <20% warning, <10% danger, 0%, and null 暂不可用 states accurately', async () => {
    const usageStore = useUsageStore();
    usageStore.applyUsageSnapshot({
      branch_id: 'b-warn',
      generation: 1,
      context: { seq: 1, remaining_percent: 16 },
      quota: { pool_id: 'p1', seq: 1, five_hour_percent: 8, week_percent: null },
    });

    const wrapper = mount(UsageBar, {
      props: { branchId: 'b-warn' },
    });

    const ctx = wrapper.get('[data-testid="usage-item-context"]');
    expect(ctx.attributes('data-level')).toBe('warning');
    expect(ctx.get('[data-testid="usage-value"]').text()).toBe('16%');
    expect(ctx.find('[role="progressbar"]').exists()).toBe(true);

    const fiveHour = wrapper.get('[data-testid="usage-item-five_hour"]');
    expect(fiveHour.attributes('data-level')).toBe('danger');
    expect(fiveHour.get('[data-testid="usage-value"]').text()).toBe('8%');

    const week = wrapper.get('[data-testid="usage-item-week"]');
    expect(week.attributes('data-level')).toBe('unavailable');
    expect(week.get('[data-testid="usage-value"]').text()).toBe('暂不可用');
    expect(week.find('[role="progressbar"]').exists()).toBe(false);

    // 真实零值显示 0% 且保留危险空条，而非暂不可用
    usageStore.applyUsageSnapshot({
      branch_id: 'b-zero',
      generation: 1,
      context: { seq: 1, remaining_percent: 0 },
      quota: { pool_id: 'p1', seq: 2, five_hour_percent: 55, week_percent: 82 },
    });
    await wrapper.setProps({ branchId: 'b-zero' });
    const zeroCtx = wrapper.get('[data-testid="usage-item-context"]');
    expect(zeroCtx.attributes('data-level')).toBe('danger');
    expect(zeroCtx.get('[data-testid="usage-value"]').text()).toBe('0%');
    expect(zeroCtx.find('[role="progressbar"]').exists()).toBe(true);

    // 5h / Week 四档颜色边界：<10% 红，10%~24% 橙，25%~49% 黄，>=50% 绿
    usageStore.applyUsageSnapshot({
      branch_id: 'b-zero',
      generation: 1,
      context: { seq: 2, remaining_percent: 60 },
      quota: { pool_id: 'p1', seq: 3, five_hour_percent: 24, week_percent: 49 },
    });
    await flushPromises();
    const fhOrange = wrapper.get('[data-testid="usage-item-five_hour"]');
    expect(fhOrange.attributes('data-level')).toBe('warning');
    expect(fhOrange.get('[data-testid="usage-value"]').classes()).toContain(
      'text-[var(--status-orange)]',
    );
    const wkYellow = wrapper.get('[data-testid="usage-item-week"]');
    expect(wkYellow.attributes('data-level')).toBe('caution');
    expect(wkYellow.get('[data-testid="usage-value"]').classes()).toContain(
      'text-[var(--status-caution)]',
    );

    usageStore.applyUsageSnapshot({
      branch_id: 'b-zero',
      generation: 1,
      context: { seq: 3, remaining_percent: 60 },
      quota: { pool_id: 'p1', seq: 4, five_hour_percent: 50, week_percent: 9 },
    });
    await flushPromises();
    const fhGreen = wrapper.get('[data-testid="usage-item-five_hour"]');
    expect(fhGreen.attributes('data-level')).toBe('normal');
    expect(fhGreen.get('[data-testid="usage-value"]').classes()).toContain(
      'text-[var(--status-success)]',
    );
    const wkRed = wrapper.get('[data-testid="usage-item-week"]');
    expect(wkRed.attributes('data-level')).toBe('danger');
    expect(wkRed.get('[data-testid="usage-value"]').classes()).toContain(
      'text-[var(--status-danger)]',
    );
  });

  it('ContextRemainingBadge renders 4-tier colors, uniform 上下文 label, muted ring for historical readings, 0%, and unavailable', async () => {
    const usageStore = useUsageStore();
    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-normal',
      generation: 1,
      context: { seq: 1, remaining_percent: 68 },
      quota: { pool_id: 'p1', seq: 1, five_hour_percent: 42, week_percent: 80 },
    });
    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-caution',
      generation: 1,
      context: { seq: 1, remaining_percent: 38 },
      quota: { pool_id: 'p1', seq: 2, five_hour_percent: 42, week_percent: 80 },
    });
    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-warn',
      generation: 1,
      context: { seq: 1, remaining_percent: 16 },
      quota: { pool_id: 'p1', seq: 3, five_hour_percent: 42, week_percent: 80 },
    });
    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-zero',
      generation: 1,
      context: { seq: 1, remaining_percent: 0 },
      quota: { pool_id: 'p1', seq: 4, five_hour_percent: 42, week_percent: 80 },
    });
    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-none',
      generation: 1,
      context: { seq: 1, remaining_percent: null },
      quota: { pool_id: 'p1', seq: 5, five_hour_percent: 42, week_percent: 80 },
    });

    const wrapper = mount(ContextRemainingBadge, { props: { branchId: 'b-ctx-normal' } });
    expect(wrapper.attributes('data-level')).toBe('normal');
    expect(wrapper.attributes('data-historical')).toBe('false');
    expect(wrapper.text()).toContain('上下文');
    expect(wrapper.get('[data-testid="context-remaining-value"]').text()).toBe('68%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[1]?.attributes('stroke')).toBe(
      'var(--status-success)',
    );

    await wrapper.setProps({ branchId: 'b-ctx-caution' });
    expect(wrapper.attributes('data-level')).toBe('caution');
    expect(wrapper.get('[data-testid="context-remaining-value"]').text()).toBe('38%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[1]?.attributes('stroke')).toBe(
      'var(--status-caution)',
    );

    await wrapper.setProps({ branchId: 'b-ctx-warn' });
    expect(wrapper.attributes('data-level')).toBe('warning');
    expect(wrapper.get('[data-testid="context-remaining-value"]').text()).toBe('16%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[1]?.attributes('stroke')).toBe(
      'var(--status-orange)',
    );

    await wrapper.setProps({ branchId: 'b-ctx-zero' });
    expect(wrapper.attributes('data-level')).toBe('danger');
    expect(wrapper.get('[data-testid="context-remaining-value"]').text()).toBe('0%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[0]?.attributes('stroke')).toBe(
      'var(--status-danger)',
    );

    await wrapper.setProps({ branchId: 'b-ctx-none' });
    expect(wrapper.attributes('data-level')).toBe('unavailable');
    expect(wrapper.get('[data-testid="context-remaining-value"]').text()).toBe('暂不可用');
    expect(wrapper.find('svg[role="progressbar"]').exists()).toBe(false);

    // 上次会话实测剩余量：仍统一显示「上下文」，圆环改为浅色（如浅绿色）
    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-none',
      generation: 1,
      context: { seq: 2, remaining_percent: null, last_remaining_percent: 72 },
      quota: { pool_id: 'p1', seq: 6, five_hour_percent: 42, week_percent: 80 },
    });
    await wrapper.vm.$nextTick();
    expect(wrapper.attributes('data-historical')).toBe('true');
    expect(wrapper.attributes('data-level')).toBe('normal');
    expect(wrapper.text()).toContain('上下文');
    expect(wrapper.text()).not.toContain('上次上下文');
    expect(wrapper.text()).toContain('72%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[1]?.attributes('stroke')).toBe(
      'var(--status-success-muted)',
    );
    expect(usageStore.getContextRemaining('b-ctx-none')).toBeNull();

    usageStore.applyUsageSnapshot({
      branch_id: 'b-ctx-none',
      generation: 1,
      context: { seq: 3, remaining_percent: null, last_remaining_percent: 0 },
      quota: { pool_id: 'p1', seq: 7, five_hour_percent: 42, week_percent: 80 },
    });
    await wrapper.vm.$nextTick();
    expect(wrapper.attributes('data-level')).toBe('danger');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[0]?.attributes('stroke')).toBe(
      'var(--status-danger-muted)',
    );
    wrapper.unmount();
  });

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
        isMobile: false,
        isSidebarCollapsed: false,
      },
    });
    expect(wrapper.find('[data-testid="breadcrumb-ellipsis"]').exists()).toBe(false);
    expect(wrapper.text()).toContain('根分支');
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
    expect(wrapper.text()).toContain('四层');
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
          body: { project_id: 'default', title: '新建会话', harness_id: 'codex', reuse_blank: true },
        },
        expect.anything(),
      );
      const tree = useTreeStore().trees[0];
      expect(tree.title).toBe('新建会话');
      expect(router.currentRoute.value.params.branchId).toBe(tree.root_branch_id);
      const branches = useBranchStore();
      await branches.loadBranch(tree.root_branch_id);
      branches.setDraft(tree.root_branch_id, '保留草稿');
      sidebar.vm.$emit('create-tree');
      await flushPromises();
      expect(router.currentRoute.value.params.branchId).toBe(tree.root_branch_id);
      expect(branches.getDraft(tree.root_branch_id)).toBe('保留草稿');
      expect(useTreeStore().trees.filter((t) => t.title === '新建会话')).toHaveLength(1);
      branches.resetAll();
      sidebar.vm.$emit('rename-branch', useTreeStore().trees[0].root);
      await nextTick();
      expect(body.find('[aria-label="重命名对话树"]').exists()).toBe(true);
      expect(body.find(picker).exists()).toBe(false);
    } finally {
      wrapper.unmount();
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
    };
    try {
      await flushPromises();
      const push = vi.spyOn(router, 'push');
      await row('b-raft-root').get('[aria-label="展开子分支"]').trigger('click');
      await row('b-root').get('[draggable]').trigger('click');
      expect(push).not.toHaveBeenCalled();
      expect(row('b-tco').exists()).toBe(false);

      await click('b-root');
      expect(router.currentRoute.value.params.treeId).toBe('tree-recursion');
      expect(row('b-tco').exists()).toBe(true);
      await row('b-tco').get('[aria-label="折叠子分支"]').trigger('click');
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
      await click('b-raft-election');
      await click('b-raft-election');
      expect(push).toHaveBeenCalledTimes(4);
      expect(row('b-tco').exists()).toBe(true);
    } finally {
      wrapper.unmount();
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('ChildBranchDrawer freezes inputs and blocks Escape close during preparing state', async () => {
    const branchStore = useBranchStore();
    branchStore.openChildDrawer('b-root', {
      message_version_id: 'v1',
      start_offset: 0,
      end_offset: 5,
      exact_text: '尾调用优化',
      prefix: '',
      suffix: '',
      normalization_version: 1,
    });
    branchStore.childDrawer.status = 'preparing';
    branchStore.childDrawer.stageMessage = '正在整理上下文并创建分支…';

    const wrapper = mount(ChildBranchDrawer, {
      global: {
        stubs: {
          Teleport: true,
        },
      },
    });

    expect(wrapper.find('[data-testid="drawer-preparing-banner"]').exists()).toBe(true);
    const textarea = wrapper.find('textarea');
    expect(textarea.attributes('disabled')).toBeDefined();

    expect(wrapper.get('[data-testid="harness-picker-trigger"]').attributes('disabled')).toBeDefined();

    // Esc 在 preparing 期间不可关闭抽屉
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(branchStore.childDrawer.open).toBe(true);

    wrapper.unmount();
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

    expect(expiredWrapper.get('[data-testid="approval-countdown"]').text()).toContain('已过期');
    const buttons = expiredWrapper.findAll('button');
    expect(buttons.length).toBe(2);
    for (const btn of buttons) {
      expect(btn.attributes('disabled')).toBeDefined();
    }
    expiredWrapper.unmount();
  });

  it('persists custom font size, chat width, and theme across reload', () => {
    const store1 = useSettingsStore();
    expect(store1.localPrefs.theme).toBe('dark');
    store1.setTheme('light');
    store1.setFontSize(18);
    store1.setChatWidth(1040);
    store1.setSendShortcut('ctrl_enter');

    expect(document.documentElement.classList.contains('dark')).toBe(false);
    expect(document.documentElement.style.getPropertyValue('--reading-font-size')).toBe('18px');
    expect(document.documentElement.style.getPropertyValue('--reading-max-width')).toBe('1040px');

    // 模拟刷新重启（新建 Pinia 实例重新读取 localStorage）
    setActivePinia(createPinia());
    const store2 = useSettingsStore();
    expect(store2.localPrefs.theme).toBe('light');
    expect(store2.localPrefs.fontSize).toBe(18);
    expect(store2.localPrefs.chatWidth).toBe(1040);
    expect(store2.localPrefs.sendShortcut).toBe('ctrl_enter');

    store2.resetLocalPreferences();
    expect(store2.localPrefs.theme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(store2.localPrefs.fontSize).toBe(15);
    expect(store2.localPrefs.chatWidth).toBe(760);
    expect(store2.localPrefs.sendShortcut).toBe('enter');
  });
});

it('来源栏左侧为纯图标导航与悬停引文引号，右侧为分支悬停跳转控件', async () => {
  const source = {
    parent_branch_id: 'parent',
    parent_branch_title: '父分支',
    anchor: {
      id: 'a',
      message_version_id: 'v',
      start_offset: 0,
      end_offset: 2,
      exact_text: '递归',
      prefix: '',
      suffix: '',
      normalization_version: 1,
      child_branch_id: 'child',
      child_branch_title: '子分支',
      created_at: '',
    },
  };
  const childBranches = [
    makeNode('c1', '子分支一：尾调用栈帧', 2, 'child'),
    makeNode('c2', '子分支二：编译器优化', 2, 'child'),
  ];
  const host = document.createElement('div');
  document.body.appendChild(host);

  const wrapper = mount(SourceAnchorBar, {
    attachTo: host,
    props: { source, title: '子分支节点名', childBranches, showLocateInParent: true },
  });
  const [back, locate, quoteTrigger, branchesTrigger] = wrapper.findAll('button');
  expect(back.text().trim()).toBe('');
  expect(back.attributes('aria-label')).toBe('返回上一层');
  expect(back.get('svg').attributes('width')).toBe('21');
  expect(locate.text().trim()).toBe('');
  expect(locate.attributes('aria-label')).toBe('定位原文');
  expect(quoteTrigger.attributes('data-testid')).toBe('source-quote-trigger');
  expect(quoteTrigger.classes()).toContain('text-[var(--text-muted)]');
  expect(wrapper.get('[data-testid="pane-node-title"]').text()).toBe('子分支节点名');
  expect(branchesTrigger.attributes('data-testid')).toBe('child-branches-trigger');
  expect(branchesTrigger.get('[data-testid="child-branches-count"]').text()).toBe('2');

  // 栏内不再直接展示引文与展开按钮
  expect(wrapper.text()).not.toContain('源自「');
  expect(wrapper.text()).not.toContain('递归');
  expect(wrapper.text()).not.toContain('展开');

  // 鼠标悬停在引号图标上，浮出顶层引文控件并以浅色字体展示引文
  await quoteTrigger.trigger('mouseenter');
  await flushPromises();
  const quotePopover = document.body.querySelector('[data-testid="source-quote-popover"]');
  expect(quotePopover).not.toBeNull();
  const quoteContent = quotePopover!.querySelector('[data-testid="source-quote-content"]');
  expect(quoteContent?.textContent?.trim()).toBe('递归');
  expect(quoteContent?.className).toContain('text-[var(--text-secondary)]');

  // 悬停在分支控件上，浮出纵向排列的子分支列表并可点击跳转
  await branchesTrigger.trigger('mouseenter');
  await flushPromises();
  const popover = document.body.querySelector('[data-testid="child-branches-popover"]');
  expect(popover).not.toBeNull();
  const items = popover!.querySelectorAll('[role="menuitem"]');
  expect(items).toHaveLength(2);
  expect(items[0].textContent).toContain('子分支一：尾调用栈帧');
  expect(items[1].textContent).toContain('子分支二：编译器优化');

  (items[1] as HTMLButtonElement).click();
  await flushPromises();
  expect(wrapper.emitted('select-child')).toEqual([['c2']]);
  expect(document.body.querySelector('[data-testid="child-branches-popover"]')).toBeNull();

  // 无子分支时悬停显示空态提示
  await wrapper.setProps({ childBranches: [] });
  await branchesTrigger.trigger('mouseenter');
  await flushPromises();
  expect(document.body.querySelector('[data-testid="child-branches-empty"]')?.textContent).toContain(
    '暂无子分支',
  );

  await back.trigger('click');
  expect(wrapper.emitted('jump-parent')).toEqual([[source]]);
  wrapper.unmount();
  host.remove();
});

describe('brand icon and version indicator', () => {
  it('uses fixed green-and-white favicon.svg without theme color variables', () => {
    const frontendRoot = resolve(__dirname, '../..');
    const svg = readFileSync(resolve(frontendRoot, 'public/favicon.svg'), 'utf-8');
    const html = readFileSync(resolve(frontendRoot, 'index.html'), 'utf-8');

    expect(html).toContain('href="/favicon.svg"');
    expect(svg).toContain('fill="#2F7D57"');
    expect(svg).toContain('fill="#FFFFFF"');
    expect(svg).not.toMatch(/var\(--|currentColor/i);
  });

  it('renders brand icon and muted version synced with package.json in desktop and mobile headers', async () => {
    const pkg = JSON.parse(
      readFileSync(resolve(__dirname, '../../package.json'), 'utf-8'),
    ) as { version: string };
    const expectedVersion = formatAppVersion(pkg.version);

    expect(formatAppVersion('0.2.0')).toBe('v0.2.0');
    expect(formatAppVersion('v0.2.0')).toBe('v0.2.0');

    // 桌面侧栏左上角
    Object.defineProperty(window, 'innerWidth', { value: 1280, configurable: true });
    const desktopWrapper = mount(AppShell);
    const icon = desktopWrapper.get('[data-testid="brand-icon"]');
    const iconSrc = icon.attributes('src') ?? '';
    expect(
      iconSrc === '/favicon.svg' ||
        (iconSrc.startsWith('data:image/svg+xml') &&
          iconSrc.includes('%232F7D57') &&
          iconSrc.includes('%23FFFFFF')),
    ).toBe(true);
    const versionEl = desktopWrapper.get('[data-testid="app-version"]');
    expect(versionEl.text()).toBe(expectedVersion);
    expect(versionEl.classes()).toContain('text-[var(--text-muted)]');
    desktopWrapper.unmount();

    // 窄屏抽屉左上角
    Object.defineProperty(window, 'innerWidth', { value: 640, configurable: true });
    const mobileWrapper = mount(AppShell, {
      props: { mobileDrawerOpen: true },
      global: { stubs: { Teleport: true } },
    });
    const mobileIconSrc = mobileWrapper.get('[data-testid="brand-icon"]').attributes('src') ?? '';
    expect(
      mobileIconSrc === '/favicon.svg' ||
        (mobileIconSrc.startsWith('data:image/svg+xml') &&
          mobileIconSrc.includes('%232F7D57') &&
          mobileIconSrc.includes('%23FFFFFF')),
    ).toBe(true);
    expect(mobileWrapper.get('[data-testid="app-version"]').text()).toBe(expectedVersion);
    mobileWrapper.unmount();
  });
});

describe('accent theme color customization', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove('dark');
    document.documentElement.removeAttribute('data-accent');
    document.documentElement.removeAttribute('style');
    setActivePinia(createPinia());
  });

  it('persists preset and custom accent colors across reload and resets to ocean blue', () => {
    const store1 = useSettingsStore();
    expect(store1.localPrefs.accentColor).toBe('ocean');

    store1.setAccentColor('terracotta');
    expect(document.documentElement.getAttribute('data-accent')).toBe('terracotta');
    expect(document.documentElement.style.getPropertyValue('--accent-primary')).toBe('');

    setActivePinia(createPinia());
    const store2 = useSettingsStore();
    expect(store2.localPrefs.accentColor).toBe('terracotta');

    expect(store2.setCustomAccentColor('not-a-color')).toBe(false);
    expect(store2.setCustomAccentColor('#2563eb')).toBe(true);
    expect(store2.localPrefs.accentColor).toBe('custom');
    expect(store2.localPrefs.customAccentColor).toBe('#2563EB');
    expect(document.documentElement.getAttribute('data-accent')).toBe('custom');
    expect(document.documentElement.style.getPropertyValue('--accent-primary')).toMatch(/^#[0-9A-F]{6}$/);

    // 切换深色模式时自动重算适配深底的主题色
    store2.setTheme('dark');
    const darkPrimary = document.documentElement.style.getPropertyValue('--accent-primary');
    expect(contrastRatio(darkPrimary, '#22201D')).toBeGreaterThanOrEqual(4.5);

    // 恢复默认后回到静谧蓝并清空内联变量覆写
    store2.resetLocalPreferences();
    expect(store2.localPrefs.accentColor).toBe('ocean');
    expect(document.documentElement.getAttribute('data-accent')).toBe('ocean');
    expect(document.documentElement.style.getPropertyValue('--accent-primary')).toBe('');
  });

  it('derives contrast-safe custom accent tokens for extreme light and dark colors', () => {
    expect(normalizeHexColor('abc')).toBe('#AABBCC');
    expect(normalizeHexColor(' #0d9488 ')).toBe('#0D9488');
    expect(normalizeHexColor('#12345')).toBeNull();

    // 极亮黄在浅底上自动压暗保证对比度
    const yellowLight = deriveCustomAccentTokens('#FACC15', 'light');
    expect(contrastRatio(yellowLight['--accent-primary'], '#FAF9F6')).toBeGreaterThanOrEqual(4.5);

    // 极暗色在深底上自动提亮保证对比度
    const darkOnDark = deriveCustomAccentTokens('#111827', 'dark');
    expect(contrastRatio(darkOnDark['--accent-primary'], '#22201D')).toBeGreaterThanOrEqual(4.5);
  });

  it('SettingsModal appearance tab lets user switch dot-only accent presets and custom accent colors', async () => {
    const store = useSettingsStore();
    const wrapper = mount(SettingsModal, {
      props: { open: true },
      global: { stubs: { Teleport: true } },
    });

    const forestBtn = wrapper.get('[data-testid="accent-preset-forest"]');
    // 设置中的默认选项均排在首位：主题模式（深色）、主题色（静谧蓝）、Markdown 主题（浮世清川）
    expect(
      wrapper.findAll('[data-testid^="theme-mode-"]').map((el) => el.attributes('data-testid')),
    ).toEqual(['theme-mode-dark', 'theme-mode-light', 'theme-mode-system']);
    expect(
      wrapper.findAll('[data-testid^="accent-preset-"]').map((el) => el.attributes('data-testid')),
    ).toEqual([
      'accent-preset-ocean',
      'accent-preset-terracotta',
      'accent-preset-forest',
      'accent-preset-indigo',
      'accent-preset-rose',
      'accent-preset-amber',
    ]);
    // 主题色预设为纯颜色点，不渲染名称文字；主题色/阅读字号/对话区宽度下方不展示文字解释
    expect(forestBtn.text().trim()).toBe('');
    expect(wrapper.find('[data-testid="active-accent-label"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('同步应用于主操作按钮');
    expect(wrapper.text()).not.toContain('正文行高保持 1.7 纸感阅读比例');
    expect(wrapper.text()).not.toContain('不会超出当前主区可用宽度');

    await forestBtn.trigger('click');
    await flushPromises();
    expect(store.localPrefs.accentColor).toBe('forest');
    expect(wrapper.get('[data-testid="accent-preset-forest"]').attributes('aria-pressed')).toBe('true');
    expect(document.documentElement.getAttribute('data-accent')).toBe('forest');

    const hexInput = wrapper.get('[data-testid="custom-accent-hex"]');
    await hexInput.setValue('#0D9488');
    expect(store.localPrefs.accentColor).toBe('custom');
    expect(store.localPrefs.customAccentColor).toBe('#0D9488');
    expect(store.activeAccentLabel).toBe('自定义 #0D9488');

    wrapper.unmount();
  });

  it('persists markdown theme preset, displays full palette swatches without muted descriptions, and allows switching in SettingsModal', async () => {
    document.documentElement.removeAttribute('data-markdown-theme');
    const store = useSettingsStore();
    expect(store.localPrefs.markdownTheme).toBe('kanagawa');

    const wrapper = mount(SettingsModal, {
      props: { open: true },
      global: { stubs: { Teleport: true } },
    });

    expect(wrapper.get('[data-testid="active-markdown-theme-label"]').text()).toBe('浮世清川');
    expect(
      wrapper
        .findAll('[data-testid^="markdown-theme-"]:not([data-testid^="markdown-theme-palette-"])')
        .map((el) => el.attributes('data-testid')),
    ).toEqual([
      'markdown-theme-kanagawa',
      'markdown-theme-codex',
      'markdown-theme-paper',
      'markdown-theme-ocean',
    ]);
    // Markdown 主题卡片不展示浅色解说文案，并完整展示全部 9 个配色点
    expect(wrapper.text()).not.toContain('Kanagawa 浮世绘暖纸色调');
    expect(wrapper.text()).not.toContain('调整回答正文的标题层级');
    expect(wrapper.findAll('[data-testid="markdown-theme-palette-kanagawa"] > span')).toHaveLength(9);

    await wrapper.get('[data-testid="markdown-theme-codex"]').trigger('click');
    expect(store.localPrefs.markdownTheme).toBe('codex');
    expect(wrapper.get('[data-testid="active-markdown-theme-label"]').text()).toBe('Codex 彩韵');
    expect(document.documentElement.getAttribute('data-markdown-theme')).toBe('codex');
    expect(wrapper.findAll('[data-testid="markdown-theme-palette-codex"] > span')).toHaveLength(9);

    await wrapper.get('[data-testid="markdown-theme-ocean"]').trigger('click');
    expect(store.localPrefs.markdownTheme).toBe('ocean');
    expect(wrapper.get('[data-testid="active-markdown-theme-label"]').text()).toBe('晴岚青蓝');
    expect(document.documentElement.getAttribute('data-markdown-theme')).toBe('ocean');

    store.resetLocalPreferences();
    expect(store.localPrefs.markdownTheme).toBe('kanagawa');
    expect(document.documentElement.getAttribute('data-markdown-theme')).toBe('kanagawa');

    wrapper.unmount();
  });

  it('SettingsModal model tab switches response_verbosity presets and persists global setting', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();
      expect(store.globalSettings.response_verbosity).toBe('balanced');

      const wrapper = mount(SettingsModal, {
        props: { open: true },
        global: { stubs: { Teleport: true } },
      });

      await wrapper.findAll('nav button').find((b) => b.text().includes('模型与搜索'))!.trigger('click');
      await flushPromises();
      expect(wrapper.get('[data-testid="active-verbosity-label"]').text()).toBe('均衡');

      await wrapper.get('[data-testid="verbosity-option-concise"]').trigger('click');
      await flushPromises();
      expect(store.globalSettings.response_verbosity).toBe('concise');
      expect(wrapper.get('[data-testid="active-verbosity-label"]').text()).toBe('简洁');

      await wrapper.get('[data-testid="verbosity-option-detailed"]').trigger('click');
      await flushPromises();
      expect(store.globalSettings.response_verbosity).toBe('detailed');
      expect(wrapper.get('[data-testid="active-verbosity-label"]').text()).toBe('详尽');

      await store.resetGlobalSettingsToDefault();
      expect(store.globalSettings.response_verbosity).toBe('balanced');

      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('Codex 默认展开连接和模型，独立折叠，切换页面保留程序与适配器路径草稿', async () => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const settings = useSettingsStore();
      await settings.init();
      const wrapper = mount(SettingsModal, { props: { open: true } });
      const dialog = new DOMWrapper(document.body).get('[role="dialog"][aria-label="设置"]');
      const group = dialog.get('[aria-controls="harness-settings-tabs"]');
      const child = dialog.get('[aria-controls="codex-settings-tabs"]');
      const openCode = dialog.get('[aria-controls="opencode-settings-tabs"]');
      const [connection, models] = dialog.findAll('#codex-settings-tabs button');
      const selected = () => dialog.findAll('nav [aria-current="page"]').map((b) => b.text());
      expect(group.text()).toBe('Harness 设置');
      expect(group.attributes('aria-expanded')).toBe('true');
      expect(child.attributes('aria-expanded')).toBe('true');
      expect([connection.text(), models.text()]).toEqual(['连接', '模型']);
      expect(child.isVisible()).toBe(true);
      await group.trigger('click');
      expect(group.attributes('aria-expanded')).toBe('false');
      expect(child.isVisible()).toBe(false);
      await group.trigger('click');
      expect(group.attributes('aria-expanded')).toBe('true');
      expect(child.text()).toBe('Codex');
      expect(child.isVisible()).toBe(true);
      await connection.trigger('click');
      await flushPromises();
      expect(selected()).toEqual(['连接']);
      expect(dialog.text()).toContain('重新检测');
      expect(dialog.find('[data-testid="codex-model-settings"]').exists()).toBe(false);
      const path = '#codex-program-path';
      await dialog.get(path).setValue('/example/bin/codex');
      await dialog.get('#codex-acp-path').setValue('/example/bin/acp');
      await dialog.findAll('button').find((b) => b.text() === '查看模型')!.trigger('click');
      expect(selected()).toEqual(['模型']);
      expect(models.attributes('aria-current')).toBe('page');
      expect(dialog.get('[data-testid="codex-model-settings"]').text()).toContain('展示的模型');
      expect(dialog.find(path).exists()).toBe(false);
      expect(dialog.text()).not.toContain('重新检测');
      await child.trigger('click');
      expect(connection.isVisible()).toBe(false);
      expect(openCode.attributes('aria-expanded')).toBe('true');
      expect(selected()).toEqual(['Codex']);
      expect(dialog.text()).toContain('默认模型与思考强度');
      await group.trigger('click');
      expect(child.isVisible()).toBe(false);
      expect(selected()).toEqual(['Harness 设置']);
      await dialog.findAll('nav button').find((b) => b.text() === '模型与搜索')!.trigger('click');
      await dialog.findAll('button').find((b) => b.text().startsWith('前往 Codex 设置'))!.trigger('click');
      expect(models.isVisible()).toBe(true);
      expect(models.attributes('aria-current')).toBe('page');
      await dialog.findAll('nav button').find((b) => b.text() === '输入')!.trigger('click');
      await connection.trigger('click');
      expect((dialog.get(path).element as HTMLInputElement).value).toBe('/example/bin/codex');
      expect(dialog.get<HTMLInputElement>('#codex-acp-path').element.value).toBe('/example/bin/acp');
      await flushPromises();
      await dialog.findAll('form')[0].trigger('submit');
      await flushPromises();
      await dialog.findAll('form')[1].trigger('submit');
      await flushPromises();
      const saved = await mock.api.codex({ action: 'status' });
      expect(saved.program.manual_path).toBe('/example/bin/codex');
      expect(saved.adapter.manual_path).toBe('/example/bin/acp');
      expect(settings.globalSettings.codex_path).toBe('');
      expect(settings.globalSettings.acp_adapter_path).toBe('');
      await dialog.get(path).setValue('/unsaved');
      await child.trigger('click');
      await wrapper.setProps({ open: false });
      await wrapper.setProps({ open: true });
      await flushPromises();
      const reopened = new DOMWrapper(document.body);
      expect(reopened.get('[aria-controls="codex-settings-tabs"]').attributes('aria-expanded')).toBe('true');
      expect(reopened.get<HTMLInputElement>(path).element.value).toBe('/example/bin/codex');
      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('Codex 无模型时可从模型页前往连接页登录和重新检测', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.models = [];
    mock.state.capabilities.auth_status = 'unauthenticated';
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      await useSettingsStore().init();
      const wrapper = mount(SettingsModal, { props: { open: true } });
      const dialog = new DOMWrapper(document.body).get('[role="dialog"][aria-label="设置"]');
      await dialog.findAll('#codex-settings-tabs button')[1].trigger('click');
      expect(dialog.text()).toContain('暂无模型');
      expect(dialog.find('[data-testid="model-picker-trigger"]').exists()).toBe(false);
      await dialog.findAll('button').find((b) => b.text() === '前往连接')!.trigger('click');
      expect(dialog.get('#codex-settings-tabs [aria-current="page"]').text()).toBe('连接');
      await flushPromises();
      expect(dialog.text()).toContain('未认证');
      expect(dialog.text()).toContain('重新检测');
      expect(dialog.find('[data-testid="codex-model-settings"]').exists()).toBe(false);
      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('SettingsModal network tab displays lan_urls and toggles lan_access_enabled', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.lan_urls = ['http://192.168.1.10:5173'];
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();
      expect(store.globalSettings.lan_access_enabled).toBe(true);

      const wrapper = mount(SettingsModal, {
        props: { open: true },
        global: { stubs: { Teleport: true } },
      });

      await wrapper.findAll('nav button').find((b) => b.text().includes('局域网访问'))!.trigger('click');
      await flushPromises();

      const urlsBox = wrapper.get('[data-testid="lan-urls-box"]');
      expect(urlsBox.text()).toContain('http://192.168.1.10:5173');
      expect(urlsBox.text()).toContain('已开放');

      const switchBtn = wrapper.get('[data-testid="lan-access-switch"]');
      expect(switchBtn.attributes('aria-checked')).toBe('true');
      await switchBtn.trigger('click');
      await flushPromises();
      await nextTick();

      expect(store.globalSettings.lan_access_enabled).toBe(false);
      expect(wrapper.get('[data-testid="lan-access-switch"]').attributes('aria-checked')).toBe('false');
      expect(wrapper.get('[data-testid="lan-urls-box"]').text()).toContain('已关闭');

      await wrapper.get('[data-testid="lan-access-switch"]').trigger('click');
      await flushPromises();
      await nextTick();
      expect(store.globalSettings.lan_access_enabled).toBe(true);
      expect(wrapper.get('[data-testid="lan-access-switch"]').attributes('aria-checked')).toBe('true');

      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('CodexLogin prompts to reuse host credentials when unauthenticated and supports reuse or fresh login', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.auth_status = 'unauthenticated';
    mock.state.capabilities.host_login_available = true;
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();

      const wrapper = mount(CodexLogin, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await nextTick();

      expect(wrapper.text()).not.toContain('是否直接使用？');
      await wrapper.get('[data-testid="codex-login-btn"]').trigger('click');
      await flushPromises();
      expect(wrapper.text()).toContain('检测到本机已有 Codex 登录');
      expect(wrapper.text()).toContain('是否直接使用？');
      expect(wrapper.text()).toContain('如果直接使用，当本机已有的 Codex CLI 登录凭据失效时会影响 CurioTree。');
      expect(wrapper.text()).not.toContain('不复制凭据文件');
      const confirmBtn = wrapper.findAll('button').find((b) => b.text().includes('是，直接使用'));
      expect(confirmBtn).toBeDefined();
      await confirmBtn!.trigger('click');
      await flushPromises();
      await nextTick();

      expect(store.capabilities?.auth_status).toBe('authenticated');
      expect(store.capabilities?.auth_mode).toBe('reuse');
      expect(wrapper.text()).not.toContain('检测到本机已有 Codex 登录');
      wrapper.unmount();
    } finally {
      setTransportForTest(null);
    }

    // Declining reuse closes prompt and triggers new login in app directory
    setActivePinia(createPinia());
    const mock2 = new MockCurioServer({ persist: false });
    mock2.state.capabilities.auth_status = 'unauthenticated';
    mock2.state.capabilities.host_login_available = true;
    let startedLogin = 0;
    const origCodexLogin = mock2.api.codexLogin.bind(mock2.api);
    mock2.api.codexLogin = async (action) => {
      if (action === 'start') startedLogin += 1;
      return origCodexLogin(action);
    };
    setTransportForTest({ api: mock2.api, ws: mock2.ws });
    try {
      const store2 = useSettingsStore();
      await store2.init();
      const wrapper2 = mount(CodexLogin, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await nextTick();

      expect(wrapper2.text()).not.toContain('是否直接使用？');
      await wrapper2.get('[data-testid="codex-login-btn"]').trigger('click');
      await flushPromises();
      const declineBtn = wrapper2.findAll('button').find((b) => b.text().includes('否，新建凭据'));
      expect(declineBtn).toBeDefined();
      await declineBtn!.trigger('click');
      await flushPromises();

      expect(startedLogin).toBe(1);
      expect(wrapper2.text()).not.toContain('检测到本机已有 Codex 登录');
      wrapper2.unmount();
    } finally {
      setTransportForTest(null);
    }
  });

  it('CodexLogin displays device auth code and opens authorization page on user click', async () => {
    const mock = new MockCurioServer({ persist: false });
    mock.state.capabilities.auth_status = 'unauthenticated';
    mock.state.capabilities.host_login_available = false;
    let polls = 0;
    mock.api.codexLogin = async (action) => {
      if (action === 'cancel') return { state: 'idle', url: null, code: null };
      polls += 1;
      if (polls === 1) return { state: 'pending', url: null, code: null };
      if (polls === 2) {
        return { state: 'pending', url: 'https://auth.openai.com/codex/device', code: '37HP-61IC0' };
      }
      return { state: 'complete', url: null, code: null };
    };
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const store = useSettingsStore();
      await store.init();
      const wrapper = mount(CodexLogin, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      await nextTick();

      await wrapper.get('[data-testid="codex-login-btn"]').trigger('click');
      await flushPromises();
      await new Promise((r) => setTimeout(r, 600));
      await flushPromises();
      await nextTick();

      expect(wrapper.get('[data-testid="codex-device-code"]').text()).toBe('37HP-61IC0');
      await wrapper.get('[data-testid="codex-copy-open-btn"]').trigger('click');
      expect(openSpy).toHaveBeenCalledWith(
        'https://auth.openai.com/codex/device',
        '_blank',
        'noopener,noreferrer',
      );

      await wrapper.findAll('button').find((b) => b.text().trim() === '取消')!.trigger('click');
      await flushPromises();
      wrapper.unmount();
    } finally {
      openSpy.mockRestore();
      setTransportForTest(null);
    }
  });
});

describe('sidebar minimum width and floating tooltip', () => {
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
  });

  it('defaults desktop sidebar to 260px and enforces 240px minimum width on drag and stored value', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 1280, configurable: true });

    // 首次无缓存时默认为 260px，而非被 Number(null) 误压到最小值
    const wrapper1 = mount(AppShell);
    const aside1 = wrapper1.get('[data-testid="desktop-sidebar"]');
    expect(aside1.attributes('style')).toContain('width: 260px');

    // 向左拖拽到小于最小宽度时，夹紧至 240px
    await wrapper1.get('[data-testid="sidebar-resizer"]').trigger('mousedown');
    window.dispatchEvent(new MouseEvent('mousemove', { clientX: 100 }));
    await flushPromises();
    expect(aside1.attributes('style')).toContain('width: 240px');
    window.dispatchEvent(new MouseEvent('mouseup'));
    expect(localStorage.getItem('curiotree.sidebar.width')).toBe('240');
    wrapper1.unmount();

    // 旧缓存小于 240px 时加载后自动提升到 240px
    localStorage.setItem('curiotree.sidebar.width', '180');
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
    const createBtn = switcherRow.get('button[aria-label="新建对话树"]');
    expect(switcherRow.classes()).toContain('flex');
    expect(switcher.get('span').classes()).toContain('truncate');
    expect(switcher.attributes('title')).toBe(directory.projects[0].title);
    expect(createBtn.classes()).toContain('shrink-0');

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
    expect(wrapper.get('[role="menu"]').text()).toContain('添加项目');
    expect(wrapper.emitted('create-tree')).toHaveLength(1);
    wrapper.unmount();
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

  it('Composer stays compact when idle and expands on click/focus or non-empty draft', async ({ onTestFinished }) => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    const branches = useBranchStore();
    onTestFinished(() => {
      branches.resetAll();
      mock.clearAllTimers();
      setTransportForTest(null);
    });
    const wrapper = mount(Composer, {
      props: { branchId: 'b-root' },
    });

    // 初始未点击且无草稿：收起为单行紧凑悬浮胶囊
    expect(wrapper.get('[data-testid="composer-section"]').attributes('data-expanded')).toBe('false');
    const frame = wrapper.get('[data-testid="composer-section"] > div').element as HTMLElement;
    expect(frame.style.maxWidth).toBe('516px');
    expect(wrapper.get('textarea').classes()).toEqual(
      expect.arrayContaining(['h-[30px]', 'text-[15px]']),
    );
    expect(wrapper.get('[data-testid="composer-harness"]').classes()).toContain('text-[13px]');
    await wrapper.setProps({ compact: true });
    expect(frame.style.maxWidth).toBe('432px');
    await wrapper.setProps({ compact: false });
    expect(wrapper.get('[data-testid="composer-expanded-footer"]').attributes('data-visible')).toBe(
      'false',
    );
    expect(wrapper.find('[data-testid="context-remaining-badge"]').exists()).toBe(false);
    expect(wrapper.get('[data-testid="composer-harness"]').element.tagName).toBe('SPAN');
    expect(wrapper.find('[data-testid="verbosity-picker-trigger"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="model-picker-trigger"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="effort-picker-trigger"]').exists()).toBe(false);

    // 点击输入区后平滑展开为多行输入区与底部操作栏
    await wrapper.get('[data-testid="composer-box"]').trigger('click');
    await flushPromises();
    expect(wrapper.get('[data-testid="composer-section"]').attributes('data-expanded')).toBe('true');
    expect(frame.style.maxWidth).toBe('var(--reading-max-width)');
    expect(wrapper.get('textarea').classes()).toEqual(
      expect.arrayContaining(['h-[72px]', 'text-[13px]']),
    );
    expect(wrapper.get('[data-testid="composer-expanded-footer"]').attributes('data-visible')).toBe(
      'true',
    );
    expect(wrapper.findAll('[data-testid="context-remaining-badge"]')).toHaveLength(1);

    // 失焦且草稿为空时自动收起
    await wrapper.get('[data-testid="composer-box"]').trigger('focusout', { relatedTarget: null });
    await flushPromises();
    expect(wrapper.get('[data-testid="composer-section"]').attributes('data-expanded')).toBe('false');

    // 有草稿时即使失焦也保持展开，避免丢失正在编写的内容
    await wrapper.get('textarea').setValue('保留草稿');
    await wrapper.get('[data-testid="composer-box"]').trigger('focusout', { relatedTarget: null });
    await flushPromises();
    expect(wrapper.get('[data-testid="composer-section"]').attributes('data-expanded')).toBe('true');

    wrapper.unmount();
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
    document.body.appendChild(outside);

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

    // 浏览器选区被清空（selectionchange）时同样触发 dismiss
    window.getSelection()?.removeAllRanges();
    document.dispatchEvent(new Event('selectionchange'));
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

  it('ChildBranchDrawer floats near selection with "提问" label and smart outside-click dismissal', async () => {
    const branchStore = useBranchStore();
    const outside = document.createElement('div');
    document.body.appendChild(outside);

    branchStore.openChildDrawer(
      'b-root',
      {
        message_version_id: 'v1',
        start_offset: 0,
        end_offset: 5,
        exact_text: '尾调用优化',
        prefix: '',
        suffix: '',
        normalization_version: 1,
      },
      { top: 180, left: 420, width: 100, height: 22 },
    );

    const wrapper = mount(ChildBranchDrawer, {
      attachTo: outside,
    });
    await flushPromises();
    await new Promise((r) => setTimeout(r, 10));

    const popover = document.body.querySelector('[data-testid="child-branch-popover"]') as HTMLElement;
    expect(popover).not.toBeNull();
    // 不再渲染侧栏 <aside>
    expect(document.body.querySelector('aside')).toBeNull();
    // 标签文案已改为「提问」「标题」，不再出现「首个问题」「子分支标题」与底部快捷键提示
    const labelEls = Array.from(popover.querySelectorAll('label'));
    const labels = labelEls.map((el) => el.textContent?.trim());
    expect(labels).toContain('提问');
    expect(labels).toContain('标题');
    expect(labels).not.toContain('子分支标题');
    expect(popover.textContent).not.toContain('首个问题');
    expect(popover.textContent).not.toContain('Ctrl/Cmd + Enter 快速提交');
    // 「提问」标签亮色主题强调，提问输入框带浅主题色轮廓
    const questionLabel = labelEls.find((el) => el.textContent?.trim() === '提问')!;
    expect(questionLabel.className).toContain('text-[var(--accent-primary)]');
    const questionTextarea = popover.querySelector('textarea')!;
    expect(questionTextarea.className).toContain('border-[var(--accent-primary)]/40');
    // 根据划词坐标定位在选区附近
    expect(Number.parseInt(popover.style.top, 10)).toBeGreaterThan(180);

    // 输入草稿后点击外部不误关（方便对照/复制正文）
    branchStore.updateChildDrawerField({ question: '为什么需要尾调用优化？' });
    await flushPromises();
    outside.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    await flushPromises();
    expect(branchStore.childDrawer.open).toBe(true);

    // 清空草稿后点击外部自动关闭
    branchStore.updateChildDrawerField({ question: '' });
    await flushPromises();
    outside.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    await flushPromises();
    expect(branchStore.childDrawer.open).toBe(false);

    wrapper.unmount();
    outside.remove();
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
    expect(wrapper.get('[role="status"]').text()).toBe('正在读取资料…');
    await wrapper.setProps({ activeRun: { ...run, tool_activity: null } });
    expect(wrapper.get('[role="status"]').text()).toBe('生成中…');
    wrapper.unmount();
  });

  it('Composer omits resume-child-drafts button and closing ChildBranchDrawer discards child draft', async () => {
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

      // 即使 store 中存在历史遗留子草稿数据，Composer 也不显示「恢复子分支草稿」入口
      branchStore.childDraftsByParent[rootId] = [
        {
          draft_id: 'cd-legacy-1',
          branch_id: rootId,
          kind: 'child',
          anchor: {
            message_version_id: ver.id,
            start_offset: 0,
            end_offset: 4,
            exact_text: '尾调用',
            prefix: '',
            suffix: '',
            normalization_version: 1,
          },
          title: '',
          question: '遗留草稿',
          model: null,
          effort: null,
          focus_attachment_ids: [],
          uploads: [],
          draft_revision: 1,
          updated_at: '2026-12-14T00:00:00.000Z',
          preparing_request_id: null,
          is_stale: false,
        },
      ];

      const composerWrapper = mount(Composer, {
        props: { branchId: rootId },
      });
      await flushPromises();
      // 未展开时不显示文件及数量图标；展开后才展示可用资料按钮
      expect(composerWrapper.find('[data-testid="composer-materials-trigger-collapsed"]').exists()).toBe(false);
      await composerWrapper.get('textarea').trigger('focus');
      await flushPromises();
      expect(composerWrapper.get('[data-testid="composer-materials-trigger"]').isVisible()).toBe(true);
      expect(composerWrapper.find('[data-testid="resume-child-drafts-trigger"]').exists()).toBe(false);
      expect(composerWrapper.text()).not.toContain('恢复子分支草稿');
      composerWrapper.unmount();

      // 打开划词子分支浮层，输入并同步草稿后点击关闭按钮（×），草稿应立即清理不保留
      branchStore.childDraftsByParent[rootId] = [];
      branchStore.openChildDrawer(
        rootId,
        {
          message_version_id: ver.id,
          start_offset: 0,
          end_offset: 4,
          exact_text: ver.normalized_text.slice(0, 4),
          prefix: '',
          suffix: '',
          normalization_version: 1,
        },
        { top: 180, left: 420, width: 100, height: 22 },
      );
      const drawerWrapper = mount(ChildBranchDrawer, {
        global: { stubs: { Teleport: true } },
      });
      branchStore.updateChildDrawerField({ question: '关闭即不保留' });
      await branchStore.flushChildDraftSync();
      expect(branchStore.getChildDraftsForParent(rootId)).toHaveLength(1);

      await drawerWrapper.get('[data-testid="child-popover-close"]').trigger('click');
      await flushPromises();
      expect(branchStore.childDrawer.open).toBe(false);
      expect(branchStore.getChildDraftsForParent(rootId)).toHaveLength(0);
      drawerWrapper.unmount();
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
      const before = settingsStore.globalSettings.model;
      const composer = mount(Composer, { props: { branchId: root.root_branch_id } });
      const box = composer.get('[data-testid="composer-box"]');
      const collapsed = box.get('[data-testid="usage-item-five_hour"]');
      expect(collapsed.text()).toBe('');
      const label = box.get('[data-testid="composer-harness"]');
      expect(label.text()).toBe('Codex');
      expect(label.classes()).toContain('text-[var(--text-muted)]');
      expect(box.get('textarea').classes()).toContain('placeholder:text-[var(--text-muted)]');
      expect(label.element.nextElementSibling?.contains(collapsed.element)).toBe(true);
      const bar = collapsed.get('[role="progressbar"]');
      expect(bar.attributes('aria-valuenow')).toBe('64');
      expect(bar.get('span').classes()).toContain('bg-[var(--status-success)]');
      expect(bar.get('span').classes()).toContain('opacity-65');
      expect(bar.get('span').attributes('style')).toContain('width: 64%');
      expect(box.find('[data-testid="usage-item-week"]').exists()).toBe(false);
      await box.trigger('click');
      await flushPromises();
      expect(box.findAll('[data-testid="composer-harness"]')).toHaveLength(1);
      expect(box.get('[data-testid="composer-harness"]').text()).toBe('Codex');
      expect(box.find('[data-testid="harness-picker-trigger"]').exists()).toBe(false);
      const quotaBar = box.get('[data-testid="usage-item-five_hour"] [role="progressbar"]');
      expect(quotaBar.attributes('aria-valuenow')).toBe('64');
      expect(quotaBar.get('span').classes()).toContain('bg-[var(--status-success)]');
      expect(quotaBar.get('span').classes()).not.toContain('opacity-65');
      const context = box.get('[data-testid="context-remaining-badge"]');
      expect(context.text()).toContain('上下文');
      expect(context.text()).not.toContain('上下文剩余');
      expect(context.get('[role="progressbar"]').attributes('aria-label')).toBe('上下文');
      expect(box.find('[data-testid="usage-item-week"]').exists()).toBe(false);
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
      expect(settingsStore.globalSettings.model).toBe(before);
      expect((await mock.api.getBranch(root.root_branch_id)).next_model).toBe('gpt-5.4');
      composer.unmount();
      const settingsSection = wrapper.get('[data-testid="sidebar-settings-section"]');
      expect(settingsSection.text()).toContain('设置');
      wrapper.unmount();
    } finally {
      mock.clearAllTimers();
      setTransportForTest(null);
    }
  });

  it('allows choosing response_verbosity in Composer, ChildBranchDrawer, and MessageBubble regenerate menu', async () => {
    const mock = new MockCurioServer({ persist: false, chunkIntervalMs: 5, prepareDelayMs: 10 });
    setTransportForTest({ api: mock.api, ws: mock.ws });
    try {
      const settingsStore = useSettingsStore();
      const treeStore = useTreeStore();
      const branchStore = useBranchStore();
      await settingsStore.init();
      await settingsStore.confirmFirstUse('gpt-6-luna', 'low');
      await settingsStore.setModelVisible('gpt-5.4', false);
      const trees = await treeStore.fetchTrees();
      const rootId = trees[0].root_branch_id;
      await treeStore.loadTree(trees[0].id);
      await branchStore.loadBranch(rootId);

      // 1. 输入框展开时上下文剩余标识紧邻发送按钮左侧，并可选择回答详略度「简洁」并发送
      const composer = mount(Composer, {
        props: { branchId: rootId },
      });
      await composer.get('textarea').setValue('在输入框中选择简洁模式');
      await flushPromises();
      const rightActions = composer.get('[data-testid="composer-right-actions"]');
      const rightActionTestIds = Array.from(rightActions.element.children).map((el) =>
        el.getAttribute('data-testid'),
      );
      expect(rightActionTestIds).toEqual([
        'composer-quota',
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
      branchStore.openChildDrawer(
        rootId,
        {
          message_version_id: ver0.id,
          start_offset: 0,
          end_offset: 2,
          exact_text: ver0.normalized_text.slice(0, 2),
          prefix: '',
          suffix: '',
          normalization_version: 1,
        },
        { top: 180, left: 420, width: 100, height: 22 },
      );
      const childDrawerWrapper = mount(ChildBranchDrawer, {
        global: { stubs: { Teleport: true } },
      });
      await flushPromises();
      const childOptionsRow = childDrawerWrapper.get('[data-testid="child-branch-options-row"]');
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
      const key = branchStore.childDrawer.idempotencyKey;
      await harness.trigger('click');
      const options = childOptionsRow.findAll('[role="menuitemradio"]');
      expect(options.map((opt) => opt.text())).toEqual(['Codex']);
      expect(options[0].attributes('aria-checked')).toBe('true');
      await options[0].trigger('click');
      expect(harness.attributes('aria-expanded')).toBe('false');
      expect(branchStore.childDrawer.idempotencyKey).toBe(key);
      expect(branchStore.childDrawer.model).toBe('gpt-6-luna');
      expect(branchStore.childDrawer.effort).toBe('low');
      const createChild = vi.spyOn(mock.api, 'createChildBranch');
      await childDrawerWrapper.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
      await childDrawerWrapper.get('[data-testid="verbosity-option-detailed"]').trigger('click');
      expect(branchStore.childDrawer.responseVerbosity).toBe('detailed');
      branchStore.updateChildDrawerField({ question: '新建分支详尽追问' });
      const created = await branchStore.submitChildDrawer();
      expect(created?.runId).toBeTruthy();
      expect(createChild.mock.calls[0][1].harness_id).toBe('codex');
      expect(mock.runVerbosityById[created!.runId!]).toBe('detailed');
      childDrawerWrapper.unmount();

      // 3. 重新回答配置菜单中选择回答详略度「简洁」并触发 regenerate 事件
      const bubble = mount(MessageBubble, {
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
      await bubble.get('button[aria-label="重新生成模型选项"]').trigger('click');
      await flushPromises();
      await bubble.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(bubble.find('[data-testid="model-option-gpt-5.4"]').exists()).toBe(false);
      await bubble.get('[data-testid="model-picker-trigger"]').trigger('click');
      await bubble.get('[data-testid="verbosity-picker-trigger"]').trigger('click');
      await bubble.get('[data-testid="verbosity-option-concise"]').trigger('click');
      await bubble.get('[data-testid="confirm-custom-regenerate"]').trigger('click');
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
