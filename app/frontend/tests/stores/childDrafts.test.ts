import { workspacePinia } from '../workspaceAccount';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setActivePinia } from 'pinia';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useBranchStore, useProjectStore, useRunStore, useSettingsStore, useTreeStore } from '@/stores';
import { openChild } from '../openChild';

let mock: MockCurioServer;
const tree = 'tree-recursion',
  parent = 'b-root';
let store: ReturnType<typeof useBranchStore>;
function source(turn = 0) {
  return {
    kind: 'answer' as const,
    message_version_id: store.branchesById[parent].turns[turn].active_answer_version_id!,
  };
}
beforeEach(async () => {
  localStorage.clear();
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false, prepareDelayMs: 90, uploadStepDelayMs: 8 });
  setTransportForTest({ api: mock.api, ws: mock.ws });
  await useSettingsStore().init();
  await useSettingsStore().confirmChoice('codex','gpt-6-luna','low');
  await useTreeStore().loadTree(tree);
  store = useBranchStore();
  await store.loadBranch(parent);
});
afterEach(() => {
  store.resetAll();
  useRunStore().disposeWs();
  mock.clearAllTimers();
  setTransportForTest(null);
});

it('BQ-03 参数不留空项，文字在禁用附件时仍保存，立即切走不会改写父输入', async () => {
  const initial = store.combo(parent);
  const caps = useSettingsStore().harness(initial.harnessId)!;
  caps.files!.enabled = false;
  store.setDraft(parent, '普通输入');
  await openChild(parent, source());
  store.updateChild({ effort: 'high', question: ' \n\t' });
  store.setChildVerbosity('detailed');
  store.activateChild(null);
  expect(store.childRows(parent, tree)).toHaveLength(0);
  expect(await mock.api.listBranchDrafts(parent)).toHaveLength(0);
  const a = await openChild(parent, source());
  expect(a.effort).toBe(initial.effort);
  store.updateChild({ question: '立即离开' });
  const b = await openChild(parent, source(1));
  await vi.waitFor(() => expect(mock.state.drafts[a.draftId!]?.question).toBe('立即离开'));
  expect(b.question).toBe('');
  expect(store.combo(parent)).toEqual(initial);
  expect(store.getDraft(parent)).toBe('普通输入');
  expect((await openChild(parent, source())).question).toBe('立即离开');
  expect(store.childRows(parent, tree)).toHaveLength(1);
});

it('BQ-04 上传期间切走，附件与其他来源隔离。移除最后一项后立刻重开不读回旧草稿', async () => {
  const a = await openChild(parent, source());
  store.enqueueChildFiles([new File(['sample'], 'a.txt', { type: 'text/plain' })]);
  const b = await openChild(parent, source(1));
  store.updateChild({ question: '新来源' });
  await vi.waitFor(() => expect(a.uploads[0].state).toBe('ready'));
  expect(b.uploads).toHaveLength(0);
  await openChild(parent, source());
  expect(await store.submitChild()).toBeNull();
  store.toggleChildFocusAttachment(a.uploads[0].attachment!.attachment_id);
  await store.flushChildDraftSync();
  const before = a.draftId!;
  const remove = store.removeChildUpload(a.uploads[0].uploadId);
  store.activateChild(null);
  const reopened = await openChild(parent, source());
  await remove;
  expect(reopened.draftId).toBeNull();
  expect(reopened.uploads).toEqual([]);
  expect(mock.state.drafts[before]).toBeUndefined();
  expect(b.question).toBe('新来源');
});

it('BQ-05 同来源双页冲突不会自动覆盖新版，也不会升级版本强删', async () => {
  const a = await openChild(parent, source());
  store.updateChild({ question: '第一版' });
  await store.flushChildDraftSync();
  const remote = await mock.api.patchDraft(
    a.draftId!,
    { question: '另一页的输入' },
    a.draftRevision,
  );
  store.updateChild({ question: '本页改动' });
  await store.flushChildDraftSync();
  expect(a.conflict).toBe(true);
  expect(a.question).toBe('本页改动');
  expect(await store.discardChild()).toBe(false);
  expect((await mock.api.getDraft(remote.draft_id)).question).toBe(remote.question);
  await store.reloadChild();
  expect(a.question).toBe(remote.question);
  expect(a.conflict).toBe(false);
  await mock.api.patchDraft(a.draftId!, { question: '最后版本' }, a.draftRevision);
  store.updateChild({ question: '' });
  store.activateChild(null);
  await vi.waitFor(() => expect(a.conflict).toBe(true));
  expect((await mock.api.getDraft(remote.draft_id)).question).toBe('最后版本');
});

it('BQ-06 响应丢失后按原键自动核实，创建期间切走不抢回选择', async () => {
  const original = mock.api.createChildBranch;
  const send = vi.spyOn(mock.api, 'createChildBranch').mockImplementationOnce(async (...args) => {
    await original(...args);
    throw new Error('响应丢失');
  });
  const before = useTreeStore().treeDetailsById[tree].branches.length;
  await openChild(parent, source());
  store.updateChild({ question: '只创建一次' });
  const retry = store.submitChild();
  await vi.waitFor(() => expect(send).toHaveBeenCalledOnce());
  const b = await openChild(parent, source(1));
  expect(await retry).toMatchObject({ treeId: tree });
  expect(send).toHaveBeenCalledOnce();
  expect(store.childCreated).toBeNull();
  expect(store.childSession).toBe(b);
  expect(useTreeStore().treeDetailsById[tree].branches).toHaveLength(before + 1);
  expect(store.childRows(parent, tree)).toHaveLength(1);
});

it('BQ-06 取消准备解锁原稿，不重复提交，失败后可修改再发', async () => {
  const settings = useSettingsStore();
  const initialDefault = settings.defaultsFor('codex');
  const original = store.combo(parent);
  const a = await openChild(parent, source());
  const choice = { model: 'gpt-5.4', effort: 'high' };
  store.updateChild({ question: '准备中', ...choice });
  const pending = store.submitChild();
  expect(await store.submitChild()).toBeNull();
  await vi.waitFor(() => expect(a.requestId).toBeTruthy());
  const actual = mock.api.cancelPreparation;
  const cancel = vi.spyOn(mock.api, 'cancelPreparation').mockImplementationOnce(async (id) => {
    await actual(id);
    throw new Error('取消回执丢失');
  });
  await Promise.all([store.cancelPreparation(), store.cancelPreparation()]);
  expect(cancel).toHaveBeenCalledOnce();
  expect(await pending).toBeNull();
  expect(a.error?.code).toBe('SUMMARY_CANCELLED');
  expect(a.question).toBe('准备中');
  expect(settings.accountSettings?.harness_preferences.codex.default).toEqual(initialDefault);
  store.updateChild({ question: '重试' });
  expect((await store.submitChild())?.branchId).toBeTruthy();
  expect(settings.newSessionCombo('codex')).toEqual(choice);
  expect(store.combo(parent)).toEqual(original);
});

it('BQ-08 已保存且正在准备的首问刷新后只查询原请求', async () => {
  const a = await openChild(parent, source());
  store.updateChild({ question: '准备中恢复' });
  const send = vi.spyOn(mock.api, 'createChildBranch');
  const pending = store.submitChild();
  await vi.waitFor(() => expect(a.requestId).toBeTruthy());
  store.resetAll();
  const restored = await store.resolveChild(parent, a.draftId!);
  store.activateChild(restored);
  expect(restored?.requestId).toBe(a.requestId);
  await pending;
  await vi.waitFor(() => expect(store.childCreated?.branchId).toBeTruthy());
  expect(send).toHaveBeenCalledTimes(1);
});

it('BQ-08 刷新前服务端已消费首问草稿，按原键定位新分支', async () => {
  await useProjectStore().refresh();
  const draft = await openChild(parent, source());
  store.updateChild({ question: '创建过程中刷新' });
  const send = vi.spyOn(mock.api, 'createChildBranch');
  const pending = store.submitChild();
  await vi.waitFor(() => expect(draft.requestId).toBeTruthy());
  store.resetAll();
  await vi.waitFor(() => expect(mock.state.drafts[draft.draftId!]).toBeUndefined());
  const result = await store.createdFromDraft(parent, draft.draftId!);
  expect(result).toBeTruthy();
  expect(mock.state.branches[result!].parent_branch_id).toBe(parent);
  await pending;
  expect(send).toHaveBeenCalledOnce();
  expect(JSON.stringify(sessionStorage)).not.toContain(draft.idempotencyKey);
});
