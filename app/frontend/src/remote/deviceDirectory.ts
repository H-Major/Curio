import {
  computed,
  inject,
  markRaw,
  onScopeDispose,
  reactive,
  ref,
  shallowReactive,
  watch,
  type InjectionKey,
  type Ref,
} from 'vue';
import type { Pinia } from 'pinia';
import { getApiClient } from '@/api/transport';
import { endpointFor } from './scope';
import { recoverRead } from '@/lib/readRecovery';
import { CHATS, listState, pageSize } from '@/engine/catalog';
import { useProjectStore, useTreeStore, useRunStore } from '@/stores';
import type { BranchNodeSummary, Project } from '@/types/api';
import { useFlatRows } from '@/composables/useFlatRows';
import type { CatalogActions } from '@/composables/useCatalogActions';
import type { WorkspaceNavigation } from '@/composables/workspaceNavigation';
import type { ConnectionLight } from './controller';
import type { Activity } from './scope';

export interface Machine {
  id: string;
  name: string;
  light: ConnectionLight;
  activity?: Activity;
  legacy?: boolean;
}

interface Workspace {
  pinia: Pinia;
  admin: Readonly<Ref<boolean>>;
  navigation: WorkspaceNavigation;
  actions: CatalogActions;
  createTree: (id: string) => void;
  select: (id: string) => void;
  rename: (node: BranchNodeSummary) => void;
  remove: (node: BranchNodeSummary, event: MouseEvent) => void;
  openChild: (tree: string, parent: string, draft: string) => void;
  closeDrawer: () => void;
}

export function directorySource(workspace: Workspace, generation: number) {
  const { pinia } = workspace;
  const projects = useProjectStore(pinia);
  const trees = useTreeStore(pinia);
  const runs = useRunStore(pinia);
  const flat = useFlatRows(CHATS, pinia);
  return markRaw({
    ...workspace,
    generation,
    projects,
    trees,
    runs,
    flat,
    expanded: reactive(new Set<string>()),
    open: reactive(new Set<string>()),
    limits: reactive<Record<string, number>>({}),
  });
}
export type Source = ReturnType<typeof directorySource>;
export type Owner = { machine: Machine; source: Source; key: string };
export type ChatRow = ReturnType<typeof useFlatRows>['value']['rows'][number];

export function deviceDirectory(
  enabled: Readonly<Ref<boolean>>,
  machines: Readonly<Ref<Machine[]>>,
  current: Ref<string>,
  activate: (id: string) => void,
  choose: (event: MouseEvent, action: 'project' | 'chat') => void,
) {
  let generation = 0;
  const visible = ref(!document.hidden);
  function visibility() {
    visible.value = !document.hidden;
  }
  const sources = shallowReactive(new Map<string, Source>());
  const view = reactive({
    outer: listState(null, true),
    chats: listState(null, true, CHATS),
    treeMode: false,
    scroll: 0,
    projectOrder: [] as string[],
  });
  const owners = computed(() =>
    machines.value.flatMap((machine) => {
      const source = sources.get(machine.id);
      if (!source?.projects.libraryId) return [];
      return [
        {
          machine,
          source,
          key: JSON.stringify([machine.id, source.projects.libraryId, source.generation]),
        },
      ];
    }),
  );
  function register(id: string, workspace: Workspace) {
    if (!sources.size) document.addEventListener('visibilitychange', visibility);
    const source = directorySource(workspace, ++generation);
    sources.set(id, source);
    const { projects, runs } = source;
    const online = computed(() => machines.value.find((m) => m.id === id)?.light === '已连接');
    const available = computed(
      () => enabled.value && online.value && visible.value && sources.get(id) === source,
    );
    watch(
      () => (enabled.value ? view.treeMode : undefined),
      (mode) => {
        projects.aggregate =
          mode === undefined ? undefined : { treeMode: mode, limits: source.limits };
      },
      { immediate: true, flush: 'sync' },
    );
    // Every source contributes at most the global limit. Keep already-read
    // rows when another machine supplies the rest of a page.
    source.limits[CHATS] = pageSize(CHATS);
    watch(
      () => view.chats.limit,
      (limit) => {
        if (limit <= pageSize(CHATS)) source.limits[CHATS] = pageSize(CHATS);
      },
    );
    // A restored remote tab may never have opened a directory. Its authorized
    // workspace already carries the library ID needed for activity-only WS.
    const endpoint = endpointFor(workspace.pinia);
    if (endpoint)
      watch(
        [online, visible, current],
        ([connected, shown, selected]) => {
          if (!connected || !shown || selected === id || sources.get(id) !== source) return;
          getApiClient(workspace.pinia).setLibrary(endpoint.library);
          runs.initWs();
        },
        { immediate: true },
      );
    // A background workspace may never have been activated. Only read its
    // directory and subscribe to lightweight events; never open a conversation.
    watch(
      [available, () => projects.invalidation, current],
      async ([ready], previous, cleanup) => {
        if (!ready || current.value === id) return;
        let live = true;
        cleanup(() => {
          live = false;
        });
        try {
          if (!projects.libraryId || !projects.isCurrent('active') || previous[0] === false)
            await recoverRead(
              () => projects.refresh(),
              () => live && available.value,
            );
          if (!endpoint && live && projects.libraryId && !document.hidden) runs.initWs();
        } catch {
          /* Existing source stays visible until the next recovery event. */
        }
      },
      { immediate: true },
    );
    watch(
      [
        available,
        () => projects.libraryId,
        () => projects.hasChats,
        () => projects.pageRequest(CHATS).key,
      ],
      ([ready, library, chats], _, cleanup) => {
        let live = true;
        cleanup(() => {
          live = false;
        });
        if (
          ready &&
          library &&
          (chats || projects.order[CHATS]?.length) &&
          !projects.rowsReady(CHATS)
        )
          void recoverRead(
            () => projects.list(CHATS),
            () => live && available.value,
          ).catch(() => {});
      },
      { immediate: true },
    );
    onScopeDispose(() => {
      if (sources.get(id) === source) sources.delete(id);
      if (!sources.size) document.removeEventListener('visibilitychange', visibility);
    });
  }
  function valid(owner: Owner) {
    return (
      enabled.value &&
      owners.value.some(
        (o) => o.key === owner.key && o.source === owner.source && o.machine.light === '已连接',
      )
    );
  }
  function run(owner: Owner, fn: (source: Source) => void) {
    if (!valid(owner)) return false;
    if (current.value !== owner.machine.id) {
      sources.get(current.value)?.closeDrawer();
      activate(owner.machine.id);
    }
    if (!valid(owner)) return false;
    fn(owner.source);
    return true;
  }
  function resize(more: boolean, pid?: string) {
    const state = pid === CHATS ? view.chats : view.outer;
    state.limit = more ? state.limit + pageSize(pid) : pageSize(pid);
  }
  function toggleMode() {
    view.treeMode = !view.treeMode;
    view.chats.limit = pageSize(CHATS);
    for (const source of sources.values()) {
      for (const pid of Object.keys(source.limits)) source.limits[pid] = pageSize(pid);
    }
  }
  return markRaw({
    enabled,
    view,
    current,
    machines,
    owners,
    register,
    valid,
    run,
    choose,
    resize,
    toggleMode,
  });
}
export type DeviceDirectory = ReturnType<typeof deviceDirectory>;
export const rowOwner: InjectionKey<Owner> = Symbol('device row');
export const useRowOwner = () => inject(rowOwner, undefined);

// Each source owns its ordering, including the position of legacy rows
// without a use timestamp. Only compare the heads, never local ranks.
function mergeSources<T extends { owner: Owner; used?: string }>(sources: T[][]) {
  const cursors = sources.map((rows) => ({ rows, index: 0 })).filter((c) => c.rows.length);
  const result: T[] = [];
  while (cursors.length) {
    let best = 0;
    for (let i = 1; i < cursors.length; i++) {
      const { rows, index } = cursors[i];
      const a = rows[index],
        b = cursors[best].rows[cursors[best].index];
      const time = (a.used ?? '').localeCompare(b.used ?? '');
      if (time > 0 || (!time && a.owner.machine.id < b.owner.machine.id)) best = i;
    }
    const cursor = cursors[best];
    result.push(cursor.rows[cursor.index++]);
    if (cursor.index === cursor.rows.length) cursors.splice(best, 1);
  }
  return result;
}

export function mergedProjects(owners: Owner[], order: string[] = []) {
  const rows = mergeSources(
    owners.map((owner) =>
      owner.source.projects.projects.map((project) => ({
        owner,
        project,
        used: project.used_at ?? project.created_at,
        orderKey: JSON.stringify([owner.key, project.id, project.used_at]),
      })),
    ),
  );
  // A merged page has no shared library to write to. Keep moved rows in this
  // view only. New arrivals and newly used projects keep their natural slots.
  if (!order.length) return rows;
  const byKey = new Map(rows.map(row => [row.orderKey, row]));
  const sorted = order.flatMap(key => byKey.get(key) ?? []);
  const ranked = new Set(sorted);
  let index = 0;
  return rows.map(row => ranked.has(row) ? sorted[index++] : row);
}
export function mergedChats(owners: Owner[], treeMode: boolean) {
  let total = 0;
  const rows = owners.map((owner) => {
    const { trees, projects, flat } = owner.source;
    if (!treeMode && projects.flatPages[CHATS]) {
      const stamps = new Map(
        projects.flatPages[CHATS].rows.map((r) => [r.draft_id ?? r.branch_id, r.used_at]),
      );
      total += flat.value.total;
      return [...flat.value.pending, ...flat.value.rows].map((row) => ({
        owner,
        row,
        used: stamps.get(row.key) ?? ('node' in row ? row.node.created_at : undefined),
      }));
    }
    const roots = trees.rootsFor(CHATS).filter((t) => t.id !== projects.chatDraftId);
    total += roots.length;
    return roots.map((tree) => ({
      owner,
      row: { node: tree.root, key: tree.root.id } as ChatRow,
      used: tree.used_at ?? tree.created_at,
    }));
  });
  return { rows: mergeSources(rows), total };
}

// Remote WS snapshots go to the endpoint, local ones to the run store.
export function useWorkspaceActivity() {
  const endpoint = endpointFor();
  const runs = useRunStore();
  return computed(() => endpoint?.activity.value ?? runs.machineActivity);
}

export function projectActivity(
  project: Project,
  activity: Activity | undefined,
  displayed: Ref<ReadonlyMap<string, BranchNodeSummary>>,
) {
  // Project totals also cover branches outside the loaded page.
  let failed = project.unread_danger_count ?? 0;
  let completed = project.unread_completed_count ?? 0;
  if (failed || completed) {
    for (const node of displayed.value.values()) {
      if (node.unread === 'danger') failed--;
      if (node.unread === 'completed') completed--;
    }
  }
  return {
    pending_approval: Object.entries(activity?.running ?? {}).some(
      ([id, run]) =>
        run.project_id === project.id && run.pending_approval && !displayed.value.has(id),
    ),
    unread_failed: failed > 0,
    unread_completed: completed > 0,
  };
}

export function taskSignal(a?: Partial<Activity>, hideGenerating = false) {
  if (a?.pending_approval) return { label: '待审批', kind: 'approval' };
  if (a?.generating && !hideGenerating) return { label: '正在生成', kind: 'running' };
  if (a?.unread_failed) return { label: '未读失败或中断', kind: 'danger' };
  if (a?.unread_completed) return { label: '未读完成', kind: 'unread' };
}
