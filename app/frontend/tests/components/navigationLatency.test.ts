import { effectScope, nextTick, ref } from 'vue';
import { flushPromises } from '@vue/test-utils';
import { expect, it, vi } from 'vitest';
import { useWaitPhase } from '@/composables/useWaitPhase';
import { useBranchStore, useProjectStore, useRunStore, useTreeStore } from '@/stores';
import type { BranchDetail, TreeDetail, UsageSnapshot } from '@/types/api';
import { deferred, workspaceFixture } from '../workspaceFixture';

// These timing controls intentionally intercept the legacy getBranch transport.
const workspace = workspaceFixture(false);
it('LAT-01 derives all deadlines from a single start, and cancels on replacement and disposal', () => {
  vi.useFakeTimers();
  const scope = effectScope();
  const start = ref<number>();
  const phase = scope.run(() => useWaitPhase(() => start.value))!;
  expect(phase.value).toBe('idle');
  start.value = performance.now();
  for (const [ms, name] of [
    [179, 'immediate'],
    [1, 'outline'],
    [1019, 'outline'],
    [1, 'slow'],
    [6799, 'slow'],
    [1, 'long'],
  ] as const) {
    vi.advanceTimersByTime(ms);
    expect(phase.value).toBe(name);
  }
  start.value = performance.now();
  vi.advanceTimersByTime(100);
  start.value = performance.now();
  vi.advanceTimersByTime(80);
  expect(phase.value).toBe('immediate');
  start.value = undefined;
  expect(phase.value).toBe('idle');
  start.value = performance.now();
  scope.stop();
  expect(vi.getTimerCount()).toBe(0);
});

it('LAT-02 shows only the intended target and ignores an out of order failure', async () => {
  const { mock, app, router } = await workspace.open();
  vi.useFakeTimers();
  const wait = deferred<TreeDetail>();
  const getTree = vi.spyOn(mock.api, 'getTree').mockReturnValueOnce(wait.promise);
  const directory = vi.spyOn(mock.api, 'listProjects');
  const list = vi.spyOn(mock.api, 'listTrees');
  await app.get('#branch-row-b-raft-root').trigger('click');
  await flushPromises();
  expect(getTree).toHaveBeenCalledTimes(1);
  expect(directory).toHaveBeenCalledTimes(1);
  expect(list).toHaveBeenCalledTimes(1);
  const target = app.get('#branch-row-b-raft-root');
  expect(target.find('button[aria-busy="true"]').exists()).toBe(true);
  expect(target.find('[aria-label="正在打开"]').exists()).toBe(false);
  expect(app.get('section[data-branch-id="b-root"]').attributes('inert')).toBeDefined();
  const opening = app.get('[data-testid="opening-feedback"]');
  expect(opening.text()).toBe('');
  expect(opening.find('[class*="animate-spin"]').exists()).toBe(false);
  await vi.advanceTimersByTimeAsync(1200);
  expect(opening.find('[aria-busy="true"] [aria-hidden="true"]').exists()).toBe(true);
  expect(opening.text()).toBe('');
  await router.push('/trees/tree-recursion/branches/b-tco');
  wait.reject(new Error('过期错误'));
  await flushPromises();
  expect(useTreeStore().currentTreeId).toBe('tree-recursion');
  expect(useBranchStore().currentBranchId).toBe('b-tco');
  expect(app.text()).not.toContain('过期错误');
  expect(app.find('[data-testid="opening-feedback"]').exists()).toBe(false);
});

it('LAT-02 a later branch read owns both loading and error state', async () => {
  const store = useBranchStore();
  const mock = workspace.mock;
  const early = deferred<BranchDetail>();
  const late = deferred<BranchDetail>();
  const api = vi
    .spyOn(mock.api, 'getBranch')
    .mockReturnValueOnce(early.promise)
    .mockReturnValueOnce(late.promise);
  const a = store.loadBranch('b-root');
  const b = store.loadBranch('b-root');
  expect(api).toHaveBeenCalledTimes(1);
  const c = store.loadBranch('b-root', { fresh: true });
  early.reject(new Error('已过时'));
  await Promise.allSettled([a, b]);
  expect(store.loadingByBranch['b-root']).toBe(true);
  expect(store.loadErrors['b-root']).toBeUndefined();
  late.reject(new Error('应重试'));
  await expect(c).rejects.toThrow('应重试');
  expect(store.loadErrors['b-root']).toBe('应重试');
  expect(store.loadingByBranch['b-root']).toBeUndefined();
});

it('LAT-02 offers retry only after a failed branch read', async () => {
  const { app, mock, router } = await workspace.open();
  vi.useFakeTimers();
  const delayed = deferred<BranchDetail>();
  const get = vi.spyOn(mock.api, 'getBranch').mockReturnValueOnce(delayed.promise);
  await router.push('/trees/tree-recursion/branches/b-tco');
  await flushPromises();
  await vi.advanceTimersByTimeAsync(8000);
  expect(app.find('[data-testid="opening-feedback"] button').exists()).toBe(false);
  expect(get).toHaveBeenCalledTimes(1);
  delayed.reject(new Error('读取失败'));
  await flushPromises();
  await app.get('[data-testid="opening-feedback"] button').trigger('click');
  await flushPromises();
  expect(app.find('[data-testid="opening-feedback"]').exists()).toBe(false);
  expect(useBranchStore().branchesById['b-tco']).toBeDefined();
});

it('LAT-06 ignores stale subscriptions, releases the conversation before quota and retries a failed snapshot', async () => {
  const mock = workspace.mock;
  const runs = useRunStore();
  const store = useBranchStore();
  const detail = await store.loadBranch('b-root');
  runs.setBranchRefreshHook((id, request) => store.refreshBranchIfLoaded(id, request));
  const old = deferred<BranchDetail>();
  const quota = deferred<UsageSnapshot>();
  const get = vi.spyOn(mock.api, 'getBranch').mockReturnValueOnce(old.promise);
  vi.spyOn(mock.api, 'getBranchUsage').mockReturnValue(quota.promise);
  runs.initWs();
  await flushPromises();
  expect(runs.syncingBranches.has('b-root')).toBe(true);
  runs.syncSubscriptions([]);
  runs.syncSubscriptions(['b-root']);
  await flushPromises();
  expect(get).toHaveBeenCalledTimes(2);
  expect(runs.syncingBranches.size).toBe(0);
  old.resolve({ ...detail, title: '已过时' });
  await flushPromises();
  expect(store.branchesById['b-root'].title).not.toBe('已过时');
  get.mockRejectedValueOnce(new Error('分支需要重试'));
  await runs.syncVisibleBranches();
  expect(runs.syncFailures['b-root']).toBe('分支需要重试');
  await runs.retrySync('b-root');
  expect(runs.syncFailures['b-root']).toBeUndefined();
});

it('LAT-06 removes drafts, settings and cached conversations before a late directory response', async () => {
  const { app, mock } = await workspace.open();
  const projects = useProjectStore(),
    store = useBranchStore();
  const original = mock.api.listProjects;
  const gate = deferred<void>();
  vi.spyOn(mock.api, 'listProjects').mockImplementationOnce(async (...args) => {
    const result = await original(...args);
    await gate.promise;
    return result;
  });
  const inflight = projects.refresh();
  await app.get('textarea').setValue('只在原库显示');
  const account = app.get('[data-testid="sidebar-settings-section"]');
  await account.get('button').trigger('click');
  await flushPromises();
  window.dispatchEvent(new Event('curio:access-denied'));
  await flushPromises();
  gate.resolve();
  await expect(inflight).rejects.toThrow('访问已失效');
  expect(app.find('[data-testid="opening-feedback"]').exists()).toBe(false);
  expect(app.find('textarea').exists()).toBe(false);
  expect(app.find('[data-testid="sidebar-settings-section"]').exists()).toBe(false);
  expect(store.branchesById).toEqual({});
  expect(store.questionDraftsByBranch).toEqual({});
  expect(projects.projects).toEqual([]);
  expect(useRunStore().runsById).toEqual({});
});

it('LAT-06 clears unbound text and prevents delayed creation from returning after library change', async () => {
  const { app, mock } = await workspace.open();
  const store = useBranchStore();
  const gate = deferred<void>();
  const command = mock.api.catalog;
  vi.spyOn(mock.api, 'catalog').mockImplementationOnce(async (...args) => {
    await gate.promise;
    return command(...args);
  });
  // Native clicks let Vue timestamp the event on receipt even if the system
  // clock steps backwards between rendering and clicking.
  app.get<HTMLButtonElement>('[aria-label$="中新建会话"]').element.click();
  await nextTick();
  expect(mock.api.catalog).toHaveBeenCalledTimes(1);
  await app.get('[data-testid="pending-session"] textarea').setValue('暂存文字');
  expect(store.activeSession?.text).toBe('暂存文字');
  window.dispatchEvent(new Event('curio:library-changed'));
  await flushPromises();
  expect(app.find('[data-testid="opening-feedback"]').exists()).toBe(false);
  expect(app.find('textarea').exists()).toBe(false);
  gate.resolve();
  await flushPromises();
  expect(store.sessions).toEqual({});
  expect(store.branchesById).toEqual({});
  expect(useTreeStore().summaries).toEqual({});
  expect(useProjectStore().libraryId).toBe('');
});

it('LAT-10 offers recovery only after a failed foreground sync', async () => {
  const { app, mock } = await workspace.open();
  const stall = deferred<BranchDetail>();
  const get = vi.spyOn(mock.api, 'getBranch').mockReturnValueOnce(stall.promise);
  vi.useFakeTimers();
  document.dispatchEvent(new Event('visibilitychange'));
  await vi.advanceTimersByTimeAsync(1200);
  expect(app.text()).not.toContain('正在同步');
  await vi.advanceTimersByTimeAsync(6900);
  const retry = '[aria-label="同步失败，重新同步"]';
  expect(app.find(retry).exists()).toBe(false);
  expect(get).toHaveBeenCalledTimes(1);
  stall.reject(new Error('旧读取失效'));
  await flushPromises();
  await app.get(retry).trigger('click');
  await flushPromises();
  expect(get).toHaveBeenCalledTimes(2);
  expect(useRunStore().syncFailures).toEqual({});
  expect(app.text()).not.toContain('旧读取失效');
});

it('LAT-10 merges foreground notifications, keeping the original DOM and focus', async () => {
  const { app, mock } = await workspace.open();
  const input = app.get('textarea').element;
  input.focus();
  const get = vi.spyOn(mock.api, 'getBranch');
  const projects = vi.spyOn(mock.api, 'listProjects');
  vi.useFakeTimers();
  document.dispatchEvent(new Event('visibilitychange'));
  document.dispatchEvent(new Event('visibilitychange'));
  window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }));
  await vi.advanceTimersByTimeAsync(40);
  await flushPromises();
  expect(projects).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledTimes(1);
  expect(app.get('textarea').element).toBe(input);
  expect(document.activeElement).toBe(input);
  window.dispatchEvent(new Event('curio:access-denied'));
  await flushPromises();
  expect(app.find('textarea').exists()).toBe(false);
  expect(app.find('[data-testid="opening-feedback"]').exists()).toBe(false);
});
