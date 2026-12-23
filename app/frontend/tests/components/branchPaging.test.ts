import { flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { useBranchStore } from '@/stores';
import type { VersionLookupResponse } from '@/types/api';
import { branchId as id, seedTurns } from '../branchSyncFixture';
import { deferred, workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture(true);
const question = '[data-testid="question-bubble"]';
const scroll = '[data-message-scroll]';

it('LAT-14 opens a verified deep link without waiting for sibling rows', async () => {
  const gate = deferred<void>();
  const { api } = workspace.mock;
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
