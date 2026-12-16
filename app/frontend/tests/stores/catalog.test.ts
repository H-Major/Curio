import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, it, expect, vi } from 'vitest';
import { RealWsClient } from '@/api/ws';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useProjectStore, useTreeStore, useBranchStore } from '@/stores';
import { adjacent, reorder } from '@/engine/catalog';

let mock: MockCurioServer;
beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
  mock = new MockCurioServer({ persist: false });
  setTransportForTest(mock);
});
afterEach(() => {
  useProjectStore().dispose();
  mock.clearAllTimers();
  vi.useRealTimers();
  setTransportForTest(null);
});

it('lists parallel roots without fetching conversations or changing the active tree on a delayed expansion', async () => {
  const tree = useTreeStore(),
    projects = useProjectStore();
  const getBranch = vi.spyOn(mock.api, 'getBranch');
  const getTree = vi.spyOn(mock.api, 'getTree');
  const [a, b] = await tree.fetchTrees();
  expect(tree.trees).toHaveLength(2);
  expect(getTree).not.toHaveBeenCalled();
  expect(getBranch).not.toHaveBeenCalled();
  const delayed = await mock.api.getTree(a.id);
  let release!: () => void;
  getTree.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        release = () => resolve(delayed);
      }),
  );
  tree.toggleExpand(a.root_branch_id);
  const work = tree.loadTree(a.id);
  await tree.loadTree(b.id);
  tree.activate(b.id);
  release();
  await work;
  expect(getTree).toHaveBeenCalledTimes(3);
  expect(tree.currentTreeId).toBe(b.id);
  expect(tree.getDescendantCount(a.root_branch_id)).toBe(a.branch_count - 1);
  tree.toggleExpand('b-tco');
  tree.toggleExpand(a.root_branch_id);
  tree.toggleExpand(b.root_branch_id);
  tree.toggleExpand(a.root_branch_id);
  expect(tree.isExpanded('b-tco')).toBe(false);
  expect(tree.isExpanded(b.root_branch_id)).toBe(true);
  expect(projects.currentId).toBe(a.project_id);
  expect(getBranch).not.toHaveBeenCalled();
});

it('orders only visible siblings and uses a nearby survivor for fallback', () => {
  expect(reorder(['a', 'b', 'c'], 'c', 'a', false)).toEqual(['c', 'a', 'b']);
  expect(reorder(['a', 'b', 'c'], 'a', 'b', true)).toEqual(['b', 'a', 'c']);
  expect(adjacent(['a', 'b', 'c'], 'b', ['a', 'c'])).toBe('c');
  expect(adjacent(['a', 'b'], 'b', ['a'])).toBe('a');
});

it('keeps a moved tree identity, separate project exports and archived state on undo', async () => {
  const tree = useTreeStore(),
    projects = useProjectStore();
  const [a] = await tree.fetchTrees();
  const { target_id: id } = await projects.command({ kind: 'create_project', title: 'Beta' });
  expect((await projects.exportProject(id)).trees).toEqual([]);
  const moved = await projects.command({
    kind: 'move_tree',
    from: a.project_id,
    to: id,
    id: a.id,
    revision: a.revision,
  });
  expect(moved.tree?.root.id).toBe(a.root_branch_id);
  expect((await projects.exportProject(id)).trees.map((t) => t.id)).toEqual([a.id]);
  expect((await projects.exportProject(a.project_id)).trees.map((t) => t.id)).not.toContain(a.id);
  await projects.command({ kind: 'confirm', impact: await projects.impact('archive_project', id) });
  await expect(mock.api.getTree(a.id)).rejects.toMatchObject({ code: 'PROJECT_ARCHIVED' });
  const result = await projects.command({
    kind: 'confirm',
    impact: await projects.impact('delete_project', id),
  });
  expect(projects.operations).toHaveLength(1);
  await projects.undo(result.operation!.id);
  await projects.refreshArchive();
  expect(projects.archived[0].id).toBe(id);
  await projects.command({ kind: 'restore_project', id });
  expect((await projects.list(id))[0].id).toBe(a.id);
});

it('keeps independent undo deadlines through refresh and invalidates stale branch reads', async () => {
  vi.useFakeTimers();
  const tree = useTreeStore(),
    projects = useProjectStore(),
    branches = useBranchStore();
  const [a, b] = await tree.fetchTrees();
  const data = await mock.api.getBranch(b.root_branch_id);
  let finish!: () => void;
  vi.spyOn(mock.api, 'getBranch').mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(data);
      }),
  );
  const work = branches.loadBranch(b.root_branch_id);
  branches.removeDeletedBranches([b.root_branch_id]);
  finish();
  await work;
  expect(branches.branchesById[b.root_branch_id]).toBeUndefined();
  for (const item of [a, b]) {
    await projects.command({
      kind: 'confirm',
      impact: await projects.impact('delete_tree', item.id),
    });
    await vi.advanceTimersByTimeAsync(1500);
  }
  await projects.refresh();
  expect(projects.operations).toHaveLength(2);
  await vi.advanceTimersByTimeAsync(2001);
  expect(projects.operations.map((o) => o.target_id)).toEqual([b.id]);
  await vi.advanceTimersByTimeAsync(1500);
  expect(projects.operations).toHaveLength(0);
});

it('replays a lost creation response against current visibility and blocks archived edits', async () => {
  const projects = useProjectStore();
  await useTreeStore().fetchTrees();
  const { target_id: id } = await projects.command({ kind: 'create_project', title: '新项目' });
  const action = { kind: 'create_tree' as const, body: { project_id: id, title: '测试树' } };
  const conditions = { key: 'retry', library: projects.libraryId, revision: projects.revision };
  const created = await mock.api.catalog(action, conditions);
  await projects.command({ kind: 'confirm', impact: await projects.impact('archive_project', id) });
  const replay = await mock.api.catalog(action, conditions);
  expect(replay).toMatchObject({
    replayed: true,
    target_id: created.target_id,
    tree: null,
    root_branch: null,
  });
  await expect(
    mock.api.renameBranch(created.root_branch!.id, { revision: 1, title: '禁止' }),
  ).rejects.toMatchObject({ code: 'PROJECT_ARCHIVED' });
  await expect(
    projects.command({ kind: 'restore_project', id: projects.currentId }),
  ).rejects.toMatchObject({ code: 'INVALID_PROJECT_STATE' });
});

it('renews the local session before resubscribing and ignores a replaced socket', async () => {
  vi.useFakeTimers();
  const sockets: WebSocket[] = [];
  class Socket {
    send = vi.fn();
    close = vi.fn();
    constructor() {
      sockets.push(this as unknown as WebSocket);
    }
  }
  vi.stubGlobal('WebSocket', Socket);
  let release!: () => void;
  const resume = vi.fn(
    () =>
      new Promise<void>((resolve) => {
        release = resolve;
      }),
  );
  const client = new RealWsClient(resume);
  try {
    client.connect();
    sockets[0].onopen?.(new Event('open'));
    client.subscribe(['x']);
    sockets[0].onclose?.(new CloseEvent('close'));
    await vi.advanceTimersByTimeAsync(600);
    expect(resume).toHaveBeenCalledTimes(1);
    expect(sockets).toHaveLength(1);
    release();
    await vi.advanceTimersByTimeAsync(0);
    sockets[1].onopen?.(new Event('open'));
    expect(sockets[1].send).toHaveBeenCalledWith(
      JSON.stringify({ type: 'subscribe', branch_ids: ['x'] }),
    );
    sockets[0].onclose?.(new CloseEvent('close'));
    expect(client.getState()).toBe('connected');
    sockets[1].onclose?.(new CloseEvent('close'));
    await vi.advanceTimersByTimeAsync(600);
    client.disconnect();
    release();
    await vi.advanceTimersByTimeAsync(0);
    expect(sockets).toHaveLength(2);
  } finally {
    client.disconnect();
    vi.unstubAllGlobals();
  }
});
