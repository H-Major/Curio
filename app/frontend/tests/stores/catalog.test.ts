import { useDevicePreferences } from '@/lib/devicePreferences';
import { workspacePinia } from '../workspaceAccount';
import { setActivePinia } from 'pinia';
import { afterEach, beforeEach, it, expect, vi } from 'vitest';
import { RealWsClient } from '@/api/ws';
import { MockCurioServer } from '@/api/mock/mockServer';
import { setTransportForTest } from '@/api/transport';
import { useProjectStore, useTreeStore, useBranchStore } from '@/stores';
import { adjacent, listLimit, listState } from '@/engine/catalog';

let mock: MockCurioServer;
beforeEach(() => {
  localStorage.clear();
  setActivePinia(workspacePinia());
  mock = new MockCurioServer({ persist: false });
  setTransportForTest(mock);
});
afterEach(() => {
  useProjectStore().dispose();
  mock.clearAllTimers();
  vi.useRealTimers();
  setTransportForTest(null);
});

it('keeps independent roots open when an earlier expansion finishes late', async () => {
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
  tree.activate(a.id);
  tree.toggleExpand(a.root_branch_id);
  expect(tree.isExpanded(a.root_branch_id)).toBe(true);
  const work = tree.loadTree(a.id);
  await tree.loadTree(b.id);
  tree.activate(b.id);
  tree.toggleExpand(b.root_branch_id);
  release();
  await work;
  expect(getTree).toHaveBeenCalledTimes(3);
  expect(tree.currentTreeId).toBe(b.id);
  expect(tree.isExpanded(a.root_branch_id)).toBe(true);
  expect(tree.isExpanded(b.root_branch_id)).toBe(true);
  expect(tree.getDescendantCount(a.root_branch_id)).toBe(a.branch_count - 1);
  tree.toggleExpand(a.root_branch_id);
  expect(tree.isExpanded('b-tco')).toBe(false);
  tree.toggleExpand('b-tco');
  tree.toggleExpand(b.root_branch_id);
  expect(tree.isExpanded(a.root_branch_id)).toBe(false);
  tree.toggleExpand(a.root_branch_id);
  expect(tree.isExpanded('b-tco')).toBe(true);
  expect(tree.isExpanded(b.root_branch_id)).toBe(false);
  expect(tree.currentTreeId).toBe(b.id);
  tree.activate(b.id); // A background refresh is not a navigation.
  expect(tree.isExpanded(a.root_branch_id)).toBe(true);
  tree.toggleExpand(a.root_branch_id);
  expect(tree.trees.some((t) => tree.isExpanded(t.root_branch_id))).toBe(false);
  expect(projects.currentId).toBe(a.project_id);
  expect(getBranch).not.toHaveBeenCalled();
});

it('shares a rename with tree.changed and accepts a newer refresh without closing the tree', async () => {
  const trees = useTreeStore();
  const [root] = await trees.fetchTrees();
  const before = await trees.loadTree(root.id);
  let release!: () => void;
  const get = vi.spyOn(mock.api, 'getTree').mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        release = () => resolve(before);
      }),
  );
  const saving = trees.renameTree(root.id, '改名后', before.revision);
  await vi.waitFor(() => expect(get).toHaveBeenCalledOnce());
  const notice = trees.handleTreeChanged(root.id, before.revision + 1);
  expect(get).toHaveBeenCalledOnce();
  const updated = await trees.loadTree(root.id, true);
  release();
  await Promise.all([notice, saving]);
  expect(trees.summaries[root.id].title).toBe('改名后');
  expect(trees.treeDetailsById[root.id].revision).toBe(updated.revision);
  expect(get).toHaveBeenCalledTimes(2);
});

it('imports the legacy root once and restores simultaneous nested choices', async () => {
  const [a, b] = await useTreeStore().fetchTrees();
  const library = useProjectStore().libraryId;
  const device = useDevicePreferences();
  device.write(`curio.expandedRoot.${library}.${a.project_id}`, a.root_branch_id);
  device.write(`curio.expanded.${library}.${a.id}`, JSON.stringify({ 'b-tco': false }));
  async function reload() {
    setActivePinia(workspacePinia());
    setTransportForTest(mock);
    const tree = useTreeStore();
    await tree.fetchTrees();
    await tree.loadTree(a.id);
    tree.activate(a.id);
    return tree;
  }
  let tree = await reload();
  expect(tree.isExpanded(a.root_branch_id)).toBe(true);
  expect(tree.isExpanded(b.root_branch_id)).toBe(false);
  expect(tree.isExpanded('b-tco')).toBe(false);
  tree.toggleExpand(a.root_branch_id);
  tree = await reload();
  expect(tree.trees.some((t) => tree.isExpanded(t.root_branch_id))).toBe(false);
  tree.toggleExpand(b.root_branch_id);
  tree.expandAncestors('b-stack');
  expect(tree.isExpanded(a.root_branch_id)).toBe(true);
  expect(tree.isExpanded('b-tco')).toBe(true);
  expect(tree.isExpanded(b.root_branch_id)).toBe(true);
  tree = await reload();
  expect(tree.isExpanded(b.root_branch_id)).toBe(true);
  expect(tree.isExpanded('b-tco')).toBe(true);
  expect(device.read(`curio.expandedRoot.${library}.${a.project_id}`)).toBeNull();
});

it('promotes a whole conversation on meaningful edits at any depth, without reordering on reads', async () => {
  const trees = useTreeStore();
  const [a, b] = await trees.fetchTrees();
  const list = async () => (await useProjectStore().list(a.project_id)).map((tree) => tree.id);
  const branches = useBranchStore();
  await branches.loadBranch(b.root_branch_id);
  expect(await list()).toEqual([a.id, b.id]);
  branches.setDraft(b.root_branch_id, '尚未发出');
  await branches.flushQuestionDraftSync(b.root_branch_id);
  expect(await list()).toEqual([b.id, a.id]);
  const draft = await mock.api.createBranchDraft('b-tco', { kind: 'question', anchor: null });
  const blank = await mock.api.patchDraft(draft.draft_id, { question: ' ' }, draft.draft_revision);
  expect(await list()).toEqual([b.id, a.id]);
  await mock.api.patchDraft(draft.draft_id, { question: '子分支草稿' }, blank.draft_revision);
  expect(await list()).toEqual([a.id, b.id]);
  const saved = branches.getQuestionDraft(b.root_branch_id);
  await mock.api.patchDraft(saved.draftId!, { question: '尚未发出' }, saved.draftRevision);
  expect(await list()).toEqual([a.id, b.id]);
});

it('initializes persisted manual lists once using drafts and keeps later activity after reload', async () => {
  const [a, b] = await useTreeStore().fetchTrees();
  const draft = await mock.api.createBranchDraft(b.root_branch_id, {
    kind: 'question',
    anchor: null,
  });
  mock.state.drafts[draft.draft_id].question = '稍后继续';
  mock.state.drafts[draft.draft_id].updated_at = '2099-01-01T00:00:00Z';
  delete mock.state.catalog!.recentOrder;
  localStorage.setItem('curio.mock.account.v2', JSON.stringify(mock.state));
  const upgraded = new MockCurioServer();
  expect(upgraded.state.catalog!.order[a.project_id]).toEqual([b.id, a.id]);
  const newer = await upgraded.api.createBranchDraft('b-tco', { kind: 'question', anchor: null });
  await upgraded.api.patchDraft(newer.draft_id, { question: '后续操作' }, newer.draft_revision);
  const restored = new MockCurioServer();
  expect(restored.state.catalog!.order[a.project_id]).toEqual([a.id, b.id]);
});

it('rounds to the smallest batch and rejects corrupt device limits', () => {
  expect([0, 1, 6, 7, 12, 13].map((n) => listLimit(n))).toEqual([6, 6, 6, 12, 12, 18]);
  expect([0, 10, 11, 21].map((n) => listLimit(n, 'chats'))).toEqual([10, 10, 20, 30]);
  expect(listState({ open: false, limit: 12 }, true, 'chats')).toEqual({ open: true, limit: 10 });
  for (const limit of [-6, 0, 7, '12', Infinity])
    expect(listState({ open: 'no', limit })).toEqual({ open: false, limit: 6 });
});

it('promotes projects independently of their first tree and rejects legacy order', async () => {
  const directory = useProjectStore();
  const [a] = await useTreeStore().fetchTrees();
  const { target_id: beta } = await directory.command({kind: 'create_project', title: 'Beta'});
  await directory.refresh();
  const ids = [beta, a.project_id];
  expect(directory.projects.map(p => p.id)).toEqual(ids);
  await expect(directory.command({ kind: 'project_order', ids })).rejects.toMatchObject({ code: 'PROJECT_ORDER_MANAGED' });
  const draft = await mock.api.createBranchDraft(a.root_branch_id, { kind: 'question', anchor: null });
  await mock.api.patchDraft(draft.draft_id, { question: '草稿' }, draft.draft_revision);
  await directory.refresh();
  expect(directory.projects.map(p => p.id)).toEqual([a.project_id, beta]);
  expect((await directory.list(a.project_id))[0].id).toBe(a.id);
});

it('rolls back a failed drag without overwriting a newer directory', async () => {
  const directory = useProjectStore();
  await directory.refresh();
  await directory.command({ kind: 'create_project', title: 'Beta' });
  await directory.refresh();
  const before = directory.projects.map(p => p.id);
  const api = vi.spyOn(mock.api, 'catalog');
  api.mockRejectedValueOnce(new Error('conflict'));
  const saving = directory.moveProject(1, 0);
  expect(directory.projects.map(p => p.id)).toEqual([...before].reverse());
  await saving;
  expect(directory.projects.map(p => p.id)).toEqual(before);

  api.mockRejectedValueOnce(new Error('conflict'));
  const retry = directory.moveProject(1, 0);
  const newer = directory.projects.slice(1);
  directory.projects = newer;
  await retry;
  expect(directory.projects).toEqual(newer);
});

it('uses a nearby survivor for fallback', () => {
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

it('keeps independent undo deadlines through refresh and invalidates stale legacy branch reads', async () => {
  mock.branchSync = false;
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
  const action = { kind: 'create_tree' as const, body: { project_id: id, title: '测试树', harness_id: 'codex' } };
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
    static OPEN = 1;
    readyState = Socket.OPEN;
    send = vi.fn();
    close = vi.fn();
    constructor() {
      sockets.push(this as unknown as WebSocket);
    }
  }
  vi.stubGlobal('WebSocket', Socket);
  vi.stubGlobal('location', new URL('https://localhost:8000'));
  let release!: () => void;
  const resume = vi.fn(
    () =>
      new Promise<void>((resolve) => {
        release = resolve;
      }),
  );
  const proof = { session_id: 'device', csrf_token: 'csrf', library_id: 'lib' };
  const client = new RealWsClient({
    current: () => proof,
    revalidate: async () => {
      await resume();
      return true;
    },
    libraryChanged: vi.fn(),
  });
  try {
    client.connect();
    sockets[0].onopen?.(new Event('open'));
    client.subscribe(['x']);
    expect(sockets[0].send).toHaveBeenCalledExactlyOnceWith(
      JSON.stringify({ type: 'auth', ...proof }),
    );
    sockets[0].onclose?.(new CloseEvent('close'));
    await vi.advanceTimersByTimeAsync(600);
    expect(resume).toHaveBeenCalledTimes(1);
    expect(sockets).toHaveLength(1);
    release();
    await vi.advanceTimersByTimeAsync(0);
    sockets[1].onopen?.(new Event('open'));
    expect(sockets[1].send).toHaveBeenCalledExactlyOnceWith(
      JSON.stringify({ type: 'auth', ...proof }),
    );
    sockets[1].onmessage?.(
      new MessageEvent('message', { data: JSON.stringify({ type: 'auth.ok', library_id: 'lib' }) }),
    );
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
