import { DOMWrapper, flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { useBranchStore, useRunStore } from '@/stores';
import { deferred, workspaceFixture } from '../workspaceFixture';
import type { BranchDetail, SubmitQuestionAccepted } from '@/types/api';

// These timing controls intentionally intercept the legacy getBranch transport.
const workspace = workspaceFixture(false);
const id = 'b-root';
const send = '[data-testid="composer-send-button"]';
const stop = '[data-testid="composer-stop-button"]';
const question = '[data-testid="question-bubble"]';

it('LAT-04 paints before the draft round trip and restores a rejected question', async () => {
  const { app, mock } = await workspace.open();
  const gate = deferred<void>();
  const create = mock.api.createBranchDraft;
  vi.spyOn(mock.api, 'createBranchDraft').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return create(...args);
  });
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const field = app.get('textarea');
  const count = app.findAll(question).length;
  await field.setValue('[超限] 回退测试');
  await app.get(send).trigger('click');
  await field.trigger('keydown', { key: 'Enter' });
  expect(app.findAll(question)).toHaveLength(count + 1);
  expect(app.get('[data-pending]').text()).toBe('[超限] 回退测试');
  expect(app.get(send).attributes('aria-busy')).toBe('true');
  expect(app.get(send).findAll('.curio-status-pulse')).toHaveLength(3);
  expect(field.element.value).toBe('');
  expect(field.element.readOnly).toBe(true);
  expect(submit).not.toHaveBeenCalled();
  gate.resolve();
  await flushPromises();
  expect(submit).toHaveBeenCalledTimes(1);
  expect(app.findAll(question)).toHaveLength(count);
  expect(field.element.value).toBe('[超限] 回退测试');
  expect(field.element.readOnly).toBe(false);
  expect(app.get(send).attributes('aria-busy')).toBe('false');
});

it('LAT-04 accepts real-time history before the receipt without duplicating or assuming ownership', async () => {
  const { app, mock } = await workspace.open();
  const store = useBranchStore();
  const processing = deferred<void>();
  const receipt = deferred<SubmitQuestionAccepted>();
  const actual = mock.api.submitQuestion;
  let accepted!: SubmitQuestionAccepted;
  vi.spyOn(mock.api, 'submitQuestion').mockImplementationOnce(async (...args) => {
    await processing.promise;
    accepted = await actual(...args);
    return receipt.promise;
  });
  const count = app.findAll(question).length;
  await app.get('textarea').setValue('实时先到');
  await app.get(send).trigger('click');
  await flushPromises();
  expect(mock.api.submitQuestion).toHaveBeenCalledTimes(1);
  store.commands[id].started -= 9_000;
  await flushPromises();
  const composer = app.get('[data-testid="composer-section"]');
  const hasCopy = () => composer.findAll('button').some((button) => button.text() === '复制');
  expect(hasCopy()).toBe(false);
  processing.resolve();
  await flushPromises();
  await store.refreshBranchIfLoaded(id);
  await flushPromises();
  expect(hasCopy()).toBe(true);
  expect(app.findAll(question)).toHaveLength(count + 1);
  expect(store.getDraft(id)).toBe('实时先到');
  expect(app.get('textarea').element.readOnly).toBe(true);
  receipt.resolve(accepted);
  await flushPromises();
  expect(app.findAll(question)).toHaveLength(count + 1);
  expect(store.getDraft(id)).toBe('');
  expect(store.commands[id]).toBeUndefined();
});

it('LAT-04 only retries reads after acceptance, with an independent next draft', async () => {
  const { app, mock } = await workspace.open();
  const runs = useRunStore();
  runs.disposeWs();
  const store = useBranchStore();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const get = vi.spyOn(mock.api, 'getBranch').mockRejectedValueOnce(new Error('读取失败'));
  const task = vi.spyOn(mock.api, 'getRun');
  await app.get('textarea').setValue('已受理');
  await app.get(send).trigger('click');
  await flushPromises();
  expect(store.commands[id].stage).toBe('syncFailed');
  expect(app.text()).toContain('刷新回答失败');
  expect(app.findAll(question).at(-1)!.text()).toBe('已受理');
  await app.get('textarea').setValue('下一问');
  await app
    .findAll('button')
    .find((b) => b.text() === '重试')!
    .trigger('click');
  await flushPromises();
  expect(get).toHaveBeenCalledTimes(2);
  expect(task).toHaveBeenCalledTimes(1);
  expect(submit).toHaveBeenCalledTimes(1);
  expect(store.commands[id]).toBeUndefined();
  expect(store.getDraft(id)).toBe('下一问');
});

it('LAT-04 lets a newer subscription snapshot complete an accepted command', async () => {
  const { app, mock } = await workspace.open();
  const store = useBranchStore();
  const runs = useRunStore();
  runs.disposeWs();
  const original = mock.api.getBranch;
  const earlier = deferred<BranchDetail>();
  const newer = deferred<BranchDetail>();
  vi.spyOn(mock.api, 'getBranch').mockReturnValueOnce(earlier.promise);
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  await app.get('textarea').setValue('重叠快照');
  await app.get(send).trigger('click');
  await flushPromises();
  expect(store.commands[id]?.stage).toBe('accepted');
  const latest = store.refreshBranchIfLoaded(id, newer.promise);
  earlier.resolve(await original(id));
  await flushPromises();
  expect(app.text()).not.toContain('刷新回答失败');
  newer.resolve(await original(id));
  await latest;
  await flushPromises();
  expect(store.commands[id]).toBeUndefined();
  expect(submit).toHaveBeenCalledTimes(1);
  expect(app.findAll(question).at(-1)!.text()).toBe('重叠快照');
});

it('LAT-04 checks a dropped receipt before user-directed replay with identical key and body', async () => {
  const { app, mock } = await workspace.open();
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const count = app.findAll(question).length;
  mock.dropNextSubmitResponseAfterAccept();
  await app.get('textarea').setValue('只发一轮');
  await app.get(send).trigger('click');
  await flushPromises();
  const button = (text: string) => app.findAll('button').find((b) => b.text() === text);
  expect(app.text()).toContain('不确定是否已发送成功');
  expect(button('重新发送')).toBeUndefined();
  await button('重新查询')!.trigger('click');
  await flushPromises();
  expect(submit).toHaveBeenCalledTimes(1);
  await button('重新发送')!.trigger('click');
  await flushPromises();
  expect(submit.mock.calls[1]).toEqual(submit.mock.calls[0]);
  expect(app.findAll(question)).toHaveLength(count + 1);
  expect(mock.state.branches[id].turns).toHaveLength(count + 1);
});

it('LAT-09 can stop from the receipt before either snapshot arrives, and recovers a lost cancel', async () => {
  const { app, mock } = await workspace.open();
  const runs = useRunStore();
  runs.disposeWs();
  const detail = deferred<BranchDetail>();
  const hold = deferred<void>();
  const read = mock.api.getRun;
  const cancel = mock.api.cancelRun;
  vi.spyOn(mock.api, 'getBranch').mockReturnValueOnce(detail.promise);
  vi.spyOn(mock.api, 'getRun').mockImplementationOnce(async (...args) => {
    await hold.promise;
    return read(...args);
  });
  const stopRequest = vi.spyOn(mock.api, 'cancelRun').mockImplementationOnce(async (...args) => {
    await cancel(...args);
    throw new Error('回执丢失');
  });
  await app.get('textarea').setValue('立即停止');
  await app.get(send).trigger('click');
  await flushPromises();
  const runId = useBranchStore().commands[id].receipt!.run_id;
  expect(runs.runsById[runId]).toBeUndefined();
  await app.get('textarea').setValue('预写');
  await Promise.all([app.get(stop).trigger('click'), app.get(stop).trigger('click')]);
  await flushPromises();
  expect(stopRequest.mock.calls).toEqual([[runId, { displayed_seq: 0 }]]);
  expect(runs.runsById[runId].visible_status).toBe('cancelled');
  detail.resolve(await mock.api.getBranch(id));
  hold.resolve();
  await flushPromises();
  expect(app.get('textarea').element.value).toBe('预写');
});

it('LAT-09 guards repeated regeneration, retaining the old answer and blocking other submits', async () => {
  const { app, mock } = await workspace.open();
  const gate = deferred<void>();
  const regen = mock.api.regenerateMessage;
  const action = vi.spyOn(mock.api, 'regenerateMessage').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return regen(...args);
  });
  const submit = vi.spyOn(mock.api, 'submitQuestion');
  const more = app.findAll('[data-testid="answer-actions"] [aria-label="更多操作"]').at(-1)!;
  const field = app.get('textarea');
  await field.setValue('保留下一稿');
  await more.trigger('click');
  await flushPromises();
  const menu = new DOMWrapper(document.body).get('[role="dialog"][aria-label="更多操作"]');
  await menu.get('[aria-label="重新回答"]').trigger('click');
  expect(action).not.toHaveBeenCalled();
  await menu.get('[data-testid="model-option-gpt-6-luna"]').trigger('click');
  expect(action).not.toHaveBeenCalled();
  const button = menu.get('[data-testid="confirm-custom-regenerate"]');
  await Promise.all([button.trigger('click'), button.trigger('click')]);
  expect(more.attributes('aria-busy')).toBe('true');
  await field.trigger('keydown', { key: 'Enter' });
  expect(submit).not.toHaveBeenCalled();
  expect(action).toHaveBeenCalledTimes(1);
  gate.resolve();
  await flushPromises();
  expect(field.element.value).toBe('保留下一稿');
});
