import { beforeEach, describe, expect, it } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import SourceAnchorBar from '@/components/workspace/SourceAnchorBar.vue';
import ApprovalCard from '@/components/workspace/ApprovalCard.vue';
import ChildBranchDrawer from '@/components/workspace/ChildBranchDrawer.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { useBranchStore, useSettingsStore, useUsageStore } from '@/stores';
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
    store1.setTheme('dark');
    store1.setFontSize(18);
    store1.setChatWidth(1040);
    store1.setSendShortcut('ctrl_enter');

    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(document.documentElement.style.getPropertyValue('--reading-font-size')).toBe('18px');
    expect(document.documentElement.style.getPropertyValue('--reading-max-width')).toBe('1040px');

    // 模拟刷新重启（新建 Pinia 实例重新读取 localStorage）
    setActivePinia(createPinia());
    const store2 = useSettingsStore();
    expect(store2.localPrefs.theme).toBe('dark');
    expect(store2.localPrefs.fontSize).toBe(18);
    expect(store2.localPrefs.chatWidth).toBe(1040);
    expect(store2.localPrefs.sendShortcut).toBe('ctrl_enter');

    store2.resetLocalPreferences();
    expect(store2.localPrefs.fontSize).toBe(15);
    expect(store2.localPrefs.chatWidth).toBe(760);
    expect(store2.localPrefs.sendShortcut).toBe('enter');
  });
});

it('来源栏左侧返回上一层，右侧展开引文', async () => {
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
  const wrapper = mount(SourceAnchorBar, { props: { source } });
  const [back, expand] = wrapper.findAll('button');
  expect(back.text()).toBe('返回上一层');
  expect(expand.text()).toBe('展开完整引文');
  await expand.trigger('click');
  expect(wrapper.get('blockquote').text()).toBe('递归');
  await back.trigger('click');
  expect(wrapper.emitted('jump-parent')).toEqual([[source]]);
  wrapper.unmount();
});
