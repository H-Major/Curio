import { openChild } from '../openChild';
import { mount, flushPromises } from '@vue/test-utils';
import CodexModelSettings from '@/components/modals/CodexModelSettings.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import AuxiliaryModelSettings from '@/components/modals/AuxiliaryModelSettings.vue';
import BranchSummarySettings from '@/components/modals/BranchSummarySettings.vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createPinia, setActivePinia } from 'pinia';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore, useTreeStore, useUsageStore } from '@/stores';

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

describe('communication layer, mock server, and 6-domain stores', () => {
  let mockServer: MockCurioServer;

  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
    mockServer = new MockCurioServer({
      persist: false,
      chunkIntervalMs: 15,
      prepareDelayMs: 60,
      approvalTimeoutMs: 250,
    });
    setTransportForTest({ api: mockServer.api, ws: mockServer.ws });
  });

  afterEach(() => {
    useRunStore().disposeWs();
    mockServer.clearAllTimers();
    setTransportForTest(null);
  });

  it('handles streaming, seq-gap snapshot resync, and anti-resurrection on deleted branch', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();

    await settingsStore.init();
    await settingsStore.confirmFirstUse();
    runStore.initWs();
    runStore.setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));

    await treeStore.fetchTrees();
    await treeStore.loadTree('tree-recursion');
    treeStore.activate('tree-recursion');
    await branchStore.loadBranch('b-ast');
    await wait(30);

    // 故意制造 2 个 WS 任务事件丢失，验证发现 seq 缺口后自动拉取快照补齐
    mockServer.dropNextWsTaskEvents(2);
    branchStore.setDraft('b-ast', '测试序号缺口恢复机制');
    await branchStore.submitQuestion('b-ast');
    await wait(260);

    const reloaded = branchStore.branchesById['b-ast'];
    const latestTurn = reloaded.turns[reloaded.turns.length - 1];
    const latestVer = latestTurn.answer_versions[latestTurn.answer_versions.length - 1];
    expect(latestVer.status).toBe('completed');
    expect(latestVer.raw_text).toContain('核心机制');
    expect(latestVer.raw_text).toContain('进一步探索建议');

    // 删除该分支后，注入一条针对已删节点的迟到任务事件，验证绝不复活
    const { deletedIds } = await treeStore.deleteBranch('b-ast');
    runStore.markBranchesDeleted(deletedIds);
    branchStore.removeDeletedBranches(deletedIds);

    mockServer.emitRawWsEvent({
      type: 'run.delta',
      branch_id: 'b-ast',
      run_id: 'run-ghost',
      seq: 1,
      delta: '幽灵迟到事件',
    });

    expect(treeStore.hasBranch('b-ast')).toBe(false);
    expect(runStore.runsById['run-ghost']).toBeUndefined();
  });

  it('resolves cancel vs completion race strictly by displayed_seq', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();

    await settingsStore.init();
    await settingsStore.confirmFirstUse();
    runStore.initWs();
    await treeStore.loadTree('tree-recursion');
    treeStore.activate('tree-recursion');
    await branchStore.loadBranch('b-tco-frame');

    branchStore.setDraft('b-tco-frame', '普通问题验证取消竞争');
    await branchStore.submitQuestion('b-tco-frame');
    const runId = runStore.activeRunIdByBranch['b-tco-frame'];
    expect(runId).toBeTruthy();

    // 等后端流式跑完（假设 seq 已推进至终态 completed），但界面仅渲染到 displayed_seq = 2
    await wait(240);
    const serverRun = mockServer.state.runs[runId];
    expect(serverRun.status).toBe('completed');
    expect(serverRun.seq).toBeGreaterThan(2);

    // 模拟前端渲染落后，仅记录 displayed_seq = 2 后用户点击取消
    runStore.displayedSeqByRunId[runId] = 2;
    const cancelRes = await runStore.cancelRun(runId);
    expect(cancelRes.status).toBe('completed');
    expect(cancelRes.visible_status).toBe('cancelled');

    // 重连再拉取快照，依然持久化为 cancelled
    const fetchedAfterReconnect = await mockServer.api.getRun(runId);
    expect(fetchedAfterReconnect.visible_status).toBe('cancelled');
  });

  it('FP-10 同轮读取继承资料并搜索，断线后从快照恢复当前工具状态', async () => {
    const settings = useSettingsStore();
    const branches = useBranchStore();
    const runs = useRunStore();
    await settings.init();
    await settings.confirmFirstUse();
    runs.initWs();
    await useTreeStore().loadTree('tree-recursion');
    await branches.loadBranch('b-root');
    branches.setDraft('b-root', '[读取] 之前的示例代码并 [搜索] 相关文档');

    vi.useFakeTimers();
    try {
      await branches.submitQuestion('b-root');
      const id = runs.activeRunIdByBranch['b-root'];
      const run = () => runs.runsById[id];
      expect(mockServer.state.versions[run().answer_version_id].search_enabled).toBe(true);
      // 模拟服务每 15 ms 推进一步。读取后断线，错过切换到搜索的事件。
      await vi.advanceTimersByTimeAsync(30);
      expect(run().tool_activity).toBe('attachment');
      mockServer.simulateDisconnectAndReconnect(20);
      await vi.advanceTimersByTimeAsync(15);
      expect((await mockServer.api.getRun(id)).tool_activity).toBe('search');
      expect(run().tool_activity).toBe('attachment');
      await vi.advanceTimersByTimeAsync(5);
      expect(run().tool_activity).toBe('search');
      await vi.advanceTimersByTimeAsync(10);
      expect(run().tool_activity).toBeNull();
      await vi.advanceTimersByTimeAsync(100);
      expect(run().status).toBe('completed');
      expect(run().text).toContain('#ct-file/');
    } finally {
      vi.useRealTimers();
    }
  });

  it('handles approval.requested allow_once and approval expiry timeout', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();

    await settingsStore.init();
    await settingsStore.confirmFirstUse();
    runStore.initWs();
    runStore.setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));

    // 已有授权附件时，搜索仍按原有规则申请审批。
    await treeStore.loadTree('tree-recursion');
    treeStore.activate('tree-recursion');
    await branchStore.loadBranch('b-root');
    await wait(30);

    // 1. 允许单次审批 -> 任务继续并完成
    branchStore.setDraft('b-root', '[审批] 帮我查询最新资料');
    await branchStore.submitQuestion('b-root');

    const runId1 = runStore.activeRunIdByBranch['b-root'];
    await vi.waitFor(() => expect(runStore.runsById[runId1]?.pending_approval).toBeTruthy());
    const pending1 = runStore.runsById[runId1]?.pending_approval;
    expect(pending1).not.toBeNull();
    expect(pending1?.capability).toBe('web_search');

    await runStore.replyApproval(pending1!.approval_id, runId1, 'allow_once');
    await wait(200);
    expect(runStore.runsById[runId1].visible_status).toBe('completed');

    // 2. 不响应审批 -> 超时自动拒绝
    branchStore.setDraft('b-root', '[审批] 测试审批超时拒绝');
    await branchStore.submitQuestion('b-root');
    await wait(400);
    const allRuns = Object.values(runStore.runsById);
    const timedOut = allRuns.find((r) => r.run_id !== runId1);
    expect(timedOut?.visible_status).toBe('failed');
    expect(timedOut?.error?.code).toBe('PERMISSION_DENIED');
  });

  it('only requires a summary for over-budget history and keeps the draft on failure', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();
    const branchStore = useBranchStore();
    const runStore = useRunStore();

    await settingsStore.init();
    await settingsStore.confirmFirstUse();
    runStore.initWs();

    await treeStore.loadTree('tree-recursion');
    treeStore.activate('tree-recursion');
    await branchStore.loadBranch('b-root');

    const turn = branchStore.currentBranch!.turns[1];
    const rootVer = turn.answer_versions.find((a) => a.id === turn.active_answer_version_id)!;
    const anchor = {
      message_version_id: rootVer.id,
      start_offset: 0,
      end_offset: 4,
      exact_text: rootVer.normalized_text.slice(0, 4),
      prefix: '',
      suffix: rootVer.normalized_text.slice(4, 10),
      normalization_version: 1,
    };

    // Force only the earlier turn over budget.
    const earlier = mockServer.state.branches['b-root'].turns[0];
    const original = earlier.question_text;
    earlier.question_text = 'x'.repeat(200000);
    await openChild('b-root', anchor);
    branchStore.updateChild({ question: '[摘要失败] 请深入解释' });
    const countBefore = treeStore.currentTree!.branches.length;
    expect(await branchStore.submitChild()).toBeNull();
    expect(branchStore.childSession!.error?.code).toBe('SUMMARY_NOT_CONFIGURED');
    await settingsStore.patchGlobalSettings({
      branch_summary: { harness_id: 'codex', model: 'gpt-6-luna', effort: 'low' },
    });
    const failedRes = await branchStore.submitChild();
    expect(failedRes).toBeNull();
    expect(branchStore.childSession!.status).toBe('failed');
    expect(branchStore.childSession!.error?.code).toBe('SUMMARY_FAILED');
    expect(branchStore.childSession!.question).toBe('[摘要失败] 请深入解释');
    expect(treeStore.currentTree!.branches.length).toBe(countBefore);

    // Short history bypasses both configuration checks and the failure trigger.
    earlier.question_text = original;
    await settingsStore.patchGlobalSettings({ branch_summary: null });
    const readyRes = await branchStore.submitChild();
    expect(readyRes).not.toBeNull();
    expect(readyRes!.branchId).toBeTruthy();
    expect(mockServer.state.branches[readyRes!.branchId].summary_turns).toBe(0);
    expect(branchStore.childSession).toBeNull();
    expect(treeStore.currentTree!.branches.length).toBe(countBefore + 1);
  });

  it('merges usage strictly by branch generation/seq and shared quota pool seq', () => {
    const usageStore = useUsageStore();
    usageStore.applyUsageSnapshot({
      branch_id: 'b1',
      generation: 2,
      context: { seq: 5, remaining_percent: 60 },
      quota: { pool_id: 'p1', seq: 10, five_hour_percent: 45, week_percent: 80 },
    });
    // 迟到的旧 generation 或旧 seq 必须忽略
    usageStore.applyUsageSnapshot({
      branch_id: 'b1',
      generation: 1,
      context: { seq: 99, remaining_percent: 99 },
      quota: { pool_id: 'p1', seq: 9, five_hour_percent: 99, week_percent: 99 },
    });
    expect(usageStore.getContextRemaining('b1')).toBe(60);
    expect(usageStore.quota.five_hour_percent).toBe(45);

    // 切换分支不串用上下文，但共享同一额度池
    expect(usageStore.getContextRemaining('b2')).toBeNull();
    usageStore.applyUsageSnapshot({
      branch_id: 'b2',
      generation: 1,
      context: { seq: 1, remaining_percent: 0 },
      quota: { pool_id: 'p1', seq: 11, five_hour_percent: 44, week_percent: null },
    });
    expect(usageStore.getContextRemaining('b2')).toBe(0);
    expect(usageStore.getContextRemaining('b1')).toBe(60);
    expect(usageStore.quota.five_hour_percent).toBe(44);
    expect(usageStore.quota.week_percent).toBeNull();
    usageStore.applyUsageSnapshot({
      branch_id: 'b3',
      generation: 1,
      context: { seq: 1, remaining_percent: 90 },
      quota: { pool_id: 'p2', seq: 1, five_hour_percent: 15, week_percent: 21 },
    });
    expect(usageStore.quotaFor('b1').five_hour_percent).toBe(44);
    expect(usageStore.quotaFor('b2').five_hour_percent).toBe(44);
    expect(usageStore.quotaFor('b3').five_hour_percent).toBe(15);
  });

  it('enforces model/effort compatibility rules and backup restore', async () => {
    const settingsStore = useSettingsStore();
    const treeStore = useTreeStore();

    await settingsStore.init();
    // gpt-6-luna (low) -> gpt-5.4 (supports minimal/medium/high, NOT low) => effort cleared & mismatch flagged
    await settingsStore.selectGlobalModel('gpt-5.4');
    expect(settingsStore.globalSettings.model).toBe('gpt-5.4');
    expect(settingsStore.globalSettings.effort).toBeNull();
    expect(settingsStore.hasEffortMismatch).toBe(true);

    // Selecting a valid effort resolves mismatch
    await settingsStore.selectGlobalEffort('medium');
    expect(settingsStore.hasEffortMismatch).toBe(false);
    expect(settingsStore.globalSettings.effort).toBe('medium');

    // Non-adjustable model clears effort without mismatch
    await settingsStore.selectGlobalModel('codex-mini-fast');
    expect(settingsStore.globalSettings.effort).toBeNull();
    expect(settingsStore.hasEffortMismatch).toBe(false);

    // Backup & restore recovers deleted tree
    const backup = await settingsStore.createBackup();
    await treeStore.fetchTrees();
    const initialCount = treeStore.trees.length;
    const projects = useProjectStore();
    const impact = await projects.impact('delete_tree', 'tree-raft');
    const { operation } = await projects.command({ kind: 'confirm', impact });
    await treeStore.fetchTrees();
    expect(treeStore.trees.length).toBe(initialCount - 1);

    await projects.undo(operation!.id);
    await settingsStore.restoreBackup(backup.id);
    projects.libraryId = '';
    projects.revision = 0;
    await treeStore.fetchTrees();
    expect(treeStore.trees.length).toBe(initialCount);
  });

  it('默认全选，保护已保存和正在选择的组合，隐藏项跨入口、重载及备份恢复生效', async () => {
    const settings = useSettingsStore();
    await settings.init();
    const panel = mount(CodexModelSettings);
    const checkbox = (id: string) => panel.get<HTMLInputElement>(`[data-testid="model-visible-${id}"]`);
    const main = 'gpt-6-luna';
    const alternate = 'gpt-5.4';
    const fixed = 'codex-mini-fast';
    expect(panel.findAll('input:checked')).toHaveLength(settings.allModels.length);
    expect(checkbox(main).element.disabled).toBe(true);
    await settings.patchGlobalSettings({ auxiliary_model: fixed, auxiliary_effort: null });
    expect(checkbox(fixed).element.disabled).toBe(true);
    await expect(settings.setModelVisible(fixed, false)).rejects.toMatchObject({
      code: 'MODEL_VISIBILITY_CONFLICT',
    });
    await panel.get('[data-testid="model-picker-trigger"]').trigger('click');
    await panel.get(`[data-testid="model-option-${alternate}"]`).trigger('click');
    expect(settings.hasEffortMismatch).toBe(true);
    expect(checkbox(main).element.disabled).toBe(true);
    expect(checkbox(alternate).element.disabled).toBe(true);
    await checkbox('gpt-legacy-offline').setValue(false);
    await flushPromises();
    expect(settings.globalSettings.model).toBe(alternate);
    expect(settings.hasEffortMismatch).toBe(true);
    await panel.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await panel.get('[data-testid="effort-option-medium"]').trigger('click');
    await flushPromises();
    expect(checkbox(main).element.disabled).toBe(false);
    await checkbox(main).setValue(false);
    await flushPromises();
    expect(settings.availableModels.map((m) => m.id)).toEqual([alternate, fixed]);
    await expect(settings.useHarnessDefaultCombo()).rejects.toThrow('勾选');
    const backup = await settings.createBackup();
    await settings.resetGlobalSettingsToDefault();
    expect(settings.globalSettings.model).toBe(alternate);
    expect(checkbox(fixed).element.disabled).toBe(false);
    await checkbox(main).setValue(true);
    await flushPromises();
    expect(settings.isModelHidden(main)).toBe(false);
    await settings.restoreBackup(backup.id);
    expect(settings.globalSettings).toMatchObject({
      model: alternate,
      effort: 'medium',
      auxiliary_model: fixed,
    });
    await settings.init();
    expect(checkbox(main).element.checked).toBe(false);
    const auxiliary = mount(AuxiliaryModelSettings);
    const stale = mount(ModelEffortPicker, { props: { model: main, effort: 'low' } });
    expect(stale.get('[data-testid="model-picker-trigger"]').text()).toBe('请重选模型');
    expect(stale.get('[data-testid="effort-picker-trigger"]').attributes('disabled')).toBeDefined();
    for (const wrapper of [panel, auxiliary, stale]) {
      await wrapper.get('[data-testid="model-picker-trigger"]').trigger('click');
      expect(wrapper.find(`[data-testid="model-option-${main}"]`).exists()).toBe(false);
      expect(wrapper.find(`[data-testid="model-option-${alternate}"]`).exists()).toBe(true);
      wrapper.unmount();
    }
  });

  it('保留首次预选，默认显示新发现的模型', async () => {
    const settings = useSettingsStore();
    mockServer.state.settings.model = null;
    mockServer.state.settings.effort = null;
    await settings.init();
    await settings.setModelVisible('gpt-5.4', false);
    expect(settings.globalSettings).toMatchObject({
      model: 'gpt-6-luna',
      effort: 'low',
      first_use_confirmed: false,
    });
    mockServer.state.capabilities.models.push({
      ...mockServer.state.capabilities.models[0],
      id: 'new-model',
    });
    await settings.recheckConnection();
    expect(settings.availableModels.some((model) => model.id === 'new-model')).toBe(true);
    expect(settings.isModelHidden('gpt-5.4')).toBe(true);
  });

  it('分别自动保存标题与摘要，保留另一组待选档位，清空和保存失败互不影响', async () => {
    const settings = useSettingsStore();
    await settings.init();
    await settings.setModelVisible('gpt-5.4', false);
    const legacy = { harness_id: 'codex', model: 'gpt-5.4' };
    await settings.patchGlobalSettings({ branch_summary: legacy });
    const summary = mount(BranchSummarySettings);
    expect(summary.text()).toContain('新建分支时优先保留完整对话原文');
    const title = mount(AuxiliaryModelSettings);
    const model = summary.get('[aria-label="长对话自动总结模型"]');
    const effort = summary.get<HTMLButtonElement>('[aria-label="长对话自动总结思考强度"]');
    async function pick(kind: 'model' | 'effort', id: string) {
      await summary.get('[data-testid="' + kind + '-picker-trigger"]').trigger('click');
      await summary.get('[data-testid="' + kind + '-option-' + id + '"]').trigger('click');
    }
    expect(model.text()).toContain('5.4');
    expect(effort.text()).toContain('Minimal');
    const patch = vi.spyOn(mockServer.api, 'patchSettings');
    await title.get('[data-testid="model-picker-trigger"]').trigger('click');
    await title.get('[data-testid="model-option-gpt-6-luna"]').trigger('click');
    await pick('model', 'gpt-6-luna');
    await flushPromises();
    expect(patch).not.toHaveBeenCalled();
    expect(settings.globalSettings.branch_summary).toEqual(legacy);
    await pick('effort', 'high');
    await flushPromises();
    const saved = { harness_id: 'codex', model: 'gpt-6-luna', effort: 'high' };
    expect(patch).toHaveBeenCalledWith({ branch_summary: saved });
    await title.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await title.get('[data-testid="effort-option-medium"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config?.effort).toBe('medium');
    expect(settings.globalSettings.branch_summary).toEqual(saved);
    patch.mockRejectedValueOnce(new Error('保存失败'));
    await pick('effort', 'low');
    await flushPromises();
    expect(effort.text()).toContain('High');
    expect(settings.globalSettings.branch_summary).toEqual(saved);
    await pick('model', 'codex-mini-fast');
    await flushPromises();
    expect(effort.element.disabled).toBe(true);
    expect(settings.globalSettings.branch_summary).toEqual({
      harness_id: 'codex', model: 'codex-mini-fast', effort: null,
    });
    await summary.get('[aria-label="清空长对话自动总结"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.branch_summary).toBeNull();
    expect(settings.globalSettings.title_config?.effort).toBe('medium');
    patch.mockRejectedValueOnce(new Error('保存失败'));
    await title.get('[aria-label="清空自动起标题"]').trigger('click');
    await flushPromises();
    expect(title.get('[data-testid="effort-picker-trigger"]').text()).toContain('Medium');
    await title.get('[data-testid="model-picker-trigger"]').trigger('click');
    await title.get('[data-testid="model-option-empty"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.title_config).toBeNull();
    title.unmount();
    summary.unmount();
  });

  it('独立保存辅助模型和有效档位，切换固定档及恢复默认时清空强度', async () => {
    const settings = useSettingsStore();
    await settings.init();
    const initial = { ...settings.globalSettings };
    const wrapper = mount(AuxiliaryModelSettings);

    await wrapper.get('[data-testid="model-picker-trigger"]').trigger('click');
    await wrapper.get('[data-testid="model-option-gpt-5.4"]').trigger('click');
    expect(settings.globalSettings.auxiliary_model).toBeNull();

    await wrapper.get('[data-testid="effort-picker-trigger"]').trigger('click');
    await wrapper.get('[data-testid="effort-option-minimal"]').trigger('click');
    expect(wrapper.find('[data-testid="save-title-assistant"]').exists()).toBe(false);
    await flushPromises();
    expect(settings.globalSettings).toEqual({
      ...initial, auxiliary_model: 'gpt-5.4', auxiliary_effort: 'minimal',
      title_config: { harness_id: 'codex', model: 'gpt-5.4', effort: 'minimal' },
    });

    await wrapper.get('[data-testid="model-picker-trigger"]').trigger('click');
    await wrapper.get('[data-testid="model-option-codex-mini-fast"]').trigger('click');
    await flushPromises();
    expect(settings.globalSettings.auxiliary_model).toBe('codex-mini-fast');
    expect(settings.globalSettings.auxiliary_effort).toBeNull();
    await settings.resetGlobalSettingsToDefault();
    expect(settings.globalSettings.auxiliary_model).toBeNull();
    wrapper.unmount();
  });
});
