import { getActivePinia } from 'pinia';
import { recoverRead } from '@/lib/readRecovery';
import { computed, ref } from 'vue';
import { defineStore } from 'pinia';
import { getApiClient, type WorkspaceReads } from '@/api/transport';
import { createIdempotencyKey } from '@/api/idempotency';
import { ApiError } from '@/api/errors';
import { CHATS, pageSize } from '@/engine/catalog';
import type {
  ArchivedChat,
  CatalogCommand,
  CatalogConditions,
  CatalogOperation,
  CatalogSnapshot,
  Directory,
  FlatPage,
  ImpactKind,
  Project,
  TreeSummary,
  TreeList,
} from '@/types/api';
import { initialSidebarHint, sidebarLibraryKey, useSidebarLists } from '@/composables/useSidebarLists';
import type { WsBranchUnreadEvent, WsCatalogChangedEvent, WsSidebarUsedEvent } from '@/types/ws';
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
  const pinia=getActivePinia();
  const device = useDevicePreferences(pinia);
  const projects = ref<Project[]>([]),
    archived = ref<Project[]>([]);
  const archivedChats = ref<ArchivedChat[]>([]);
  const hasChats = ref(false);
  const chatDraftId = ref<string>();
  function hasGroup(pid: string) {
    return pid === CHATS || projects.value.some((p) => p.id === pid);
  }
  const voiceHint = ref<Directory['voice']>();
  const branchSync = ref(false);
  const libraryId = ref(''),
    revision = ref(0),
    currentId = ref('');
  const current = computed(() => projects.value.find((p) => p.id === currentId.value));
  function developmentTarget() {
    const id = current.value?.development?.id;
    return id ? { development_id: id } : {};
  }
  const order = ref<Record<string, string[]>>({});
  const lists = useSidebarLists(libraryId);
  // The merged view owns its own display limits. Reuse the same directory
  // cache and in-flight requests without changing saved single-machine limits.
  const aggregate = ref<{ treeMode: boolean; limits: Record<string, number> }>();
  function noteUsage(event: Omit<WsSidebarUsedEvent, 'type'>) {
    const project = projects.value.find(p => p.id === event.project_id);
    const tree = useTreeStore(pinia).summaries[event.tree_id];
    const row = flatPages.value[event.project_id]?.rows.find(
      r => (r.draft_id ?? r.branch_id) === event.item_id,
    );
    for (const target of [project, tree, row]) {
      if (target && (!target.used_at || target.used_at < event.used_at))
        target.used_at = event.used_at;
    }
  }
  const flatPages = ref<Record<string, FlatPage>>({});
  const locate = ref<{ pid: string; id: string }>();
  const flatNodes = computed(() => {
    const nodes = new Map<string, FlatPage['branches'][number]>();
    for (const [pid, page] of Object.entries(flatPages.value)) {
      const members = new Set(order.value[pid]);
      for (const node of page.branches) if (members.has(node.tree_id)) nodes.set(node.id, node);
    }
    return nodes;
  });
  const draftRoots = ref<Record<string, boolean | undefined>>({});
  const hintSeq = new Map<string, number>();
  const rowEpoch = ref<Record<string, number>>({});
  const rowLoaded = new Map<string, number>();
  const invalidatedAt = new Map<string, number>();
  let notifiedRevision = 0;

  function expireRows(pid: string) {
    rowEpoch.value[pid] = (rowEpoch.value[pid] ?? 0) + 1;
  }
  function expireLists(version?: number) {
    for (const id of [...projects.value.map((p) => p.id), CHATS]) {
      if (version !== undefined) invalidatedAt.set(id, version);
      expireRows(id);
    }
  }
  function toggleList(pid?: string) {
    lists.toggleList(pid);
    if (pid && lists.sidebar.value.projects[pid].open) expireRows(pid);
  }
  function reveal(pid: string, tid?: string, item?: string) {
    locate.value = undefined;
    if (aggregate.value) return;
    let rank = 0;
    if (tid && tid !== chatDraftId.value) {
      if (lists.treeMode.value) rank = (order.value[pid]?.indexOf(tid) ?? -1) + 1;
      else {
        const id = item ?? useTreeStore(pinia).summaries[tid]?.root_branch_id;
        if (id) {
          rank =
            (flatPages.value[pid]?.rows.findIndex((r) => (r.draft_id ?? r.branch_id) === id) ??
              -1) + 1;
          if (!rank && !id.startsWith('new-')) locate.value = { pid, id };
        }
      }
    }
    lists.reveal(pid, projects.value.findIndex((p) => p.id === pid) + 1, rank);
  }
  function toggleTreeMode() {
    locate.value = undefined;
    lists.toggleTreeMode();
  }
  function resizeList(more: boolean, pid?: string) {
    if (pid && locate.value?.pid === pid) locate.value = undefined;
    lists.resizeList(more, pid);
  }
  function pageRequest(pid: string) {
    const limit = (aggregate.value?.treeMode ?? lists.treeMode.value)
      ? 0
      : (aggregate.value?.limits[pid] ?? lists.sidebar.value.projects[pid]?.limit ?? pageSize(pid));
    const target = !aggregate.value && locate.value?.pid === pid ? locate.value.id : undefined;
    return { limit, target, key: [rowEpoch.value[pid] ?? 0, limit, target].join('/') };
  }
  const archiveOpen = ref(false),
    archiveUnavailable = ref(false),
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
  function refresh(state: 'active' | 'archived' = 'active', initial?: WorkspaceReads | 'startup') {
    return sharedDirectory(state, readKey(), () => readDirectory(state, initial));
  }
  function list(pid: string) {
    return sharedRows(pid, readKey() + '/' + pageRequest(pid).key, () => readRows(pid));
  }
  const memory: Memory = { recent: {} };
  const loaded = new Map<string, number>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let archiveSeq = 0,
    operationSeq = 0,
    requestSeq = 0;
  const deadlines = new Map<string, number>();
  function storage() {
    return 'curio.catalog.' + libraryId.value;
  }
  function parseMemory(raw: string | Memory | null) {
    const result: Memory = { recent: {} };
    try {
      const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
      const id = validId;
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
    } catch {
      /* Keep damaged or unreadable storage out of routing. */
    }
    return result;
  }
  function remember(pid: string, position?: Position) {
    if (revoked || !device.live() || !libraryId.value) return;
    if (!currentId.value) {
      // Opening New chat leaves the usual project expanded in the sidebar.
      const recent = memory.last;
      const initial = recent && hasGroup(recent) ? recent : projects.value[0]?.id;
      lists.initial(pid === CHATS ? (initial ?? CHATS) : pid);
    }
    currentId.value = pid;
    if (pid !== CHATS) memory.last = pid;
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
    voiceHint.value = undefined;
    restartReads();
    archiveSeq++;
    deadlines.clear();
    undoing.value.clear();
    pendingDeletes.value = revision.value = 0;
    archiveUnavailable.value = false;
    archiveOpen.value = archiveLoading.value = false;
    delete memory.last;
    memory.recent = {};
    clearTimeout(timer);
    projects.value = [];
    archived.value = [];
    archivedChats.value = [];
    hasChats.value = false;
    chatDraftId.value = undefined;
    operations.value = [];
    branchSync.value = false;
    currentId.value = libraryId.value = '';
    order.value = {};
    flatPages.value = {};
    locate.value = undefined;
    rowLoaded.clear();
    hintSeq.clear();
    invalidatedAt.clear();
    notifiedRevision = 0;
    draftRoots.value = {};
    rowEpoch.value = {};
    lists.restore();
    loaded.clear();
    loadedAt.clear();
  }
  function check(s: CatalogSnapshot) {
    if (revoked || !device.live()) throw new Error('当前访问已失效');
    if (!s.library_id || !Number.isFinite(s.catalog_revision))
      throw new Error('数据加载异常，请重新加载');
    if (libraryId.value && libraryId.value !== s.library_id) {
      reloadLibrary(pinia);
      throw new Error('数据已更新，正在重新加载');
    }
    if (!libraryId.value) {
      libraryId.value = s.library_id;
      getApiClient(pinia).setLibrary(libraryId.value);
      device.write(sidebarLibraryKey, libraryId.value);
      Object.assign(memory, parseMemory(device.read(storage())));
      lists.restore();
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
  async function readDirectory(state: 'active' | 'archived', initial?: WorkspaceReads | 'startup') {
    for (let attempt = 0; attempt < 4; attempt++) {
      const early = state === 'active' && !attempt && initial !== 'startup' ? initial : undefined;
      const seq = ++requestSeq,
        start = early?.started ?? performance.now();
      const epoch = readEpoch;
      const opening = !!initial && state === 'active' && !libraryId.value;
      const data = await (early?.directory ??
        getApiClient(pinia).listProjects(state, opening ? initialSidebarHint(pinia) : undefined));
      if (revoked || !device.live()) throw new Error('当前访问已失效');
      if (epoch !== readEpoch || seq < (loaded.get(state) ?? 0)) return;
      check(data);
      if (data.catalog_revision < revision.value) continue;
      if (seq < (loaded.get(state) ?? 0)) return;
      loaded.set(state, seq);
      loadedAt.set(state, data.catalog_revision);
      if (state === 'active') {
        voiceHint.value = data.voice;
        branchSync.value = data.branchSync === true;
        projects.value = data.projects;
        hasChats.value = !!data.has_chats;
        if (!notifiedRevision) notifiedRevision = data.catalog_revision;
        lists.clamp(data.projects.length);
        if (opening) {
          for (const group of data.sidebar ?? []) {
            const pid = group.project_id;
            if (
              !hasGroup(pid) || order.value[pid] || group.library_id !== data.library_id ||
              group.catalog_revision !== data.catalog_revision ||
              !!group.flat === lists.treeMode.value
            ) continue;
            try {
              applyRows(pid, group, seq, rowEpoch.value[pid] ?? 0, undefined, group.partial);
            } catch {
              // A rejected optional page leaves its group eligible for an independent read.
            }
          }
        }
        for (const pid of Object.keys(order.value)) {
          if (!hasGroup(pid)) {
            delete order.value[pid];
            delete flatPages.value[pid];
            rowLoaded.delete(pid);
            loadedAt.delete(pid);
            expireRows(pid);
          }
        }
      } else {
        archived.value = data.projects;
        archivedChats.value = data.archived_chats ?? [];
      }
      syncOperations(data, start, seq);
      return;
    }
    throw new Error('项目列表正在更新，请重试');
  }
  async function refreshArchive() {
    const seq = ++archiveSeq;
    archiveLoading.value = true;
    archiveUnavailable.value = false;
    try {
      await recoverRead(
        () => refresh('archived'),
        () => archiveOpen.value && seq === archiveSeq && device.live(),
      );
    } catch {
      if (seq === archiveSeq) archiveUnavailable.value = true;
    } finally {
      if (seq === archiveSeq) archiveLoading.value = false;
    }
  }
  function message(e: unknown) {
    return e instanceof Error ? e.message : '操作失败，请重试';
  }
  function noteDraftRoot(tid: string, present: boolean | undefined, seq = ++requestSeq) {
    if (seq < (hintSeq.get(tid) ?? 0)) return;
    hintSeq.set(tid, seq);
    draftRoots.value[tid] = present;
  }
  function rowsReady(pid: string) {
    if (rowLoaded.get(pid) !== (rowEpoch.value[pid] ?? 0)) return false;
    const { limit, target } = pageRequest(pid);
    const page = flatPages.value[pid];
    return !limit || (!target && !!page && page.rows.length >= Math.min(limit, page.total));
  }
  async function readRows(pid: string): Promise<TreeSummary[]> {
    const tree = useTreeStore(pinia);
    for (let attempt = 0; attempt < 4; attempt++) {
      const seq = ++requestSeq;
      const epoch = readEpoch;
      const stamp = rowEpoch.value[pid] ?? 0;
      const { limit, target, key } = pageRequest(pid);
      const api = getApiClient(pinia);
      const data = limit ? await api.listTrees(pid, limit, target) : await api.listTrees(pid);
      if (revoked || !device.live()) throw new Error('当前访问已失效');
      if (seq < (loaded.get(pid) ?? 0)) return tree.rootsFor(pid);
      if (epoch !== readEpoch || key !== pageRequest(pid).key) {
        if (!hasGroup(pid)) throw new Error('项目已关闭');
        return list(pid);
      }
      const rows = applyRows(pid, data, seq, stamp, target);
      if (rows) return rows;
    }
    throw new Error('对话列表刚有更新，请重试');
  }
  function applyRows(
    pid: string,
    data: TreeList,
    seq: number,
    stamp: number,
    target?: string,
    partial = false,
  ) {
    const tree = useTreeStore(pinia);
    // Keep the blank root addressable by navigation and draft sync. It
    // never consumes a visible slot or changes the rank of a published chat.
    const rows = data.chat_draft ? [...data.trees, data.chat_draft] : data.trees;
    if (
      data.project_id !== pid ||
      (data.chat_draft &&
        (pid !== CHATS || data.trees.some((t) => t.id === data.chat_draft?.id))) ||
      rows.some(
        (t) =>
          t.project_id !== pid ||
          t.root.tree_id !== t.id ||
          t.root.id !== t.root_branch_id ||
          t.root.parent_branch_id !== null,
      )
    )
      throw new Error('对话列表归属异常，请重试');
    const page = data.flat;
    if (page) {
      const members = new Set(data.trees.map((t) => t.id));
      if (
        page.rows.some((r) => !members.has(r.tree_id)) ||
        page.branches.some((n) => !members.has(n.tree_id))
      )
        throw new Error('会话列表归属异常，请重试');
    }
    check(data);
    if (data.catalog_revision < revision.value) return;
    loaded.set(pid, seq);
    // A first page can render immediately, but only complete membership can
    // authorize navigation, clamp saved limits or migrate legacy expansion.
    if (!partial) {
      loadedAt.set(pid, data.catalog_revision);
      rowLoaded.set(pid, stamp);
    }
    const hints = data.root_child_draft_tree_ids && new Set(data.root_child_draft_tree_ids);
    for (const t of rows) {
      noteDraftRoot(t.id, hints?.has(t.id), seq);
      const from = tree.summaries[t.id]?.project_id;
      if (from && from !== pid && order.value[from]) {
        order.value[from] = order.value[from].filter((id) => id !== t.id);
        if (memory.recent[from]?.treeId === t.id) delete memory.recent[from];
      }
    }
    if (pid === CHATS) chatDraftId.value = data.chat_draft?.id;
    order.value[pid] = rows.map((t) => t.id);
    tree.cacheRoots(rows);
    if (!partial) tree.migrateRoot(pid, rows);
    if (page) flatPages.value[pid] = page;
    else delete flatPages.value[pid];
    if (partial || aggregate.value) return rows;
    if (lists.treeMode.value) lists.clamp(data.trees.length, pid);
    else if (page) {
      if (target && locate.value?.pid === pid && locate.value.id === target) {
        locate.value = undefined;
        const rank = page.rows.findIndex((r) => (r.draft_id ?? r.branch_id) === target) + 1;
        lists.showRank(pid, rank);
      }
      lists.clamp(page.total, pid);
    }
    return rows;
  }
  function invalidate(
    version?: Pick<CatalogSnapshot, 'library_id' | 'catalog_revision'> &
      Partial<Pick<WsCatalogChangedEvent, 'project_ids' | 'tree_ids'>>,
  ) {
    if (revoked) return;
    if (version && libraryId.value && version.library_id !== libraryId.value) {
      reloadLibrary(pinia);
      return;
    }
    if (version) {
      const v = version.catalog_revision;
      const affected = new Set(version.project_ids);
      for (const tid of version.tree_ids ?? []) {
        const pid = useTreeStore(pinia).summaries[tid]?.project_id;
        if (pid) affected.add(pid);
      }
      // HTTP and WS may announce the same commit. A gap invalidates all cached
      // groups, but only mounted groups fetch. A late event may still name new groups.
      const gap = v > notifiedRevision + 1;
      let changed = false;
      if (gap || !affected.size) {
        if (v > notifiedRevision) expireLists(v);
      } else {
        for (const pid of affected) {
          if (Math.max(invalidatedAt.get(pid) ?? 0, loadedAt.get(pid) ?? 0) >= v) continue;
          invalidatedAt.set(pid, v);
          expireRows(pid);
          changed = true;
        }
      }
      if (!changed && v <= notifiedRevision) return;
      notifiedRevision = Math.max(notifiedRevision, v);
      revision.value = Math.max(revision.value, v);
    } else expireLists();
    invalidation.value++;
  }
  async function command(
    action: CatalogCommand,
    version = revision.value,
    replay?: CatalogConditions,
  ) {
    if (revoked || !device.live()) throw new Error('当前访问已失效');
    restartReads();
    const api = getApiClient(pinia);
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
    let change: Parameters<typeof invalidate>[0];
    try {
      const res = await api.catalog(action, conditions);
      check(res);
      const pid =
        action.kind === 'move_tree'
          ? action.to
          : action.kind === 'project_order'
            ? action.moved_project_id
            : (res.tree?.project_id ?? res.operation?.project_id ?? res.project?.id);
      if (!res.replayed && pid)
        change = {
          ...res,
          project_ids: action.kind === 'move_tree' ? [action.from, action.to] : [pid],
          tree_ids: res.tree ? [res.tree.id] : [],
        };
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
      if (!revoked && e instanceof ApiError && e.code === 'LIBRARY_CHANGED') reloadLibrary(pinia);
      throw e;
    } finally {
      invalidate(change);
    }
  }
  const savingOrder = ref(false);
  async function moveProject(from: number, to: number) {
    const previous = projects.value;
    if (savingOrder.value || from === to || !previous[from] || !previous[to]) return;
    const next = previous.slice();
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    savingOrder.value = true;
    projects.value = next;
    const optimistic = projects.value;
    try {
      await command({
        kind: 'project_order',
        ids: next.map(p => p.id),
        moved_project_id: moved.id,
      });
    } catch (e) {
      if (projects.value === optimistic) projects.value = previous;
      if (!revoked) pushToast(message(e), { variant: 'danger' });
    } finally {
      savingOrder.value = false;
    }
  }
  const savingColors = ref(new Set<string>());
  async function setIconColor(project: Project, color: string) {
    const { id, icon_color: previous } = project;
    if (savingColors.value.has(id) || color === previous) return;
    savingColors.value.add(id);
    if (color !== 'random') project.icon_color = color;
    try {
      const result = await command({ kind: 'color_project', id, icon_color: color });
      const current = projects.value.find((p) => p.id === id);
      if (current && result.project && result.catalog_revision === revision.value)
        current.icon_color = result.project.icon_color;
    } catch (e) {
      project.icon_color = previous;
      if (!revoked) pushToast(message(e), { variant: 'danger' });
    } finally {
      savingColors.value.delete(id);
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
    const view = await getApiClient(pinia).impact(kind, id);
    check(view);
    return view;
  }
  async function exportProject(id: string) {
    const data = await getApiClient(pinia).exportProject(id);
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
  function applyBranchUnread(event: WsBranchUnreadEvent) {
    if (revoked || (libraryId.value && event.library_id !== libraryId.value)) return;
    const proj = projects.value.find((p) => p.id === event.project_id);
    if (proj) {
      proj.unread_danger_count = event.project_unread_danger;
      proj.unread_completed_count = event.project_unread_completed;
    }
    const page = flatPages.value[event.project_id];
    const target = page?.branches.find((b) => b.id === event.branch_id);
    if (target) {
      const prevVer = target.event_version ?? 0;
      if (event.event_version > prevVer || (event.event_version === 0 && event.unread === null)) {
        target.event_version = event.event_version;
        target.unread = event.unread;
      } else if (event.event_version === prevVer && event.unread === null) {
        target.unread = null;
      }
      if ('last_visible_status' in event && event.last_visible_status !== undefined) {
        target.last_visible_status = event.last_visible_status;
      }
      if ('active_run' in event && event.active_run !== undefined) {
        target.active_run = event.active_run;
      }
    }
  }

  return {
    libraryId,
    voiceHint,
    branchSync,
    current,
    developmentTarget,
    currentId,
    projects,
    hasGroup,
    hasChats,
    chatDraftId,
    archivedChats,
    archived,
    archiveOpen,
    archiveUnavailable,
    archiveLoading,
    order,
    sidebar: lists.sidebar,
    toggleList,
    aggregate,
    noteUsage,
    treeMode: lists.treeMode,
    toggleTreeMode,
    flatPages,
    locating: computed(() => locate.value?.id),
    flatNodes,
    pageRequest,
    resizeList,
    reveal,
    rowEpoch,
    rowsReady,
    expireLists,
    draftRoots,
    noteDraftRoot,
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
    moveProject,
    savingOrder,
    setIconColor,
    savingColors,
    impact,
    undo,
    remember,
    invalidate,
    applyBranchUnread,
    exportProject,
    recent: (id: string) => memory.recent[id],
    last: () => memory.last,
    revoke,
    dispose: () => clearTimeout(timer),
  };
});
