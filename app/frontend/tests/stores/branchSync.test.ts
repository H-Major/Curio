import { workspacePinia } from '../workspaceAccount';
import { beforeEach, afterEach, expect, it, vi } from 'vitest';
import { setActivePinia } from 'pinia';
import { flushPromises } from '@vue/test-utils';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { ApiError, responseError } from '@/api/errors';
import { RealHttpClient } from '@/api/http';
import { useBranchStore, useProjectStore, useRunStore, useTreeStore } from '@/stores';
import type { BranchSyncResponse, VersionLookupResponse } from '@/types/api';
import { seedTurns, branchId as id } from '../branchSyncFixture';

let mock: MockCurioServer;
function deferred<T>() {
  let resolve!: (data: T) => void;
  const promise = new Promise<T>((accept) => {
    resolve = accept;
  });
  return { promise, resolve };
}
beforeEach(async () => {
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false });
  seedTurns(mock, 100, 90);
  setTransportForTest(mock);
  await useProjectStore().refresh();
});
afterEach(() => {
  useRunStore().disposeWs();
  useBranchStore().resetAll();
  useProjectStore().dispose();
  mock.clearAllTimers();
  setTransportForTest(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it('does not re-read bodies for subscription, and only checks activity in the background', async () => {
  const store = useBranchStore(),
    runs = useRunStore();
  const sync = vi.spyOn(mock.api, 'syncBranch');
  const activity = vi.spyOn(mock.api, 'getBranchActivity');
  const full = vi.spyOn(mock.api, 'getBranch');
  await store.loadBranch(id);
  const initial = await sync.mock.results[0].value;
  runs.syncSubscriptions([id, 'b-tco']);
  await runs.syncVisibleBranches();
  expect(sync).toHaveBeenCalledTimes(2);
  expect(sync).toHaveBeenLastCalledWith(id, { mode: 'tail' }, initial.token);
  expect((await sync.mock.results[1].value).kind).toBe('same');
  expect(activity).toHaveBeenCalledWith('b-tco');
  expect(full).not.toHaveBeenCalled();
  expect(store.branchesById['b-tco']).toBeUndefined();
  expect(runs.syncFailures).toEqual({});
  expect(store.getOrProjectPreview(id)).toBeNull();
  await store.openVersionView('q5', undefined, { branchId: id });
  expect(store.reading[id]).toBe('q5');
  expect(store.getOrProjectPreview(id)?.first_turn?.question.text).toBe('提问【1】');
});

it('uses only the preview endpoint when locally loaded ends predate a tree change', async () => {
  const store = useBranchStore();
  const trees = useTreeStore();
  const detail = await store.loadBranch(id);
  await trees.loadTree(detail.tree_id);
  await store.openVersionView('q5');
  expect(store.getOrProjectPreview(id)?.latest_turn?.question.text).toBe('提问【100】');
  mock.state.trees[detail.tree_id].summary.revision++;
  seedTurns(mock, 101, 90);
  await trees.loadTree(detail.tree_id, true);
  expect(store.getOrProjectPreview(id)).toBeNull();
  const full = vi.spyOn(mock.api, 'getBranch');
  const preview = vi.spyOn(mock.api, 'getBranchPreview');
  await store.fetchBranchPreview(id);
  expect(preview).toHaveBeenCalledWith(id, false);
  expect(store.getOrProjectPreview(id)?.latest_turn?.question.text).toBe('提问【101】');
  expect(store.branchesById[id].total_turns).toBe(100);
  expect(full).not.toHaveBeenCalled();
});

it('serializes page and post-write reads, preserves a newer preference overlay and rebuilds once', async () => {
  const store = useBranchStore();
  await store.loadBranch(id);
  const api = mock.api.syncBranch;
  const gate = deferred<BranchSyncResponse>();
  const spy = vi.spyOn(mock.api, 'syncBranch').mockReturnValueOnce(gate.promise);
  const page = store.loadPage(id, 'before', 'q81');
  const duplicate = store.loadPage(id, 'before', 'q81');
  const refresh = store.refreshBranchIfLoaded(id);
  await flushPromises();
  expect(spy).toHaveBeenCalledTimes(1);
  const earlier = await api(...spy.mock.calls[0]);
  const current = store.branchesById[id];
  current.next_model = 'updated';
  current.preference_revision = 99;
  mock.state.branches[id].title = '来自新核对';
  gate.resolve(earlier);
  await Promise.all([page, duplicate, refresh]);
  expect(spy).toHaveBeenCalledTimes(2);
  expect(spy.mock.calls[1][2]).toBe(earlier.token);
  expect(store.branchesById[id]).toMatchObject({
    title: '来自新核对',
    next_model: 'updated',
    total_turns: 100,
  });
  expect(store.branchesById[id].turns).toHaveLength(40);
  spy.mockImplementationOnce(async (...args) => ({ ...(await api(...args)), base: 'mismatch' }));
  await store.loadBranch(id);
  expect(spy).toHaveBeenCalledTimes(4);
  expect(spy.mock.calls[3][2]).toBeUndefined();
  const prior = store.branchesById[id];
  spy.mockImplementation(async (...args) => ({ ...(await api(...args)), library_id: 'wrong' }));
  await expect(store.loadBranch(id)).rejects.toThrow(/不完整/);
  expect(spy).toHaveBeenCalledTimes(6);
  expect(store.branchesById[id]).toBe(prior);
});

it('retries a stalled incremental subscription without accepting its late snapshot', async () => {
  const runs = useRunStore(),
    store = useBranchStore();
  await store.loadBranch(id);
  runs.syncSubscriptions([id]);
  await runs.syncVisibleBranches();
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

it('automatically calibrates subscriptions after a transient directory failure on reconnect', async () => {
  const runs = useRunStore();
  const store = useBranchStore();
  await store.loadBranch(id);
  runs.initWs();
  await flushPromises();
  const sync = vi.spyOn(mock.api, 'syncBranch');
  vi.spyOn(mock.api, 'listProjects').mockRejectedValueOnce(responseError(0));
  vi.useFakeTimers();
  mock.simulateDisconnectAndReconnect(50);
  await vi.advanceTimersByTimeAsync(50);
  expect(runs.syncingBranches.has(id)).toBe(true);
  expect(sync).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(400);
  expect(sync).toHaveBeenCalledTimes(1);
  expect(runs.syncingBranches.has(id)).toBe(false);
  expect(runs.syncFailures[id]).toBeUndefined();
});

it('does not wait on stalled reads during retry, ignores outdated replies and clears a revoked view', async () => {
  const store = useBranchStore();
  const full = vi.spyOn(mock.api, 'getBranch');
  const original = await mock.api.syncBranch(id, { mode: 'tail' });
  const gate = deferred<BranchSyncResponse>();
  const sync = vi.spyOn(mock.api, 'syncBranch').mockReturnValueOnce(gate.promise);
  const earlier = store.loadBranch(id);
  await flushPromises();
  mock.state.branches[id].title = '最新';
  await store.loadBranch(id, { fresh: true });
  gate.resolve(original);
  await expect(earlier).rejects.toMatchObject({ name: 'AbortError' });
  expect(store.branchesById[id].title).toBe('最新');
  const stalled = deferred<BranchSyncResponse>();
  sync.mockReturnValueOnce(stalled.promise);
  const page = store.loadPage(id, 'before', 'q81');
  await flushPromises();
  store.removeDeletedBranches([id]);
  stalled.resolve(original);
  await expect(page).rejects.toMatchObject({ name: 'AbortError' });
  expect(sync).toHaveBeenCalledTimes(3);
  expect(store.branchesById[id]).toBeUndefined();
  await store.loadBranch(id);
  sync.mockRejectedValueOnce(
    new ApiError(403, { code: 'PERMISSION_DENIED', message: '失权', retryable: false }),
  );
  await expect(store.loadPage(id, 'before', 'q81')).rejects.toMatchObject({ status: 403 });
  expect(store.branchesById[id]).toBeUndefined();
  expect(full).not.toHaveBeenCalled();
});

it('keeps the last confirmed view through failure, rapid selection, cache loss and removal', async () => {
  const store = useBranchStore();
  await store.loadBranch(id);
  const old = await mock.api.getVersion('answer-90-4');
  const gate = deferred<VersionLookupResponse>();
  const spy = vi.spyOn(mock.api, 'getVersion').mockReturnValueOnce(gate.promise);
  const first = store.openVersionView('answer-90-4');
  expect(store.versionBusy(id)).toBe(true);
  await store.openVersionView('answer-90-3');
  gate.resolve(old);
  await first;
  expect(store.currentHistoricalView?.version.id).toBe('answer-90-3');
  spy.mockRejectedValueOnce(new Error('网络不可用'));
  await expect(store.openVersionView('answer-90-2')).rejects.toThrow(/网络/);
  expect(store.versionRequests[id].failed).toBe(true);
  expect(store.currentHistoricalView?.version.id).toBe('answer-90-3');
  await store.openVersionView('answer-90-5');
  expect(store.isViewingHistorical).toBe(false);
  await store.openVersionView('answer-90-3');
  expect(spy).toHaveBeenCalledTimes(3);
  store.exitHistoricalView();
  mock.syncIndex.clear();
  await store.loadBranch(id);
  await store.openVersionView('answer-90-3');
  expect(spy).toHaveBeenCalledTimes(4);
  const late = deferred<VersionLookupResponse>();
  spy.mockReturnValueOnce(late.promise);
  const read = store.openVersionView('answer-90-4');
  store.removeDeletedBranches([id]);
  late.resolve(old);
  await read;
  expect(store.currentHistoricalView).toBeNull();
  expect(store.versionRequests[id]).toBeUndefined();
});

it('restores a displaced reading point after expiry, never opening an old path on refresh', async () => {
  const store = useBranchStore();
  await store.loadBranch(id);
  store.reading[id] = 'q81';
  const sync = vi.spyOn(mock.api, 'syncBranch');
  const version = vi.spyOn(mock.api, 'getVersion');
  seedTurns(mock, 101, 90);
  mock.syncIndex.clear();
  await store.loadBranch(id);
  expect(sync.mock.calls.map((call) => call[1])).toEqual([
    { mode: 'tail' },
    { mode: 'locate', at: 'q81' },
  ]);
  expect(store.reading[id]).toBe('q81');
  expect(store.branchesById[id].turns[0].position).toBe(81);
  sync.mockClear();
  mock.syncIndex.clear();
  await store.loadBranch(id);
  expect(sync.mock.calls.map((call) => call[1])).toEqual([{ mode: 'locate', at: 'q81' }]);
  seedTurns(mock, 5);
  await store.loadBranch(id);
  expect(store.reading[id]).toBeUndefined();
  expect(store.branchesById[id].total_turns).toBe(5);
  expect(version).not.toHaveBeenCalled();
});

it('rechecks a visible historical path when the comparison marker expires', async () => {
  const store = useBranchStore();
  await store.loadBranch(id);
  const version = vi.spyOn(mock.api, 'getVersion');
  await store.openVersionView('answer-90-2');
  mock.state.versions['answer-90-2'].raw_text = '更新后的历史内容';
  mock.syncIndex.clear();
  await store.loadBranch(id);
  await flushPromises();
  expect(version).toHaveBeenCalledTimes(2);
  expect(store.currentHistoricalView?.version.raw_text).toBe('更新后的历史内容');
});

it('locates archived question and answer sources with their own read-only context', async () => {
  const store = useBranchStore();
  const source = await mock.api.getBranch(id);
  mock.state.historical_subsequent['answer-90-4'] = source.turns.slice(90).map((t) => ({
    question_message_id: t.question_message_id,
    question_text: t.question_text,
    question_files: t.question_files,
    question_created_at: t.question_created_at,
    answer_version: t.answer_versions[0],
  }));
  mock.state.branches[id].turns.length = 90;
  await store.loadBranch(id);
  await store.openVersionView('q91');
  expect(store.currentHistoricalView?.version).toMatchObject({ id: 'q91', role: 'user' });
  expect(store.currentHistoricalView?.subsequent_turns).toHaveLength(9);
  await store.openVersionView('answer-92-1');
  expect(store.currentHistoricalView?.question_files?.question_version_id).toBe('q92');
  expect(store.currentHistoricalView?.subsequent_turns).toHaveLength(8);
  store.exitHistoricalView();
  expect(store.currentBranch?.total_turns).toBe(90);
});

it('uses the legacy route only on an accepted capability change and forgets the old token', async () => {
  const store = useBranchStore(),
    projects = useProjectStore();
  const sync = vi.spyOn(mock.api, 'syncBranch'),
    full = vi.spyOn(mock.api, 'getBranch');
  await store.loadBranch(id);
  mock.branchSync = false;
  await projects.refresh('archived');
  expect(projects.branchSync).toBe(true);
  await projects.refresh();
  await store.loadBranch(id);
  expect(full).toHaveBeenCalledTimes(1);
  expect(store.branchesById[id].turns).toHaveLength(100);
  mock.branchSync = true;
  await projects.refresh();
  await store.loadBranch(id);
  expect(sync.mock.calls.at(-1)?.[2]).toBeUndefined();
  expect(store.branchesById[id].turns).toHaveLength(20);
});

it('reads the capability and sends the library and marker only in headers, without preview fallback', async () => {
  const client = new RealHttpClient('/api/v1');
  const get = vi.spyOn(client['http'], 'get');
  get.mockResolvedValueOnce({ data: {}, headers: { 'x-curio-branch-sync': '1' } });
  expect((await client.listProjects()).branchSync).toBe(true);
  client.setLibrary('library');
  get.mockResolvedValueOnce({ data: {} });
  await client.syncBranch(id, { mode: 'before', at: 'q81' }, 'marker');
  expect(get).toHaveBeenLastCalledWith('/branches/b-root/sync', {
    params: { mode: 'before', at: 'q81' },
    headers: { 'X-Branch-Base': 'marker' },
  });
  expect(client['http'].defaults.headers.common['X-Library-Id']).toBe('library');
  get.mockRejectedValueOnce({
    isAxiosError: true,
    response: { status: 404, data: { code: 'NOT_FOUND', retryable: false } },
  });
  await expect(client.getBranchPreview(id, false)).rejects.toThrow();
  expect(get).toHaveBeenCalledTimes(3);
});
