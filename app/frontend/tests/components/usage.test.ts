import { workspacePinia } from '../workspaceAccount';
import { nextTick } from 'vue';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { useUsageStore } from '@/stores';
import { getApiClient } from '@/api/transport';
import ContextRemainingBadge from '@/components/workspace/ContextRemainingBadge.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';

describe('用量和上下文余量', () => {
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(workspacePinia());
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
    expect(wrapper.find('[data-testid="usage-item-five_hour"]').exists()).toBe(false);
    await update(4, true, 0);
    expect(wrapper.get('[data-testid="usage-item-five_hour"]').text()).toContain('0%');
    await update(5, false, 10);
    expect(wrapper.find('[data-testid="usage-item-five_hour"]').exists()).toBe(false);
  });

  it.each(['expanded', 'collapsed'] as const)(
    'shows only the lowest supported quota when %s',
    async (mode) => {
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
            supported_usage_fields: {
              context: true,
              five_hour: fiveSupported,
              week: weekSupported,
            },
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
      expect(await update(57.4, 57.1)).toEqual(['本周剩余', '57']);
      expect(await update(15, 15)).toEqual(['5小时剩余', '15']);
      expect(wrapper.get('[role="progressbar"] span').classes()).toContain(
        'bg-[var(--status-orange)]',
      );
      expect(await update(22, 8)).toEqual(['本周剩余', '8']);
      expect(wrapper.get('[role="progressbar"] span').classes()).toContain(
        'bg-[var(--status-danger)]',
      );
      expect(await update(null, 0)).toEqual(['本周剩余', '0']);
      expect(wrapper.get('[role="progressbar"]').find('span').exists()).toBe(false);
      expect(await update(23, null)).toEqual(['5小时剩余', '23']);
      expect(await update(1, 45, false)).toEqual(['本周剩余', '45']);
      expect(wrapper.get('[role="progressbar"] span').classes()).toContain(
        'bg-[var(--status-caution)]',
      );
      expect(await update(null, null)).toBe('');
      expect(wrapper.find('[aria-label="剩余额度"]').exists()).toBe(false);
      expect(await update(0, 0, false, false)).toBe('');
      wrapper.unmount();
    },
  );

  it('UsageBar colors valid readings and hides unavailable windows', async () => {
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

    expect(wrapper.find('[data-testid="usage-item-week"]').exists()).toBe(false);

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

  it('ContextRemainingBadge starts fresh, keeps same-session readings through reconnect and resets on rebuild', async ({ onTestFinished }) => {
    const store = useUsageStore();
    const wrapper = mount(ContextRemainingBadge, { props: { branchId: null } });
    onTestFinished(() => wrapper.unmount());
    const value = () => wrapper.get('[data-testid="context-remaining-value"]').text();
    const update = async (generation: number, seq: number, remaining: number | null, initial = false) => {
      store.applyUsageSnapshot({
        branch_id: 'b',
        generation,
        context: { seq, remaining_percent: remaining, initial },
        quota: { pool_id: 'p', seq, five_hour_percent: null, week_percent: null },
      });
      await nextTick();
    };
    expect(value()).toBe('100%');
    await wrapper.setProps({ branchId: 'b' });
    await update(0, 0, null);
    expect(value()).toBe('100%');
    await update(1, 1, 0);
    await update(1, 2, null);
    expect(value()).toBe('0%');
    expect(wrapper.attributes('data-historical')).toBe('true');

    await update(1, 3, 42);
    store.reconnect();
    const request = vi.spyOn(getApiClient(), 'getBranchUsage').mockRejectedValueOnce(new Error());
    onTestFinished(() => request.mockRestore());
    await store.fetchBranchUsage('b');
    expect(value()).toBe('42%');
    expect(wrapper.attributes('data-historical')).toBe('true');
    await update(1, 0, null);
    expect(value()).toBe('42%');
    await update(2, 0, null, true);
    await update(1, 9, 88);
    expect(value()).toBe('100%');
    expect(wrapper.attributes('data-historical')).toBe('false');
    await update(2, 1, 64);
    expect(value()).toBe('64%');
    await wrapper.setProps({ branchId: null });
    expect(value()).toBe('100%');
    store.resetAll(true);
    await wrapper.setProps({ branchId: 'b' });
    expect(wrapper.text()).toBe('');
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
    expect(wrapper.text()).toContain('剩余容量');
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
    expect(wrapper.find('[data-testid="context-remaining-badge"]').exists()).toBe(false);
    expect(wrapper.text()).toBe('');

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
    expect(wrapper.text()).toContain('剩余容量');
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
});
