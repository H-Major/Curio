import { workspacePinia } from '../workspaceAccount';
import { nextTick } from 'vue';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { useSettingsStore, useUsageStore } from '@/stores';
import { MockCurioServer } from '@/api/mock/mockServer';
import { getApiClient, setTransportForTest } from '@/api/transport';
import ContextRemainingBadge from '@/components/workspace/ContextRemainingBadge.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';

describe('用量和上下文余量', () => {
  beforeEach(() => {
    localStorage.clear();
    setActivePinia(workspacePinia());
  });

  it('UsageBar shows the lowest supported window for the selected model, including zero', async ({ onTestFinished }) => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    onTestFinished(() => {
      mock.clearAllTimers();
      setTransportForTest(null);
    });
    await useSettingsStore().init();
    const store = useUsageStore();
    const wrapper = mount(UsageBar, {
      props: { mode: 'summary', harnessId: 'codex', modelId: 'gpt-6-luna' },
    });
    async function update(seq: number, fiveHour: number | null, week: number, supported = true) {
      store.applyQuota({
        pool_id: mock.state.quota.pool_id,
        seq,
        supported_usage_fields: { context: true, five_hour: supported, week: true },
        five_hour_percent: fiveHour,
        week_percent: week,
      });
      await nextTick();
      return wrapper.text();
    }
    expect(await update(1, null, 75)).toBe('本周 75%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[1]?.attributes('stroke')).toBe(
      'var(--status-success)',
    );
    expect(await update(2, 35.4, 35.1)).toBe('本周 35%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[1]?.attributes('stroke')).toBe(
      'var(--status-caution)',
    );
    expect(await update(3, 42, 42)).toBe('5 小时 42%');
    expect(await update(4, 0, 40)).toBe('5 小时 0%');
    expect(wrapper.findAll('svg[role="progressbar"] circle')[0]?.attributes('stroke')).toBe(
      'var(--status-danger)',
    );
    expect(await update(5, 0, 40, false)).toBe('本周 40%');
    await wrapper.setProps({ modelId: null });
    expect(wrapper.text()).toBe('—');
    expect(wrapper.find('svg[role="progressbar"]').exists()).toBe(false);
    wrapper.unmount();
  });

  it('切换同一 Google 连接的模型时只显示所选组，另一组迟到的更新不覆盖它', async ({ onTestFinished }) => {
    const mock = new MockCurioServer({ persist: false });
    setTransportForTest(mock);
    onTestFinished(() => {
      mock.clearAllTimers();
      setTransportForTest(null);
    });
    const fields = { context: true, five_hour: true, week: true };
    const models = ['gemini', 'claude'].map((id) => ({
      ...mock.state.capabilities.models[0],
      id,
      connection_id: 'same',
      pool_id: 'antigravity:same:version:' + id,
      supported_usage_fields: fields,
    }));
    Object.assign(mock.state.capabilities, { harness_id: 'antigravity', models });
    const [gemini, claude] = models;
    mock.state.quotaByPool = {
      [gemini.pool_id]: { pool_id: gemini.pool_id, seq: 1, five_hour_percent: 42, week_percent: 75 },
      [claude.pool_id]: { pool_id: claude.pool_id, seq: 1, five_hour_percent: 10, week_percent: 0 },
    };
    await useSettingsStore().init();
    const usage = useUsageStore();
    const wrapper = mount(UsageBar, {
      props: { mode: 'summary', harnessId: 'antigravity', modelId: gemini.id },
    });
    onTestFinished(() => wrapper.unmount());
    await usage.ensureQuota('antigravity', gemini.id, gemini.pool_id, fields);
    expect(wrapper.text()).toBe('5 小时 42%');
    await wrapper.setProps({ modelId: claude.id });
    expect(wrapper.text()).toBe('—');
    await usage.ensureQuota('antigravity', claude.id, claude.pool_id, fields);
    const branch = Object.values(mock.state.branches)[0];
    branch.harness_id = 'antigravity';
    branch.next_model = gemini.id;
    mock.state.quotaByPool[gemini.pool_id].seq++;
    mock.state.quotaByPool[gemini.pool_id].five_hour_percent = 22;
    await usage.fetchBranchUsage(branch.id);
    expect(wrapper.text()).toBe('本周 0%');
    await wrapper.setProps({ modelId: gemini.id });
    expect(wrapper.text()).toBe('5 小时 22%');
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
    await Promise.all([store.fetchBranchUsage('b'), store.fetchBranchUsage('b')]);
    expect(request).toHaveBeenCalledTimes(1);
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
