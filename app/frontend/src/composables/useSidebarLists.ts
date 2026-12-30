import {getActivePinia} from 'pinia';
import { ref, type Ref } from 'vue';
import { CHATS, listLimit, listState, pageSize, type SidebarList } from '@/engine/catalog';
import { useDevicePreferences, validId } from '@/lib/devicePreferences';

interface Lists {
  outer: SidebarList;
  projects: Record<string, SidebarList>;
}

const defaults = (): Lists => ({
  outer: listState(null, true),
  projects: { [CHATS]: listState(null, true, CHATS) },
});

export const sidebarLibraryKey = 'curio.sidebarLibrary';

// This account-scoped pointer only helps select the initial page. The directory
// response always determines the actual library and which preferences apply.
export function initialSidebarHint(pinia=getActivePinia()) {
  const device = useDevicePreferences(pinia);
  const library = device.read(sidebarLibraryKey);
  if (!validId(library)) return 'flat,first';
  const lists = useSidebarLists(ref(library),pinia);
  lists.restore();
  const mode = lists.treeMode.value ? 'tree' : 'flat';
  const { outer, projects } = lists.sidebar.value;
  if (!outer.open) return mode;
  let last: unknown;
  try {
    last = JSON.parse(device.read('curio.catalog.' + library) ?? 'null')?.last;
  } catch {
    // Ignore a damaged navigation preference.
  }
  if (validId(last)) lists.initial(last);
  const ids = Object.keys(projects).filter((id) => id !== CHATS);
  const opened = ids.filter((id) => projects[id].open).slice(0, pageSize());
  if (!ids.length) opened.push('first');
  return [mode, ...opened].join(',');
}

export function useSidebarLists(library: Ref<string>,pinia=getActivePinia()) {
  const device = useDevicePreferences(pinia);
  const sidebar = ref(defaults());
  const treeMode = ref(false);
  const otherLimits: Record<string, number> = {};
  const key = () => 'curio.sidebarLists.v1.' + library.value;
  function restore() {
    sidebar.value = defaults();
    treeMode.value = false;
    for (const id in otherLimits) delete otherLimits[id];
    if (!library.value) return;
    try {
      const saved = JSON.parse(device.read(key()) ?? 'null');
      treeMode.value = saved?.treeMode === true;
      sidebar.value.outer = listState(saved?.outer, true);
      for (const [id, state] of Object.entries(saved?.projects ?? {})) {
        if (
          (validId(id) || id === 'default' || id === CHATS) &&
          state &&
          typeof state === 'object' &&
          'open' in state &&
          typeof state.open === 'boolean'
        ) {
          // Before the switch existed, the stored inner limits counted roots.
          const current = listState(state, false, id);
          const alternate = listState({ limit: saved?.otherLimits?.[id] }, false, id);
          if (typeof saved?.treeMode !== 'boolean')
            [current.limit, alternate.limit] = [alternate.limit, current.limit];
          sidebar.value.projects[id] = current;
          otherLimits[id] = alternate.limit;
        }
      }
    } catch {
      // Continue with defaults if storage is unavailable or damaged.
    }
  }
  function save() {
    if (library.value)
      device.write(
        key(),
        JSON.stringify({ ...sidebar.value, treeMode: treeMode.value, otherLimits }),
      );
  }
  function toggleTreeMode() {
    for (const [id, state] of Object.entries(sidebar.value.projects)) {
      [state.limit, otherLimits[id]] = [otherLimits[id] ?? pageSize(id), state.limit];
    }
    treeMode.value = !treeMode.value;
    save();
  }
  function showRank(pid: string, rank: number) {
    const inner = group(pid);
    if (inner.limit < rank) {
      inner.limit = listLimit(rank, pid);
      save();
    }
  }
  function group(pid?: string) {
    if (!pid) return sidebar.value.outer;
    sidebar.value.projects[pid] ??= listState(null);
    return sidebar.value.projects[pid];
  }
  function initial(pid: string) {
    if (pid && !sidebar.value.projects[pid]) sidebar.value.projects[pid] = listState(null, true);
  }
  function toggleList(pid?: string) {
    if (pid === CHATS) return;
    const state = group(pid);
    state.open = !state.open;
    save();
  }
  function resizeList(more: boolean, pid?: string) {
    const state = group(pid);
    state.limit = more ? state.limit + pageSize(pid) : pageSize(pid);
    save();
  }
  function clamp(count: number, pid?: string) {
    const state = pid ? sidebar.value.projects[pid] : sidebar.value.outer;
    if (state && state.limit > listLimit(count, pid)) {
      state.limit = listLimit(count, pid);
      save();
    }
  }
  function reveal(pid: string, projectRank: number, rootRank: number) {
    const inner = group(pid);
    if (pid !== CHATS) {
      const outer = group();
      outer.open = inner.open = true;
      outer.limit = Math.max(outer.limit, listLimit(projectRank));
    }
    inner.limit = Math.max(inner.limit, listLimit(rootRank, pid));
    save();
  }
  return {
    sidebar,
    treeMode,
    toggleTreeMode,
    showRank,
    initial,
    restore,
    toggleList,
    resizeList,
    clamp,
    reveal,
  };
}
