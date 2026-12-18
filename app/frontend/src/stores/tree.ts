import { useProjectStore } from './project';
import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { ApiError } from '@/api/errors';
import { getApiClient } from '@/api/transport';
import type {
  ActiveRunBrief,
  BranchNodeSummary,
  CreateTreeRequest,
  CreateTreeResponse,
  TreeDetail,
  TreeSummary,
  VisibleRunStatus,
} from '@/types/api';

export const useTreeStore = defineStore('tree', () => {
  const directory = useProjectStore();
  const summaries = ref<Record<string, TreeSummary>>({});
  const trees = computed(() =>
    (directory.order[directory.currentId] ?? []).map((id) => summaries.value[id]).filter(Boolean),
  );
  const errors = ref<Record<string, string>>({});
  const pending = new Map<string, Promise<TreeDetail>>();
  const epoch = new Map<string, number>();
  const restored = new Set<string>();
  const treeDetailsById = ref<Record<string, TreeDetail>>({});
  const selected = ref<string | null>(null);
  const currentTreeId = computed(() => selected.value);
  const expandedRootId = ref<string | null>(null);
  const expandedBranchIds = ref<Record<string, boolean>>({});

  function rootStorage(projectId: string) {
    return 'curiotree.expandedRoot.' + directory.libraryId + '.' + projectId;
  }

  function setExpandedRoot(root: BranchNodeSummary, open = true) {
    const next = open ? root.id : null;
    if (expandedRootId.value === next) return;
    expandedRootId.value = next;
    try {
      localStorage.setItem(rootStorage(summaries.value[root.tree_id].project_id), next ?? '');
    } catch {
      /* in memory */
    }
  }

  function activate(id: string | null) {
    // 目录同步会再次确认当前树，保留用户手动收起或临时展开其他树的选择。
    if (id && selected.value === id) return;
    const previous = selected.value;
    selected.value = id;
    const tree = id ? summaries.value[id] : undefined;
    if (!tree) {
      expandedRootId.value = null;
      return;
    }
    if (previous) {
      setExpandedRoot(tree.root);
      return;
    }
    // 首次进入时仅恢复当前根。旧版可能保存了多个展开的根节点。
    try {
      const saved = localStorage.getItem(rootStorage(tree.project_id));
      const open =
        saved === null
          ? savedBranches(tree.id)[tree.root_branch_id] === true
          : saved === tree.root_branch_id;
      expandedRootId.value = open ? tree.root_branch_id : null;
    } catch {
      expandedRootId.value = null;
    }
  }

  const isLoadingList = ref(false);
  const isLoadingTree = ref(false);

  const currentTree = computed<TreeDetail | null>(() => {
    if (!currentTreeId.value) return null;
    return treeDetailsById.value[currentTreeId.value] ?? null;
  });

  const branchesById = computed<Record<string, BranchNodeSummary>>(() => {
    const map: Record<string, BranchNodeSummary> = {};
    for (const detail of Object.values(treeDetailsById.value)) {
      for (const b of detail.branches) {
        map[b.id] = b;
      }
    }
    for (const t of trees.value) map[t.root_branch_id] = t.root;
    return map;
  });

  const childrenMap = computed<Record<string, BranchNodeSummary[]>>(() => {
    const map: Record<string, BranchNodeSummary[]> = {};
    for (const branch of Object.values(branchesById.value)) {
      const key = branch.parent_branch_id ?? '__root__';
      if (!map[key]) map[key] = [];
      map[key].push(branch);
    }
    return map;
  });

  function hasBranch(branchId: string): boolean {
    return Boolean(branchesById.value[branchId]);
  }

  function getBranchById(branchId: string): BranchNodeSummary | null {
    return branchesById.value[branchId] ?? null;
  }

  function getAncestorPath(branchId: string): BranchNodeSummary[] {
    const path: BranchNodeSummary[] = [];
    const visited = new Set<string>();
    let cur: BranchNodeSummary | null = branchesById.value[branchId] ?? null;
    while (cur && !visited.has(cur.id)) {
      visited.add(cur.id);
      path.unshift(cur);
      cur = cur.parent_branch_id ? (branchesById.value[cur.parent_branch_id] ?? null) : null;
    }
    return path;
  }

  function getDescendantIds(branchId: string): string[] {
    const detail = treeDetailsById.value[branchesById.value[branchId]?.tree_id];
    if (!detail) return [];
    const byParent: Record<string, string[]> = {};
    for (const b of detail.branches) {
      if (b.parent_branch_id) {
        if (!byParent[b.parent_branch_id]) byParent[b.parent_branch_id] = [];
        byParent[b.parent_branch_id].push(b.id);
      }
    }
    const descendants: string[] = [];
    const queue = [...(byParent[branchId] ?? [])];
    while (queue.length > 0) {
      const next = queue.shift()!;
      descendants.push(next);
      for (const child of byParent[next] ?? []) {
        queue.push(child);
      }
    }
    return descendants;
  }

  function getDescendantCount(branchId: string): number {
    return getDescendantIds(branchId).length;
  }

  function getActiveBranchIdsInCurrentTree(): string[] {
    const detail = currentTree.value;
    if (!detail) return [];
    return detail.branches.filter((b) => b.active_run !== null).map((b) => b.id);
  }

  function expandAncestors(branchId: string): void {
    const ancestors = getAncestorPath(branchId);
    const root = ancestors[0];
    if (!root || root.parent_branch_id) return;
    if (ancestors.length === 1 && !expandedRootId.value) return;
    setExpandedRoot(root);
    const parents = ancestors.slice(1, -1);
    for (const node of parents) expandedBranchIds.value[node.id] = true;
    if (parents.length) persist(root.tree_id);
  }

  function isExpanded(branchId: string): boolean {
    const node = branchesById.value[branchId];
    if (!node) return false;
    return node.parent_branch_id
      ? (expandedBranchIds.value[branchId] ?? true)
      : expandedRootId.value === branchId;
  }

  function storage(id: string) {
    return 'curiotree.expanded.' + directory.libraryId + '.' + id;
  }
  function savedBranches(treeId: string): Record<string, unknown> {
    return JSON.parse(localStorage.getItem(storage(treeId)) ?? '{}') ?? {};
  }
  function persist(id: string) {
    const nodes = treeDetailsById.value[id]?.branches;
    if (!nodes) return;
    try {
      localStorage.setItem(
        storage(id),
        JSON.stringify(
          Object.fromEntries(
            nodes
              .filter((n) => n.id in expandedBranchIds.value)
              .map((n) => [n.id, expandedBranchIds.value[n.id]]),
          ),
        ),
      );
    } catch {
      /* in memory */
    }
  }
  function cacheRoots(rows: TreeSummary[]) {
    for (const t of rows) {
      if (!summaries.value[t.id] || summaries.value[t.id].revision <= t.revision)
        summaries.value[t.id] = t;
      if (restored.has(t.id)) continue;
      restored.add(t.id);
      try {
        for (const [id, value] of Object.entries(savedBranches(t.id)))
          if (id !== t.root_branch_id && typeof value === 'boolean')
            expandedBranchIds.value[id] = value;
      } catch {
        /* ignore corrupt storage */
      }
    }
  }
  function toggleExpand(id: string) {
    const node = branchesById.value[id];
    if (!node) return;
    const open = !isExpanded(id);
    if (node.parent_branch_id) {
      expandedBranchIds.value[id] = open;
      persist(node.tree_id);
      return;
    }
    setExpandedRoot(node, open);
    if (open && !treeDetailsById.value[node.tree_id]) void loadTree(node.tree_id).catch(() => {});
  }
  async function fetchTrees() {
    isLoadingList.value = true;
    try {
      await directory.refresh();
      const pid = directory.currentId || directory.projects[0].id;
      const rows = await directory.list(pid);
      directory.currentId = pid;
      return rows;
    } finally {
      isLoadingList.value = false;
    }
  }
  function evict(id: string) {
    epoch.set(id, (epoch.get(id) ?? 0) + 1);
    pending.delete(id);
    delete treeDetailsById.value[id];
    delete summaries.value[id];
    delete errors.value[id];
  }
  function loadTree(treeId: string): Promise<TreeDetail> {
    const existing = pending.get(treeId);
    if (existing) return existing;
    const requested = epoch.get(treeId);
    isLoadingTree.value = true;
    delete errors.value[treeId];
    const work = (async () => {
      for (let attempt = 0; attempt < 4; attempt++) {
        const detail = await getApiClient().getTree(treeId);
        if (epoch.get(treeId) !== requested) throw new Error('对话树已关闭');
        directory.check(detail);
        if (
          detail.catalog_revision < directory.revision ||
          detail.revision < (summaries.value[treeId]?.revision ?? 0)
        )
          continue;
        treeDetailsById.value[treeId] = detail;
        const { branches, ...meta } = detail;
        const root = branches.find((b) => b.id === detail.root_branch_id)!;
        cacheRoots([{ ...meta, root, branch_count: branches.length }]);
        return detail;
      }
      throw new Error('对话树正在更新，请重试');
    })()
      .catch((err) => {
        if (epoch.get(treeId) === requested) errors.value[treeId] = err.message;
        throw err;
      })
      .finally(() => {
        if (epoch.get(treeId) === requested) pending.delete(treeId);
        isLoadingTree.value = pending.size > 0;
      });
    pending.set(treeId, work);
    return work;
  }
  async function createTree(
    title: string,
    harnessId?: string,
    pid = directory.currentId,
    version?: number,
  ): Promise<CreateTreeResponse> {
    if (!pid) {
      await fetchTrees();
      pid = directory.currentId;
    }
    return requestTree({ project_id: pid, title, harness_id: harnessId }, version);
  }
  async function openSession(pid: string, harnessId: string) {
    const body = { project_id: pid, title: '新建会话', harness_id: harnessId, reuse_blank: true };
    try {
      return await requestTree(body);
    } catch (err) {
      // Another tab may already have created the blank session.
      if (!(err instanceof ApiError) || err.code !== 'CATALOG_CONFLICT') throw err;
      await directory.refresh();
      return requestTree(body);
    }
  }
  async function requestTree(body: CreateTreeRequest, version?: number) {
    const res = await directory.command({ kind: 'create_tree', body }, version);
    if (!res.tree || !res.root_branch) throw new Error('对话树已不可用');
    cacheRoots([res.tree]);
    return { tree: res.tree, root_branch: res.root_branch };
  }
  async function renameTree(id: string, title: string, revision: number) {
    await directory.command({ kind: 'rename_tree', id, body: { title, revision } });
    if (treeDetailsById.value[id]) await loadTree(id);
  }
  function legacyTitles(id: string) {
    return getApiClient().legacyTitles(id);
  }
  async function renameBranch(branchId: string, title: string, expected?: number): Promise<void> {
    const branch = branchesById.value[branchId];
    const treeId = branch?.tree_id ?? currentTreeId.value;
    if (!treeId) return;
    const revision = expected ?? treeDetailsById.value[treeId]?.revision ?? 1;
    try {
      await getApiClient().renameBranch(branchId, { title, revision });
      await loadTree(treeId);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await loadTree(treeId);
      }
      throw err;
    }
  }

  async function deleteBranch(
    branchId: string,
    expected?: number,
  ): Promise<{
    treeId: string;
    parentBranchId: string | null;
    deletedIds: string[];
  }> {
    const branch = branchesById.value[branchId];
    const treeId = branch?.tree_id ?? currentTreeId.value;
    if (!treeId || !branch) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '目标分支不存在。',
        retryable: false,
      });
    }
    const revision = expected ?? treeDetailsById.value[treeId]?.revision ?? 1;
    const deletedIds = [branchId, ...getDescendantIds(branchId)];
    const parentBranchId = branch.parent_branch_id;
    try {
      await getApiClient().deleteBranch(branchId, revision);
      await loadTree(treeId);
      return { treeId, parentBranchId, deletedIds };
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await loadTree(treeId);
      }
      throw err;
    }
  }

  async function handleTreeChanged(treeId: string, revision: number): Promise<void> {
    const cached = treeDetailsById.value[treeId];
    if (cached && revision > cached.revision) {
      await loadTree(treeId);
    }
  }

  function updateBranchRunStatus(
    branchId: string,
    activeRun: ActiveRunBrief | null,
    lastVisibleStatus?: VisibleRunStatus | null,
  ): void {
    const root = trees.value.find((t) => t.root_branch_id === branchId)?.root;
    if (root) {
      root.active_run = activeRun;
      if (lastVisibleStatus !== undefined) root.last_visible_status = lastVisibleStatus;
    }
    for (const detail of Object.values(treeDetailsById.value)) {
      const target = detail.branches.find((b) => b.id === branchId);
      if (target) {
        target.active_run = activeRun;
        if (lastVisibleStatus !== undefined) {
          target.last_visible_status = lastVisibleStatus;
        }
        return;
      }
    }
  }

  function resetAll(): void {
    for (const id of pending.keys()) evict(id);
    restored.clear();
    summaries.value = {};
    treeDetailsById.value = {};
    activate(null);
    expandedBranchIds.value = {};
  }

  return {
    trees,
    treeDetailsById,
    currentTreeId,
    expandedRootId,
    expandedBranchIds,
    isLoadingList,
    isLoadingTree,
    currentTree,
    branchesById,
    childrenMap,
    hasBranch,
    getBranchById,
    getAncestorPath,
    getDescendantIds,
    getDescendantCount,
    getActiveBranchIdsInCurrentTree,
    expandAncestors,
    isExpanded,
    toggleExpand,
    fetchTrees,
    loadTree,
    createTree,
    openSession,
    renameTree,
    activate,
    errors,
    evict,
    cacheRoots,
    summaries,
    legacyTitles,
    renameBranch,
    deleteBranch,

    handleTreeChanged,
    updateBranchRunStatus,
    resetAll,
  };
});
