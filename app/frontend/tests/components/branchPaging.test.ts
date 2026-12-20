import { flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { useBranchStore, useRunStore } from '@/stores';
import type { BranchSyncResponse, VersionLookupResponse } from '@/types/api';
import { branchId as id, seedTurns } from '../branchSyncFixture';
import { deferred, workspaceFixture } from '../workspaceFixture';

const workspace = workspaceFixture(true);
const question = '[data-testid="question-bubble"]';
const scroll = '[data-message-scroll]';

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
  await pane.trigger('touchstart', { touches: [{ clientY: 100 }] });
  await pane.trigger('touchmove', { touches: [{ clientY: 180 }] });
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
  expect(app.get(scroll).text()).toContain('旧版加载失败');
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
    .find((b) => b.text() === '返回当前路径')!
    .trigger('click');
  await flushPromises();
  expect((app.get('textarea').element as HTMLTextAreaElement).value).toBe('返回后续写');
  expect(app.get(scroll).text()).toContain('v5 / 5');
  expect(lookup.mock.calls.every((call) => call[0] !== 'answer-5-5')).toBe(true);
});

it('retries a stalled incremental subscription without accepting its late snapshot', async () => {
  const { mock } = await workspace.open();
  const runs = useRunStore(),
    store = useBranchStore();
  const original = await mock.api.syncBranch(id, { mode: 'tail' });
  const wait = deferred<BranchSyncResponse>();
  vi.spyOn(mock.api, 'syncBranch').mockReturnValueOnce(wait.promise);
  const first = runs.syncVisibleBranches();
  await flushPromises();
  expect(runs.syncingBranches.has(id)).toBe(true);
  mock.state.branches[id].title = '重试后的新标题';
  await runs.retrySync(id);
  wait.resolve(original);
  await first;
  expect(store.branchesById[id].title).toBe('重试后的新标题');
  expect(runs.syncingBranches.has(id)).toBe(false);
  expect(runs.syncFailures[id]).toBeUndefined();
});
