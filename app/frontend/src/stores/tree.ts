import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { ApiError } from '@/api/errors';
import { getApiClient } from '@/api/transport';
import type {
  ActiveRunBrief,
  BranchNodeSummary,
  CreateTreeResponse,
  TreeDetail,
  TreeExportPayload,
  TreeSummary,
  VisibleRunStatus,
} from '@/types/api';

export const useTreeStore = defineStore('tree', () => {
  const trees = ref<TreeSummary[]>([]);
  const treeDetailsById = ref<Record<string, TreeDetail>>({});
  const currentTreeId = ref<string | null>(null);
  const expandedBranchIds = ref<Record<string, boolean>>({});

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
    return map;
  });

  const childrenMap = computed<Record<string, BranchNodeSummary[]>>(() => {
    const map: Record<string, BranchNodeSummary[]> = {};
    const detail = currentTree.value;
    if (!detail) return map;
    for (const branch of detail.branches) {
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
      cur = cur.parent_branch_id ? branchesById.value[cur.parent_branch_id] ?? null : null;
    }
    return path;
  }

  function getDescendantIds(branchId: string): string[] {
    const detail = currentTree.value;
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
    for (const node of ancestors) {
      expandedBranchIds.value[node.id] = true;
    }
  }

  function isExpanded(branchId: string): boolean {
    return expandedBranchIds.value[branchId] ?? true;
  }

  function toggleExpand(branchId: string): void {
    expandedBranchIds.value[branchId] = !isExpanded(branchId);
  }

  async function fetchTrees(): Promise<TreeSummary[]> {
    isLoadingList.value = true;
    try {
      const list = await getApiClient().listTrees();
      trees.value = list;
      return list;
    } finally {
      isLoadingList.value = false;
    }
  }

  async function loadTree(treeId: string): Promise<TreeDetail> {
    isLoadingTree.value = true;
    try {
      const detail = await getApiClient().getTree(treeId);
      treeDetailsById.value[treeId] = detail;
      currentTreeId.value = treeId;

      // 同步列表中的概要信息
      const idx = trees.value.findIndex((t) => t.id === treeId);
      const summary: TreeSummary = {
        id: detail.id,
        title: detail.title,
        root_branch_id: detail.root_branch_id,
        revision: detail.revision,
        branch_count: detail.branches.length,
        created_at: detail.created_at,
        updated_at: detail.updated_at,
      };
      if (idx >= 0) {
        trees.value[idx] = summary;
      } else {
        trees.value.unshift(summary);
      }
      return detail;
    } finally {
      isLoadingTree.value = false;
    }
  }

  async function createTree(title: string, harnessId?: string): Promise<CreateTreeResponse> {
    const res = await getApiClient().createTree({ title, harness_id: harnessId });
    await fetchTrees();
    await loadTree(res.tree.id);
    expandedBranchIds.value[res.root_branch.id] = true;
    return res;
  }

  async function renameTree(treeId: string, title: string): Promise<void> {
    const detail = treeDetailsById.value[treeId];
    const summary = trees.value.find((t) => t.id === treeId);
    const revision = detail?.revision ?? summary?.revision ?? 1;
    try {
      await getApiClient().renameTree(treeId, { title, revision });
      await loadTree(treeId);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await loadTree(treeId);
      }
      throw err;
    }
  }

  async function deleteTree(treeId: string): Promise<void> {
    const detail = treeDetailsById.value[treeId];
    const summary = trees.value.find((t) => t.id === treeId);
    const revision = detail?.revision ?? summary?.revision ?? 1;
    try {
      await getApiClient().deleteTree(treeId, revision);
      delete treeDetailsById.value[treeId];
      trees.value = trees.value.filter((t) => t.id !== treeId);
      if (currentTreeId.value === treeId) {
        currentTreeId.value = trees.value[0]?.id ?? null;
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await loadTree(treeId);
      }
      throw err;
    }
  }

  async function renameBranch(branchId: string, title: string): Promise<void> {
    const branch = branchesById.value[branchId];
    const treeId = branch?.tree_id ?? currentTreeId.value;
    if (!treeId) return;
    const revision = treeDetailsById.value[treeId]?.revision ?? 1;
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

  async function deleteBranch(branchId: string): Promise<{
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
    const revision = treeDetailsById.value[treeId]?.revision ?? 1;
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

  async function exportTree(treeId: string): Promise<TreeExportPayload> {
    return getApiClient().exportTree(treeId);
  }

  async function handleTreeChanged(treeId: string, revision: number): Promise<void> {
    const cached = treeDetailsById.value[treeId];
    if (!cached || revision > cached.revision) {
      await loadTree(treeId);
    }
  }

  function updateBranchRunStatus(
    branchId: string,
    activeRun: ActiveRunBrief | null,
    lastVisibleStatus?: VisibleRunStatus | null,
  ): void {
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
    trees.value = [];
    treeDetailsById.value = {};
    currentTreeId.value = null;
    expandedBranchIds.value = {};
  }

  return {
    trees,
    treeDetailsById,
    currentTreeId,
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
    renameTree,
    deleteTree,
    renameBranch,
    deleteBranch,
    exportTree,
    handleTreeChanged,
    updateBranchRunStatus,
    resetAll,
  };
});
