import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { getApiClient } from '@/api/transport';
import { createIdempotencyKey } from '@/api/idempotency';
import { ApiError } from '@/api/errors';
import type {
  CatalogCommand,
  CatalogConditions,
  CatalogOperation,
  CatalogSnapshot,
  Directory,
  ImpactKind,
  Project,
  TreeSummary,
} from '@/types/api';
import { useTreeStore } from './tree';
import { reloadLibrary } from '@/lib/workspaceAccess';
import { shareReads } from '@/lib/inflight';
import { pushToast } from '@/lib/toast';
import { useDevicePreferences, validId } from '@/lib/devicePreferences';

interface Position {
  treeId: string;
  branchId: string;
  draftId?: string;
}
interface Memory {
  last?: string;
  recent: Record<string, Position>;
}
export const useProjectStore = defineStore('project', () => {
  const device = useDevicePreferences();
  const projects = ref<Project[]>([]),
    archived = ref<Project[]>([]);
  const branchSync = ref(false);
  const libraryId = ref(''),
    revision = ref(0),
    currentId = ref('');
  const current = computed(() => projects.value.find((p) => p.id === currentId.value));
  const order = ref<Record<string, string[]>>({});
  const archiveOpen = ref(false),
    archiveError = ref(''),
    archiveLoading = ref(false);
  const operations = ref<CatalogOperation[]>([]),
    pendingDeletes = ref(0);
  const undoing = ref(new Set<string>());
  const invalidation = ref(0);
  const sharedDirectory = shareReads<void>();
  const sharedRows = shareReads<TreeSummary[]>();
  const loadedAt = new Map<string, number>();
  let readEpoch = 0;
  function readKey() {
    return [libraryId.value, invalidation.value, revision.value, readEpoch].join('/');
  }
  function restartReads() {
    readEpoch++;
  }
  function refresh(state: 'active' | 'archived' = 'active') {
    return sharedDirectory(state, readKey(), () => readDirectory(state));
  }
  function list(pid: string) {
    return sharedRows(pid, readKey(), () => readRows(pid));
  }
  const memory: Memory = { recent: {} };
  const loaded = new Map<string, number>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let archiveSeq = 0,
    operationSeq = 0,
    requestSeq = 0;
  const deadlines = new Map<string, number>();
  function storage() {
    return 'curiotree.catalog.' + libraryId.value;
  }
  function parseMemory(raw: string | Memory | null) {
    const result: Memory = { recent: {} };
    try {
      const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
      const id = (value: unknown) => validId(value) || (device.legacy && typeof value === 'string');
      if (id(parsed?.last)) result.last = parsed.last;
      for (const pid of Object.keys(parsed?.recent ?? {})) {
        const pos = parsed.recent[pid];
        if (!id(pid) || !id(pos?.treeId) || !id(pos?.branchId)) continue;
        result.recent[pid] = {
          treeId: pos.treeId,
          branchId: pos.branchId,
          ...(id(pos.draftId) && { draftId: pos.draftId }),
        };
      }
    } catch { /* Keep damaged or unreadable storage out of routing. */ }
    return result;
  }
  let attempted = false;
  async function migratePositions(data: Directory) {
    if (!device.admin || attempted || device.read(storage()) !== null) return;
    attempted = true;
    const key = storage();
    const active = new Set(data.projects.map(p => p.id));
    for (const old of device.candidates('curiotree.catalog.')) {
      const original = device.previous(old);
      if (!original) continue;
      const saved = parseMemory(original);
      const validated: Memory = { recent: {} };
      if (saved.last && active.has(saved.last)) validated.last = saved.last;
      for (const [pid, pos] of Object.entries(saved.recent)) {
        if (!active.has(pid)) continue;
        if (!device.live() || revoked || key !== storage()) return;
        try {
          const tree = await getApiClient().getTree(pos.treeId);
          if (tree.library_id !== data.library_id || tree.id !== pos.treeId || tree.project_id !== pid ||
              !tree.branches.some(b => b.id === pos.branchId && b.tree_id === pos.treeId)) continue;
          if (pos.draftId && device.live() && !revoked) {
            const list = await getApiClient().listChildDrafts(tree.id);
            if (!list.some(d => d.draft_id === pos.draftId && d.branch_id === pos.branchId))
              delete pos.draftId;
          }
          validated.recent[pid] = pos;
        } catch (error) {
          if (!(error instanceof ApiError) || !['NOT_FOUND', 'PROJECT_ARCHIVED', 'PENDING_DELETE'].includes(error.code)) return;
        }
      }
      if (!validated.last && !Object.keys(validated.recent).length) continue;
      if (revoked || key !== storage() || !device.live() || device.read(key) !== null) return;
      Object.assign(memory, validated);
      device.migrate(key, old, original, JSON.stringify(validated));
      return;
    }
  }
  function remember(pid: string, position?: Position) {
    if (revoked || !device.live() || !libraryId.value) return;
    currentId.value = memory.last = pid;
    if (position) {
      for (const [key, record] of Object.entries(memory.recent)) {
        if (key !== pid && record?.treeId === position.treeId) delete memory.recent[key];
      }
      memory.recent[pid] = position;
    }
    device.write(storage(), JSON.stringify(parseMemory(memory)));
  }
  let revoked = false;
  function revoke() {
    revoked = true;
    restartReads();
    archiveSeq++;
    deadlines.clear();
    undoing.value.clear();
    pendingDeletes.value = revision.value = 0;
    archiveError.value = '';
    archiveOpen.value = archiveLoading.value = false;
    delete memory.last;
    memory.recent = {};
    clearTimeout(timer);
    projects.value = [];
    archived.value = [];
    operations.value = [];
    branchSync.value = false;
    currentId.value = libraryId.value = '';
    order.value = {};
    loaded.clear();
    loadedAt.clear();
  }
  function check(s: CatalogSnapshot) {
    if (revoked || !device.live()) throw new Error('当前访问已失效');
    if (!s.library_id || !Number.isFinite(s.catalog_revision))
      throw new Error('数据加载异常，请重新加载');
    if (libraryId.value && libraryId.value !== s.library_id) {
      reloadLibrary();
      throw new Error('数据已更新，正在重新加载');
    }
    if (!libraryId.value) {
      libraryId.value = s.library_id;
      getApiClient().setLibrary(libraryId.value);
      Object.assign(memory, parseMemory(device.read(storage())));
    }
    revision.value = Math.max(revision.value, s.catalog_revision);
  }
  function schedule() {
    clearTimeout(timer);
    const now = performance.now();
    operations.value = operations.value.filter((op) => (deadlines.get(op.id) ?? 0) > now);
    const wait = Math.min(...operations.value.map((op) => deadlines.get(op.id)! - now));
    if (Number.isFinite(wait)) timer = setTimeout(schedule, Math.ceil(wait));
    else if (pendingDeletes.value) timer = setTimeout(() => invalidate(), 1200);
  }
  function syncOperations(s: Directory, start: number, seq: number) {
    if (seq < operationSeq) return;
    operationSeq = seq;
    pendingDeletes.value = s.pending_delete_count;
    operations.value = s.operations;
    for (const op of s.operations) {
      const end = start + Date.parse(op.expires_at) - Date.parse(s.server_time);
      deadlines.set(op.id, Math.min(end, deadlines.get(op.id) ?? Infinity));
    }
    for (const id of deadlines.keys())
      if (!s.operations.some((op) => op.id === id)) deadlines.delete(id);
    schedule();
  }
  async function readDirectory(state: 'active' | 'archived') {
    for (let attempt = 0; attempt < 4; attempt++) {
      const seq = ++requestSeq,
        start = performance.now();
      const epoch = readEpoch;
      const data = await getApiClient().listProjects(state);
      if (revoked || !device.live()) throw new Error('当前访问已失效');
      if (epoch !== readEpoch || seq < (loaded.get(state) ?? 0)) return;
      check(data);
      if (state === 'active' && !attempted && device.admin) {
        await migratePositions(data);
        if (revoked || epoch !== readEpoch || !device.live()) return;
      }
      if (data.catalog_revision < revision.value) continue;
      if (seq < (loaded.get(state) ?? 0)) return;
      loaded.set(state, seq);
      loadedAt.set(state, data.catalog_revision);
      if (state === 'active') {
        branchSync.value = data.branchSync === true;
        projects.value = data.projects;
      } else archived.value = data.projects;
      syncOperations(data, start, seq);
      return;
    }
    throw new Error('项目列表正在更新，请重试');
  }
  async function refreshArchive() {
    const seq = ++archiveSeq;
    archiveLoading.value = true;
    archiveError.value = '';
    try {
      await refresh('archived');
    } catch (e) {
      if (seq === archiveSeq) archiveError.value = message(e);
    } finally {
      if (seq === archiveSeq) archiveLoading.value = false;
    }
  }
  function message(e: unknown) {
    return e instanceof Error ? e.message : '操作失败，请重试';
  }
  async function readRows(pid: string): Promise<TreeSummary[]> {
    const tree = useTreeStore();
    for (let attempt = 0; attempt < 4; attempt++) {
      const seq = ++requestSeq;
      const data = await getApiClient().listTrees(pid);
      check(data);
      if (data.catalog_revision < revision.value) continue;
      if (seq < (loaded.get(pid) ?? 0))
        return (order.value[pid] ?? []).map((id) => tree.summaries[id]).filter(Boolean);
      loaded.set(pid, seq);
      loadedAt.set(pid, data.catalog_revision);
      order.value[pid] = data.trees.map((t) => t.id);
      tree.cacheRoots(data.trees);
      return data.trees;
    }
    throw new Error('对话列表刚有更新，请重试');
  }
  function invalidate(version?: { library_id: string; catalog_revision: number }) {
    if (revoked) return;
    if (version && libraryId.value && version.library_id !== libraryId.value) {
      reloadLibrary();
      return;
    }
    if (version) revision.value = Math.max(revision.value, version.catalog_revision);
    invalidation.value++;
  }
  async function command(
    action: CatalogCommand,
    version = revision.value,
    replay?: CatalogConditions,
  ) {
    if (revoked || !device.live()) throw new Error('当前访问已失效');
    restartReads();
    const api = getApiClient();
    const conditions = replay ?? {
      revision: version,
      key: createIdempotencyKey('catalog'),
      library: libraryId.value,
    };
    const supersedes =
      action.kind === 'restore_project'
        ? action.id
        : action.kind === 'confirm' && action.impact.action === 'delete_project'
          ? action.impact.project_id
          : null;
    if (supersedes) operations.value = operations.value.filter((o) => o.target_id !== supersedes);
    const start = performance.now();
    try {
      const send = () => api.catalog(action, conditions);
      const res = await send().catch((e) => {
        if (device.legacy && !revoked && e instanceof ApiError && e.code === 'NETWORK_ERROR') return send();
        throw e;
      });
      check(res);
      if (res.catalog_revision === revision.value && res.operation && !res.replayed) {
        const op = res.operation;
        operations.value = operations.value.filter(
          (x) => x.id !== op.id && !(x.kind === 'archive_project' && x.target_id === op.target_id),
        );
        if (op.state === 'open') {
          deadlines.set(op.id, start + Date.parse(op.expires_at) - Date.parse(res.server_time));
          operations.value.push(op);
        }
        schedule();
      }
      if (res.operation?.kind === 'delete_project' && res.operation.state === 'open') {
        archived.value = archived.value.filter((p) => p.id !== res.operation?.target_id);
      }
      return res;
    } catch (e) {
      if (!revoked && e instanceof ApiError && e.code === 'LIBRARY_CHANGED') reloadLibrary();
      throw e;
    } finally {
      invalidate();
    }
  }
  async function undo(id: string) {
    if (undoing.value.has(id)) return;
    undoing.value.add(id);
    try {
      await command({ kind: 'undo', id });
    } catch (e) {
      pushToast(message(e), { variant: 'danger' });
    } finally {
      undoing.value.delete(id);
    }
  }
  async function impact(kind: ImpactKind, id: string) {
    const view = await getApiClient().impact(kind, id);
    check(view);
    return view;
  }
  async function exportProject(id: string) {
    const data = await getApiClient().exportProject(id);
    if (revoked || !device.live()) throw new DOMException('导出已失效', 'AbortError');
    if (
      data.kind !== 'project' ||
      data.export_version !== 4 ||
      data.project.id !== id ||
      !Array.isArray(data.trees)
    )
      throw new Error('项目文件不完整');
    return data;
  }
  return {
    libraryId,
    branchSync,
    current,
    currentId,
    projects,
    archived,
    archiveOpen,
    archiveError,
    archiveLoading,
    order,
    revision,
    operations,
    pendingDeletes,
    undoing,
    invalidation,
    list,
    isCurrent: (key: string) => loadedAt.get(key) === revision.value,
    restartReads,
    readGeneration: () => readEpoch,
    readKey,
    check,
    refresh,
    refreshArchive,
    command,
    impact,
    undo,
    remember,
    invalidate,
    exportProject,
    recent: (id: string) => memory.recent[id],
    last: () => memory.last,
    revoke,
    dispose: () => clearTimeout(timer),
  };
});
