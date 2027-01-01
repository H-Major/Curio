import { getActivePinia } from 'pinia';
import { useProjectStore } from './project';
import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { createIdempotencyKey } from '@/api/idempotency';
import { ApiError } from '@/api/errors';
import { interruptedRead, recoverRead } from '@/lib/readRecovery';
import { getApiClient } from '@/api/transport';
import { useDevicePreferences } from '@/lib/devicePreferences';
import type {
  CatalogConditions,
  ActiveRunBrief,
  BranchNodeSummary,
  CreateTreeRequest,
  CreateTreeResponse,
  TreeDetail,
  TreeSummary,
  VisibleRunStatus,
} from '@/types/api';
import type { WsBranchUnreadEvent } from '@/types/ws';

export const useTreeStore = defineStore('tree', () => {
  const pinia=getActivePinia();
  const device = useDevicePreferences(pinia);
  const directory = useProjectStore(pinia);
  const summaries = ref<Record<string, TreeSummary>>({});
  function rootsFor(pid: string) {
    return (directory.order[pid] ?? [])
      .map((id) => summaries.value[id])
      .filter((t) => t?.project_id === pid);
  }
  const trees = computed(() => rootsFor(directory.currentId));
  const pending = new Map<string, { key: string; work?: Promise<TreeDetail> }>();
  const epoch = new Map<string, number>();
  const restored = new Set<string>();
  const treeDetailsById = ref<Record<string, TreeDetail>>({});
  const selected = ref<string | null>(null);
  const currentTreeId = computed(() => selected.value);
  const expandedBranchIds = ref<Record<string, boolean>>({});
  const restoredRoots = new Set<string>();
  function activate(id: string | null) {
    selected.value = id;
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
    for (const t of Object.values(summaries.value)) map[t.root_branch_id] = t.root;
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
    return branchesById.value[branchId] ?? directory.flatNodes.get(branchId) ?? null;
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

  function expandAncestors(branchId: string, includeSelf = false) {
    const path = getAncestorPath(branchId);
    const root = path[0];
    if (!root || root.parent_branch_id) return;
    const parents = includeSelf ? path : path.slice(0, -1);
    if (parents.every((n) => isExpanded(n.id))) return;
    for (const node of parents) expandedBranchIds.value[node.id] = true;
    persist(root.tree_id);
  }

  function isExpanded(id: string) {
    return expandedBranchIds.value[id] === true;
  }
  function storage(id: string) {
    return 'curio.expanded.' + directory.libraryId + '.' + id;
  }
  function savedBranches(treeId: string): Record<string, boolean> {
    try {
      const saved = JSON.parse(device.read(storage(treeId)) ?? '{}');
      return Object.fromEntries(
        Object.entries(saved).filter(
          (entry): entry is [string, boolean] => typeof entry[1] === 'boolean',
        ),
      );
    } catch {
      return {};
    }
  }
  function persist(id: string) {
    const summary = summaries.value[id];
    if (!summary || !directory.libraryId) return false;
    const detail = treeDetailsById.value[id];
    const complete = detail && detail.revision >= summary.revision;
    // Opening a root before its children arrive must preserve their saved state.
    const flags = complete ? ({} as Record<string, boolean>) : savedBranches(id);
    for (const node of complete ? detail.branches : [summary.root]) {
      if (node.id in expandedBranchIds.value) flags[node.id] = isExpanded(node.id);
    }
    return device.write(storage(id), JSON.stringify(flags));
  }
  function migrateRoot(pid: string, rows: TreeSummary[]) {
    const key = 'curio.expandedRoot.' + directory.libraryId + '.' + pid;
    const old = device.read(key);
    if (old === null) return;
    const match = rows.find((t) => t.root_branch_id === old);
    if (match && !(old in expandedBranchIds.value)) {
      expandedBranchIds.value[old] = true;
      if (!persist(match.id)) return;
    }
    device.write(key, null);
  }
  function cacheRoots(rows: TreeSummary[]) {
    for (const t of rows) {
      if (summaries.value[t.id]?.revision > t.revision) continue;
      summaries.value[t.id] = t;
      const detail = treeDetailsById.value[t.id];
      if (restoredRoots.has(t.id) && (!detail || restored.has(t.id))) continue;
      const saved = savedBranches(t.id);
      if (!restoredRoots.has(t.id)) {
        restoredRoots.add(t.id);
        if (typeof saved[t.root_branch_id] === 'boolean')
          expandedBranchIds.value[t.root_branch_id] = saved[t.root_branch_id];
      }
      if (!detail || detail.revision < t.revision) continue;
      restored.add(t.id);
      for (const { id } of detail.branches) {
        if (id !== t.root_branch_id && typeof saved[id] === 'boolean')
          expandedBranchIds.value[id] = saved[id];
      }
    }
  }
  function toggleExpand(id: string) {
    const node = branchesById.value[id];
    if (!node) return;
    expandedBranchIds.value[id] = !isExpanded(id);
    persist(node.tree_id);
  }
  async function fetchTrees() {
    isLoadingList.value = true;
    try {
      await directory.refresh();
      const pid = directory.currentId || directory.projects[0].id;
      const rows = await directory.list(pid);
      directory.remember(pid);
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
  }
  function loadTree(treeId: string, fresh = false): Promise<TreeDetail> {
    if (!device.live()) return Promise.reject(new DOMException('访问失效', 'AbortError'));
    const key = directory.readKey();
    const slot = pending.get(treeId) ?? { key };
    if (!fresh && slot.key === key && slot.work) return slot.work;
    const requested = epoch.get(treeId);
    isLoadingTree.value = true;
    async function read(): Promise<TreeDetail> {
      for (let attempt = 0; attempt < 4; attempt++) {
        const detail = await getApiClient(pinia).getTree(treeId);
        if (epoch.get(treeId) !== requested) throw new Error('对话已关闭');
        // A newer refresh of the same live tree can satisfy a pending write's
        // readback. Only eviction closes the tree and invalidates its readers.
        if (slot.work && slot.work !== work) return slot.work;
        if (
          detail.id !== treeId ||
          !detail.branches.some(
            (n) => n.id === detail.root_branch_id && n.parent_branch_id === null,
          ) ||
          detail.branches.some((n) => n.tree_id !== treeId)
        )
          throw new Error('对话归属异常，请重试');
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
      throw new Error('对话正在更新，请重试');
    }
    const work = read().finally(() => {
      if (pending.get(treeId)?.work === work) pending.delete(treeId);
      isLoadingTree.value = pending.size > 0;
    });
    slot.key = key;
    slot.work = work;
    pending.set(treeId, slot);
    return work;
  }
  async function createTree(
    title: string,
    harnessId: string,
    pid = directory.currentId,
    version?: number,
  ): Promise<CreateTreeResponse> {
    if (!pid) {
      await fetchTrees();
      pid = directory.currentId;
    }
    return requestTree({ project_id: pid, title, harness_id: harnessId }, version);
  }
  const unresolved = new Map<string, { body: CreateTreeRequest; conditions: CatalogConditions }>();
  const openings = new Map<string, Promise<CreateTreeResponse>>();
  function openSession(pid: string, harnessId: string | null) {
    const key = directory.libraryId + '/' + pid;
    const existing = openings.get(key);
    if (existing) return existing;
    const request = (async () => {
      const current = () =>
        device.live() && key === directory.libraryId + '/' + pid && directory.hasGroup(pid);
      const refresh = () => recoverRead(() => directory.refresh(), current);
      if (unresolved.has(key)) await refresh();
      for (let attempt = 0; ; attempt++) {
        if (!current()) throw new DOMException('工作区已失效', 'AbortError');
        const entry = unresolved.get(key) ?? {
          body: { project_id: pid, title: '新建对话', harness_id: harnessId, reuse_blank: true },
          conditions: {
            key: createIdempotencyKey('catalog'),
            revision: directory.revision,
            library: directory.libraryId,
          },
        };
        unresolved.set(key, entry);
        try {
          const result = await requestTree(entry.body, entry.conditions.revision, entry.conditions);
          unresolved.delete(key);
          return result;
        } catch (err) {
          // A lost receipt must reuse the exact opening key and revision. Only
          // an explicit rejection permits a new key after refreshing the catalog.
          if (err instanceof ApiError && err.status && err.status < 500) unresolved.delete(key);
          if (attempt || !current()) throw err;
          if (err instanceof ApiError && err.code === 'RATE_LIMITED') {
            const seconds = Number(err.details?.retry_after);
            if (!(seconds > 0 && seconds <= 60)) throw err;
            await new Promise((resolve) => setTimeout(resolve, seconds * 1000));
          } else if (
            !interruptedRead(err) &&
            !(err instanceof ApiError && err.code === 'CATALOG_CONFLICT')
          ) {
            throw err;
          }
          await refresh();
        }
      }
    })().finally(() => {
      openings.delete(key);
    });
    openings.set(key, request);
    return request;
  }
  async function requestTree(
    body: CreateTreeRequest,
    version?: number,
    replay?: CatalogConditions,
  ) {
    const res = await directory.command({ kind: 'create_tree', body }, version, replay);
    if (!device.live()) throw new DOMException('工作区已失效', 'AbortError');
    if (
      !res.tree ||
      !res.root_branch ||
      res.tree.project_id !== body.project_id ||
      res.tree.root_branch_id !== res.root_branch.id ||
      res.tree.id !== res.root_branch.tree_id ||
      res.root_branch.parent_branch_id !== null
    )
      throw new Error('对话暂不可用');
    cacheRoots([res.tree]);
    return { tree: res.tree, root_branch: res.root_branch, reused: res.replayed || res.reused };
  }
  async function renameTree(id: string, title: string, revision: number) {
    const result = await directory.command({ kind: 'rename_tree', id, body: { title, revision } });
    if (result.tree && result.catalog_revision === directory.revision) {
      cacheRoots([result.tree]);
      await handleTreeChanged(id, result.tree.revision);
    }
  }
  function legacyTitles(id: string) {
    return getApiClient(pinia).legacyTitles(id);
  }
  const pendingTodos = ref(new Map<string, boolean>());
  async function setBranchTodo(node: BranchNodeSummary, todo: boolean): Promise<void> {
    const pending = pendingTodos.value;
    if (!device.live() || pending.has(node.id)) return;
    const library = directory.libraryId;
    pending.set(node.id, todo);
    try {
      const result = await getApiClient(pinia).setBranchTodo(node.id, todo);
      if (!device.live() || library !== directory.libraryId) return;
      directory.check(result);
      if (result.catalog_revision >= directory.revision) {
        const root = summaries.value[node.tree_id]?.root;
        const detail = treeDetailsById.value[node.tree_id]?.branches.find((b) => b.id === node.id);
        const flat = directory.flatNodes.get(node.id);
        for (const row of [root, detail, flat]) {
          if (row?.id === node.id) row.todo = result.todo;
        }
      }
      directory.invalidate({
        ...result,
        project_ids: [result.project_id],
        tree_ids: [result.tree_id],
      });
    } catch (error) {
      if (!device.live() || library !== directory.libraryId) return;
      // A response can be lost after commit. Reconcile the visible lists without replaying.
      directory.invalidate();
      throw error;
    } finally {
      pending.delete(node.id);
    }
  }

  async function renameBranch(branchId: string, title: string, expected?: number): Promise<void> {
    const branch = getBranchById(branchId);
    const treeId = branch?.tree_id;
    if (!treeId) return;
    const revision = expected ?? treeDetailsById.value[treeId]?.revision ?? 1;
    try {
      await getApiClient(pinia).renameBranch(branchId, { title, revision });
      await loadTree(treeId, true);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await loadTree(treeId, true);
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
    const branch = getBranchById(branchId);
    const treeId = branch?.tree_id;
    if (!treeId || !branch) {
      throw new ApiError(404, {
        code: 'NOT_FOUND',
        message: '找不到这个分支，可能已被删除。',
        retryable: false,
      });
    }
    const revision = expected ?? treeDetailsById.value[treeId]?.revision ?? 1;
    const deletedIds = [branchId, ...getDescendantIds(branchId)];
    const parentBranchId = branch.parent_branch_id;
    try {
      await getApiClient(pinia).deleteBranch(branchId, revision);
      await loadTree(treeId, true);
      return { treeId, parentBranchId, deletedIds };
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await loadTree(treeId, true);
      }
      throw err;
    }
  }

  async function handleTreeChanged(treeId: string, revision: number): Promise<void> {
    const cached = treeDetailsById.value[treeId];
    if (cached && revision > cached.revision) {
      const detail = await loadTree(treeId);
      if (detail.revision < revision) await loadTree(treeId, true);
    }
  }

  function applyBranchUnread(event: WsBranchUnreadEvent): void {
    const summary = summaries.value[event.tree_id];
    if (summary) {
      summary.unread_descendant_danger = event.tree_unread_descendant_danger;
      summary.unread_descendant_completed = event.tree_unread_descendant_completed;
      if (summary.root.id === event.branch_id) {
        patchNodeUnread(summary.root, event);
      }
    }
    const detail = treeDetailsById.value[event.tree_id];
    const target = detail?.branches.find((b) => b.id === event.branch_id);
    if (target) {
      patchNodeUnread(target, event);
    }
  }

  function patchNodeUnread(node: BranchNodeSummary, event: WsBranchUnreadEvent): void {
    const prevVer = node.event_version ?? 0;
    if (event.event_version > prevVer || (event.event_version === 0 && event.unread === null)) {
      node.event_version = event.event_version;
      node.unread = event.unread;
    } else if (event.event_version === prevVer && event.unread === null) {
      node.unread = null;
    }
    if ('last_visible_status' in event && event.last_visible_status !== undefined) {
      node.last_visible_status = event.last_visible_status;
    }
    if ('active_run' in event && event.active_run !== undefined) {
      node.active_run = event.active_run;
    }
  }

  function clearLocalBranchUnread(branchId: string, eventVersion: number): void {
    for (const summary of Object.values(summaries.value)) {
      if (summary.root.id === branchId && (summary.root.event_version ?? 0) <= eventVersion) {
        summary.root.unread = null;
      }
    }
    for (const detail of Object.values(treeDetailsById.value)) {
      const target = detail.branches.find((b) => b.id === branchId);
      if (target && (target.event_version ?? 0) <= eventVersion) {
        target.unread = null;
      }
    }
    for (const page of Object.values(directory.flatPages)) {
      const target = page.branches.find((b) => b.id === branchId);
      if (target && (target.event_version ?? 0) <= eventVersion) {
        target.unread = null;
      }
    }
  }

  function updateBranchRunStatus(
    branchId: string,
    activeRun: ActiveRunBrief | null,
    lastVisibleStatus?: VisibleRunStatus | null,
  ): void {
    const node = branchesById.value[branchId];
    const root = node && !node.parent_branch_id ? summaries.value[node.tree_id]?.root : undefined;
    if (root) {
      root.active_run = activeRun;
      if (lastVisibleStatus !== undefined) root.last_visible_status = lastVisibleStatus;
    }
    for (const page of Object.values(directory.flatPages)) {
      const flatTarget = page.branches.find((b) => b.id === branchId);
      if (flatTarget) {
        flatTarget.active_run = activeRun;
        if (lastVisibleStatus !== undefined) flatTarget.last_visible_status = lastVisibleStatus;
      }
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
    openings.clear();
    unresolved.clear();
    restored.clear();
    restoredRoots.clear();
    isLoadingList.value = isLoadingTree.value = false;
    summaries.value = {};
    pendingTodos.value = new Map();
    treeDetailsById.value = {};
    activate(null);
    expandedBranchIds.value = {};
  }

  return {
    trees,
    treeDetailsById,
    currentTreeId,
    rootsFor,
    migrateRoot,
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
    evict,
    cacheRoots,
    summaries,
    legacyTitles,
    renameBranch,
    pendingTodos,
    setBranchTodo,
    deleteBranch,

    handleTreeChanged,
    applyBranchUnread,
    clearLocalBranchUnread,
    updateBranchRunStatus,
    resetAll,
  };
});
