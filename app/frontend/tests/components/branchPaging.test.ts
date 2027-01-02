import { flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { responseError } from '@/api/errors';
import { clearToasts, useToasts } from '@/lib/toast';
import { useBranchStore } from '@/stores';
import type { VersionLookupResponse } from '@/types/api';
import { branchId as id, seedTurns } from '../branchSyncFixture';
import { deferred, workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture(true);
const question = '[data-testid="question-bubble"]';
const scroll = '[data-message-scroll]';

it('后台刷新失败时仍可发送，实际提交失败后保留草稿并允许重发', async () => {
  try {
    const { app, mock } = await workspace.open();
    const store = useBranchStore();
    const refreshError = responseError(503, { code: 'CODEX_UNREACHABLE' });
    const sendError = responseError(409, { code: 'BRANCH_BUSY' });
    const sync = vi.spyOn(mock.api, 'syncBranch')
      .mockRejectedValueOnce(refreshError)
      .mockRejectedValueOnce(refreshError);
    const submit = vi.spyOn(mock.api, 'submitQuestion').mockRejectedValueOnce(sendError);
    const input = app.get<HTMLTextAreaElement>('textarea');
    const draft = '保留这条续问';
    await input.setValue(draft);
    await store.refreshBranchIfLoaded(id);
    await flushPromises();

    expect(store.loadErrors[id]).toBe(refreshError.message);
    expect(app.find(question).exists()).toBe(true);
    expect(app.text()).not.toContain(refreshError.message);
    expect(useToasts().items).toHaveLength(0);
    const send = app.get<HTMLButtonElement>('[data-testid="composer-send-button"]');
    expect(send.element.disabled).toBe(false);
    await send.trigger('click');
    await flushPromises();

    expect(submit).toHaveBeenCalledTimes(1);
    expect(sync).toHaveBeenCalledTimes(2);
    expect(store.loadErrors[id]).toBe(refreshError.message);
    expect(useToasts().items).toContainEqual(
      expect.objectContaining({ title: '发送失败', description: sendError.message }),
    );
    expect(input.element.value).toBe(draft);
    expect(send.element.disabled).toBe(false);
    await send.trigger('click');
    await flushPromises();

    expect(submit.mock.calls.map(([, body]) => body.question)).toEqual([draft, draft]);
    expect(input.element.value).toBe('');
    expect(app.findAll(question).filter((bubble) => bubble.text().includes(draft))).toHaveLength(1);
  } finally {
    clearToasts();
  }
});

it('保存草稿期间同步到追加的回答时，续问仍接到最新一轮', async () => {
  const branch = seedTurns(workspace.mock, 1);
  const { app, mock } = await workspace.open();
  const store = useBranchStore();
  const save = deferred<void>();
  const patch = mock.api.patchDraft;
  const patchDraft = vi.spyOn(mock.api, 'patchDraft').mockImplementationOnce(async (...args) => {
    await save.promise;
    return patch(...args);
  });
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const draft = '接着刚才的对话';
  await app.get('textarea').setValue(draft);
  await app.get('[data-testid="composer-send-button"]').trigger('click');
  await flushPromises();
  expect(patchDraft).toHaveBeenCalled();
  expect(submit).not.toHaveBeenCalled();

  seedTurns(mock, 2);
  mock.state.trees[branch.tree_id].summary.revision++;
  await store.refreshBranchIfLoaded(id);
  expect(store.branchesById[id].current_tip_version_id).toBe('answer-2-1');
  save.resolve();
  await flushPromises();

  expect(submit).toHaveBeenCalledTimes(1);
  expect(submit.mock.calls[0][1].tip_version_id).toBe('answer-1-1');
  expect(app.findAll(question).map((bubble) => bubble.text())).toEqual([
    '提问【1】', '提问【2】', draft,
  ]);
  expect(app.get<HTMLTextAreaElement>('textarea').element.value).toBe('');
});

it('上一条回答被替换时刷新回答并保留草稿，由用户再次发送', async () => {
  const branch = seedTurns(workspace.mock, 5);
  branch.turns[4].active_answer_version_id = 'answer-5-4';
  const { app, mock } = await workspace.open();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const input = app.get<HTMLTextAreaElement>('textarea');
  const draft = '按你刚才说的做';
  await input.setValue(draft);
  const send = app.get<HTMLButtonElement>('[data-testid="composer-send-button"]');
  branch.turns[4].active_answer_version_id = 'answer-5-5';
  mock.state.trees[branch.tree_id].summary.revision++;
  await send.trigger('click');
  await flushPromises();

  expect(submit).toHaveBeenCalledTimes(1);
  expect(submit.mock.calls[0][1].tip_version_id).toBe('answer-5-4');
  expect(useBranchStore().branchActionError[id]?.code).toBe('QUESTION_CONTEXT_CHANGED');
  expect(app.get(scroll).text()).toContain('独有回答【5-5】');
  expect(input.element.value).toBe(draft);
  expect(send.element.disabled).toBe(false);
  await send.trigger('click');
  await flushPromises();

  expect(submit).toHaveBeenCalledTimes(2);
  expect(submit.mock.calls[1][1].tip_version_id).toBe('answer-5-5');
  expect(input.element.value).toBe('');
  expect(app.findAll(question).filter((bubble) => bubble.text().includes(draft))).toHaveLength(1);
});

it('LAT-14 opens a verified deep link without waiting for sibling rows', async () => {
  const gate = deferred<void>();
  const { api } = workspace.mock;
  // Even if the deep-linked root is in the first page, the rest may be slow.
  const directory = api.listProjects;
  vi.spyOn(api, 'listProjects').mockImplementationOnce(async (...args) => {
    const data = await directory(...args);
    data.sidebar![0].partial = true;
    return data;
  });
  const list = api.listTrees;
  vi.spyOn(api, 'listTrees').mockImplementation(async (pid) => {
    await gate.promise;
    return list(pid);
  });
  const { app } = await workspace.open();
  expect(app.find(question).exists()).toBe(true);
  const input = app.get<HTMLTextAreaElement>('textarea');
  expect(input.element.readOnly).toBe(false);
  await input.setValue('先写');
  gate.resolve();
  await flushPromises();
  expect(app.find('#branch-row-b-root').exists()).toBe(true);
  expect(app.get('textarea').element).toBe(input.element);
  expect(input.element.value).toBe('先写');
});

it('LAT-14 stages only the target behind membership checks and cancels a superseded navigation', async () => {
  const { app, mock, router } = await workspace.open();
  const gate = deferred<void>();
  const read = mock.api.getTree;
  vi.spyOn(mock.api, 'getTree').mockImplementationOnce(async (tree) => {
    await gate.promise;
    return read(tree);
  });
  const pages = vi.spyOn(mock.api, 'syncBranch');
  const drafts = vi.spyOn(mock.api, 'listBranchDrafts');
  const directory = vi.spyOn(mock.api, 'listProjects');
  const rows = vi.spyOn(mock.api, 'listTrees');
  const store = useBranchStore();
  await router.push('/trees/tree-raft/branches/b-raft-root');
  await flushPromises();
  const signal = pages.mock.calls.find(([b]) => b === 'b-raft-root')?.[3];
  expect(signal?.aborted).toBe(false);
  expect(directory).not.toHaveBeenCalled();
  expect(rows).not.toHaveBeenCalled();
  expect(drafts.mock.calls.some(([b]) => b === 'b-raft-root')).toBe(true);
  expect(store.branchesById['b-raft-root']).toBeUndefined();
  expect(store.draftReads['b-raft-root']).toBeUndefined();
  await router.push('/trees/tree-recursion/branches/b-tco');
  gate.resolve();
  await flushPromises();
  expect(signal?.aborted).toBe(true);
  expect(app.find('section[data-branch-id=b-tco]').exists()).toBe(true);
  expect(store.branchesById['b-raft-root']).toBeUndefined();
});

it('LAT-15 reconciles new drafts even with unchanged text and reads materials only on demand', async () => {
  const api = workspace.mock.api;
  const drafts = vi.spyOn(api, 'listBranchDrafts');
  const materials = vi.spyOn(api, 'getBranchAttachments');
  const { app } = await workspace.open();
  const store = useBranchStore();
  expect(drafts.mock.calls.filter(([b]) => b === 'b-root')).toHaveLength(1);
  expect(materials).not.toHaveBeenCalled();
  const other = await api.createBranchDraft('b-root', { kind: 'question', anchor: null });
  await api.patchDraft(other.draft_id, { question: '另一端保存的文字' }, other.draft_revision);
  await store.syncSubscription('b-root', false);
  await flushPromises();
  expect(store.getDraft('b-root')).toBe('另一端保存的文字');
  await app.get('[data-testid="composer-toggle"]').trigger('click');
  await flushPromises();
  expect(materials).toHaveBeenCalledTimes(1);
});

it('loads one page per user intent, retains input focus and offers an explicit local retry', async () => {
  seedTurns(workspace.mock, 100);
  const full = vi.spyOn(workspace.mock.api, 'getBranch');
  const sync = vi.spyOn(workspace.mock.api, 'syncBranch');
  const { app } = await workspace.open();
  const box = app.get('textarea');
  box.element.focus();
  await box.setValue('保留这份草稿');
  const pane = app.get(scroll);
  expect(app.findAll(question)).toHaveLength(20);
  expect(app.findAll(question)[0].text()).toContain('提问【81】');
  expect(full).not.toHaveBeenCalled();
  sync.mockClear();
  await pane.trigger('scroll');
  await flushPromises();
  expect(sync).not.toHaveBeenCalled();
  const drafts = vi.spyOn(workspace.mock.api, 'listBranchDrafts');
  sync.mockRejectedValueOnce(new Error('临时断线'));
  await pane.trigger('wheel', { deltaY: -30 });
  await flushPromises();
  expect(pane.text()).toContain('未能加载更早的对话');
  await pane.trigger('wheel', { deltaY: -80 });
  expect(sync).toHaveBeenCalledTimes(1);
  const retry = pane.findAll('button').find((b) => b.text() === '重试')!;
  await retry.trigger('click');
  await flushPromises();
  expect(sync).toHaveBeenCalledTimes(2);
  expect(app.findAll(question)).toHaveLength(40);
  await pane.trigger('keydown', { key: 'PageUp' });
  await flushPromises();
  expect(app.findAll(question)).toHaveLength(60);
  // 从历史边缘横滑，轻微纵向偏移不能触发补页。下一次纵滑仍取一页。
  await pane.trigger('touchstart', { touches: [{ clientX: 100, clientY: 100 }] });
  await pane.trigger('touchmove', { touches: [{ clientX: 103, clientY: 102 }] });
  await pane.trigger('touchmove', { touches: [{ clientX: 185, clientY: 110 }] });
  await pane.trigger('touchend');
  await flushPromises();
  expect(app.findAll(question)).toHaveLength(60);
  await pane.trigger('touchstart', { touches: [{ clientX: 100, clientY: 100 }] });
  await pane.trigger('touchmove', { touches: [{ clientX: 103, clientY: 180 }] });
  await flushPromises();
  expect(app.findAll(question)).toHaveLength(80);
  await pane.trigger('wheel', { deltaY: -30 });
  await flushPromises();
  expect(app.findAll(question)).toHaveLength(100);
  expect(sync.mock.calls.map((call) => call[1])).toEqual(
    ['q81', 'q81', 'q61', 'q41', 'q21'].map((at) => ({ mode: 'before', at })),
  );
  expect(drafts).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(box.element);
  expect((box.element as HTMLTextAreaElement).value).toBe('保留这份草稿');
});

it('locates without fetching the gaps, merges toward the bottom and returns directly to the tail', async () => {
  seedTurns(workspace.mock);
  const { app, mock } = await workspace.open();
  const store = useBranchStore();
  const sync = vi.spyOn(mock.api, 'syncBranch');
  const versions = vi.spyOn(mock.api, 'getVersion');
  // jsdom has no layout. The mounted viewport has to be measurable for scroll controls.
  Object.defineProperty(app.get(scroll).element, 'clientHeight', { value: 400 });
  await store.openVersionView('answer-5-5', undefined, { branchId: id });
  await flushPromises();
  expect(sync).toHaveBeenCalledTimes(1);
  expect(sync.mock.calls[0][1]).toEqual({ mode: 'locate', at: 'answer-5-5' });
  expect(versions).not.toHaveBeenCalled();
  expect(app.findAll(question)).toHaveLength(20);
  expect(app.get(scroll).text()).toContain('下方还有对话');
  expect(app.get(scroll).text()).not.toContain('提问【100】');
  // A native wheel has no synthetic wall-clock timestamp. Vue can otherwise
  // reject the test utility's event when the host clock has just moved back.
  app.get(scroll).element.dispatchEvent(new WheelEvent('wheel', { deltaY: 20, bubbles: true }));
  await flushPromises();
  expect(app.findAll(question)).toHaveLength(40);
  expect(sync.mock.calls[1][1]).toEqual({ mode: 'after', at: 'q20' });
  const clock = vi.spyOn(Date, 'now').mockReturnValue(Date.now() - 60_000);
  try {
    // Test Utils stamps synthetic clicks with Date.now(). A real click
    // still reaches this mounted listener after the clock moves back.
    app.get<HTMLButtonElement>('[data-testid=scroll-to-bottom-button]').element.click();
    await flushPromises();
    expect(store.reading[id]).toBeUndefined();
    expect(app.findAll(question)).toHaveLength(20);
    expect(app.get(scroll).text()).toContain('提问【100】');
    expect(sync).toHaveBeenCalledTimes(2);
  } finally {
    clock.mockRestore();
  }
});

it('shows the confirmed version while selecting, retries locally and restores the draft without downloading the current body', async () => {
  seedTurns(workspace.mock, 12);
  const { app, mock } = await workspace.open();
  const store = useBranchStore();
  await app.get('textarea').setValue('返回后续写');
  const previous = '[aria-label="上一版本"]';
  expect(app.get(scroll).text()).toContain('v5 / 5');
  expect(app.get(scroll).text()).not.toContain('独有回答【5-4】');
  const wait = deferred<VersionLookupResponse>();
  const lookup = vi.spyOn(mock.api, 'getVersion').mockReturnValueOnce(wait.promise);
  await app.get(previous).trigger('click');
  expect(app.get(scroll).text()).toContain('独有回答【5-5】');
  expect(app.get('[data-testid=composer-send-button]').attributes('disabled')).toBeDefined();
  lookup.mockRejectedValueOnce(new Error('慢请求'));
  await app.get(previous).trigger('click');
  await flushPromises();
  expect(lookup.mock.calls.map((c) => c[0])).toEqual(['answer-5-4', 'answer-5-3']);
  expect(app.get(scroll).text()).toContain('切换版本失败');
  expect(app.get(scroll).text()).toContain('v5 / 5');
  const retry = app
    .get('[aria-label="切换回答版本"]')
    .findAll('button')
    .find((b) => b.text() === '重试')!;
  await retry.trigger('click');
  await flushPromises();
  wait.resolve(await mock.api.getVersion('answer-5-4'));
  await flushPromises();
  expect(store.currentHistoricalView?.version.id).toBe('answer-5-3');
  expect(app.find('textarea').exists()).toBe(false);
  expect(app.get(scroll).text()).toContain('独有回答【5-3】');
  expect(app.get(scroll).text()).toContain('v3 / 5');
  await app
    .findAll('button')
    .find((b) => b.text() === '回到最新对话')!
    .trigger('click');
  await flushPromises();
  expect((app.get('textarea').element as HTMLTextAreaElement).value).toBe('返回后续写');
  expect(app.get(scroll).text()).toContain('v5 / 5');
  expect(lookup.mock.calls.every((call) => call[0] !== 'answer-5-5')).toBe(true);
});

it('SW-02 从已离线的工具直接发送，自动分支保留来源和分隔线', async () => {
  workspace.mock.state.branches['b-root'].harness_id = 'opencode';
  const { app, mock, router } = await workspace.open();
  const store = useBranchStore();
  const submit = vi.spyOn(mock.api, 'createChildBranch');
  const before = app.findAll(question).map((q) => q.text());
  const input = app.get('textarea');
  await app.get('[data-testid="composer-harness"]').trigger('click');
  await flushPromises();
  document.querySelector<HTMLButtonElement>('[data-testid="harness-picker-trigger"]')!.click();
  await flushPromises();
  document.querySelector<HTMLButtonElement>('[data-testid="harness-option-codex"]')!.click();
  await flushPromises();
  expect(store.getQuestionDraft('b-root').target?.harnessId).toBe('codex');
  expect(mock.state.settings.last_root_harness_id).toBe('codex');
  const choice = store.getQuestionDraft(id).target;
  await input.trigger('compositionstart');
  await input.setValue('ni');
  await input.setValue('');
  await input.setValue('你');
  await input.trigger('compositionend');
  await store.flushQuestionDraftSync(id);
  expect(store.getQuestionDraft(id).target).toEqual(choice);

  await input.setValue('  ');
  await store.flushQuestionDraftSync(id);
  await store.loadBranchDrafts(id, true);
  expect((await mock.api.getDraft(store.getQuestionDraft(id).draftId!)).harness_id).toBe('codex');
  expect(store.getQuestionDraft(id).target).toEqual(choice);
  await input.setValue('从这里继续');
  expect(store.combo('b-root').harnessId).toBe('opencode');
  expect(submit).not.toHaveBeenCalled();
  await app.get('[data-testid="composer-send-button"]').trigger('click');
  await vi.waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
  await vi.waitFor(() => expect(router.currentRoute.value.params.branchId).not.toBe('b-root'), {
    timeout: 3000,
  });
  await flushPromises();
  expect(app.get('[role="separator"][aria-label*="切换至"]').text()).toContain('Codex');
  expect(app.findAll(question).map((q) => q.text())).toEqual([...before, '从这里继续']);
  expect(store.getDraft('b-root')).toBe('');
});

it('SW-07 自动派生准备失败后保留下一问选择与附件，切回不另建分支', async () => {
  workspace.mock.state.branches[id].harness_id = 'opencode';
  const { mock } = await workspace.open();
  const store = useBranchStore();
  const choice = { harnessId: 'codex', model: 'gpt-6-luna', effort: 'low' };
  store.setDraftTarget(id, choice);
  store.enqueueQuestionFiles(id, [new File(['1'], 'a.txt', { type: 'text/plain' })]);
  await vi.waitFor(() => expect(store.getQuestionDraft(id).uploads[0]?.state).toBe('ready'));
  store.setDraft(id, '[超限]');
  const count = Object.keys(mock.state.branches).length;
  await store.submitQuestion(id);
  await flushPromises();
  const draft = store.getQuestionDraft(id);
  expect(draft.target).toEqual(choice);
  expect(draft.question).toBe('[超限]');
  expect(draft.uploads[0].state).toBe('ready');
  expect(Object.keys(mock.state.branches)).toHaveLength(count);
  store.setDraftTarget(id);
  await store.flushQuestionDraftSync(id);
  expect((await mock.api.getDraft(draft.draftId!)).harness_id).toBeNull();
});

it('SW-09 直达连续切换的分支只显示截止版本，继承区不计入本地轮数', async () => {
  const { branches, anchors } = workspace.mock.state;
  const child = branches['b-tco'],
    leaf = branches['b-stack'];
  branches[id].harness_id = 'codex';
  child.harness_id = 'opencode';
  leaf.harness_id = 'codex';
  for (const branch of [child, leaf]) {
    branch.origin = 'harness_switch';
    const key = branch.source_anchor_id!;
    const {
      id: anchorId,
      message_version_id,
      child_branch_id,
      child_branch_title,
      created_at,
    } = anchors[key]!;
    anchors[key] = {
      id: anchorId,
      kind: 'answer',
      message_version_id,
      child_branch_id,
      child_branch_title,
      created_at,
    };
  }
  const { app } = await workspace.open('/trees/tree-recursion/branches/b-stack');
  await vi.waitFor(() =>
    expect(app.findAll('[role="separator"][aria-label*="切换至"]')).toHaveLength(2),
  );
  const questions = app.findAll(question).map((q) => q.text());
  expect(questions).toEqual([
    branches[id].turns[0].question_text,
    child.turns[0].question_text,
    ...leaf.turns.map((t) => t.question_text),
  ]);
  expect(useBranchStore().branchesById[leaf.id]?.total_turns).toBe(leaf.turns.length);
});

it('SW-08 自动分支回执丢失后按键核实，用户已切走时不跳回', async () => {
  workspace.mock.state.branches[id].harness_id = 'opencode';
  const { mock, router } = await workspace.open();
  const store = useBranchStore();
  const create = mock.api.createChildBranch;
  const sent = deferred<void>();
  const submit = vi.spyOn(mock.api, 'createChildBranch').mockImplementation(async (...args) => {
    await create(...args);
    sent.resolve();
    throw new Error('lost');
  });
  const lookup = vi.spyOn(mock.api, 'resolveReceipt');
  store.setDraft(id, 'new branch');
  store.setDraftTarget(id, { harnessId: 'codex', model: 'gpt-6-luna', effort: 'low' });
  const pending = store.submitQuestion(id);
  await sent.promise;
  await router.push('/trees/tree-recursion/branches/b-ast');
  await pending;
  await flushPromises();
  expect(submit).toHaveBeenCalledTimes(1);
  expect(lookup).toHaveBeenCalledWith(id, 'children', submit.mock.calls[0][2], false);
  expect(router.currentRoute.value.params.branchId).toBe('b-ast');
  expect(store.getDraft(id)).toBe('');
  expect(
    Object.values(mock.state.branches).filter((b) => b.origin === 'harness_switch'),
  ).toHaveLength(1);
});
