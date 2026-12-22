import { workspacePinia } from '../workspaceAccount';
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils';
import { setActivePinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { versionsOf } from '@/engine/branchSync';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import BranchPane from '@/components/workspace/BranchPane.vue';
import MessageBubble from '@/components/workspace/MessageBubble.vue';
import { useBranchStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';

let mock: MockCurioServer;

enableAutoUnmount(afterEach);
beforeEach(async () => {
  localStorage.clear();
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false, chunkIntervalMs: 20 });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  await useSettingsStore().init();
  await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
});

afterEach(() => {
  useRunStore().disposeWs();
  mock.clearAllTimers();
  setTransportForTest(null);
});

it.each([
  ['interrupted', '已中断', '重新发送'],
  ['cancelled', '已取消', '重新发送'],
  ['failed', '生成失败', '重新发送'],
] as const)(
  'only offers a manual retry for the latest %s answer',
  async (status, label, action) => {
    const turn = (await mock.api.getBranch('b-root')).turns[0];
    const version = { ...turn.answer_versions[0], status, run_id: 'original' };
    const bubble = mount(MessageBubble, {
      props: {
        branchId: version.branch_id,
        questionMessageId: turn.question_message_id,
        questionText: turn.question_text,
        questionCreatedAt: turn.question_created_at,
        isLastTurn: true,
        canRegenerate: true,
        version,
      },
    });
    const retry = () => bubble.findAll('button').find((b) => b.text() === action);
    expect(bubble.text()).toContain(label);
    expect(bubble.text()).not.toContain('残文不可划词');
    expect(bubble.text()).not.toContain('重新生成');
    expect(bubble.emitted('retry')).toBeUndefined();
    await retry()!.trigger('click');
    expect(bubble.emitted('retry')).toEqual([['original']]);

    await bubble.setProps({ isHistoricalMode: true });
    expect(retry()).toBeUndefined();
    await bubble.setProps({ isHistoricalMode: false, isLastTurn: false });
    expect(retry()).toBeUndefined();
    await bubble.setProps({ isLastTurn: true, version: { ...version, run_id: null } });
    expect(retry()).toBeUndefined();
  },
);

it.each([true, false])(
  'resends once, streams a new answer and keeps the draft and history (sync=%s)',
  async (sync) => {
    mock.branchSync = sync;
    const store = useBranchStore();
    const runs = useRunStore();
    runs.setBranchRefreshHook((id, request) => store.refreshBranchIfLoaded(id, request));
    runs.initWs();
    const id = (await useTreeStore().createTree('重发', 'codex')).root_branch.id;
    await store.loadBranch(id);
    store.setDraft(id, '原来的问题');
    store.setQuestionVerbosity(id, 'detailed');
    await store.submitQuestion(id);
    const original = runs.getActiveRunForBranch(id)!;
    await runs.cancelRun(original.run_id);
    const question = store.branchesById[id].turns[0];
    store.setDraft(id, '下一条草稿');
    await store.flushQuestionDraftSync(id);
    store.setQuestionVerbosity(id, 'concise');
    const pane = mount(BranchPane, {
      props: { branchId: id, role: 'single' },
    });
    const button = pane.findAll('button').find((b) => b.text() === '重新发送')!;
    const send = mock.api.retryRun;
    let accept!: () => void;
    const pending = new Promise<void>((resolve) => {
      accept = resolve;
    });
    const retry = vi.spyOn(mock.api, 'retryRun').mockImplementationOnce(async (...args) => {
      await pending;
      return send(...args);
    });
    await Promise.all([button.trigger('click'), button.trigger('click')]);
    expect(retry).toHaveBeenCalledTimes(1);
    expect(retry.mock.calls[0][0]).toBe(original.run_id);
    expect(button.attributes('disabled')).toBeDefined();
    expect(pane.get('[data-testid="composer-send-button"]').attributes('disabled')).toBeDefined();
    accept();
    await flushPromises();
    const next = runs.getActiveRunForBranch(id)!;
    expect(next.run_id).not.toBe(original.run_id);
    expect(next.message_id).toBe(original.message_id);
    expect(mock.runVerbosityById[next.run_id]).toBe('detailed');
    expect(pane.find('[data-testid="composer-stop-button"]').exists()).toBe(true);
    expect(pane.text()).not.toContain('重新发送');
    // Streaming and rendering the full answer can outlast the default 1 s wait.
    await vi.waitFor(() => expect(store.branchesById[id].active_run).toBeNull(), {
      timeout: 4000,
    });
    const turns = store.branchesById[id].turns;
    expect(turns).toHaveLength(1);
    expect(turns[0].question_version_id).toBe(question.question_version_id);
    expect(versionsOf(turns[0]).map((v) => v.status)).toEqual(['cancelled', 'completed']);
    expect(turns[0].answer_versions).toHaveLength(sync ? 1 : 2);
    expect(turns[0].active_answer_version_id).toBe(next.answer_version_id);
    expect(store.getDraft(id)).toBe('下一条草稿');
    await expect(mock.api.retryRun(original.run_id, 'stale')).rejects.toMatchObject({
      code: 'HISTORICAL_VERSION_READ_ONLY',
    });
    const materials = vi.spyOn(mock.api, 'getBranchAttachments');
    await store.openVersionView(original.answer_version_id);
    expect(materials).toHaveBeenCalledWith(id, { version_id: question.question_version_id });
    expect(pane.text()).toContain('已取消');
    expect(pane.text()).not.toContain('重新发送');
  },
);
