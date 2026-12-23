import { ref, type Ref } from 'vue';
import { listLimit, listState, pageSize, type SidebarList } from '@/engine/catalog';
import { useDevicePreferences, validId } from '@/lib/devicePreferences';

interface Lists {
  outer: SidebarList;
  projects: Record<string, SidebarList>;
}

const defaults = (): Lists => ({ outer: listState(null, true), projects: {} });

export function useSidebarLists(library: Ref<string>) {
  const device = useDevicePreferences();
  const sidebar = ref(defaults());
  const key = () => 'curio.sidebarLists.v1.' + library.value;
  function restore() {
    sidebar.value = defaults();
    if (!library.value) return;
    try {
      const saved = JSON.parse(device.read(key()) ?? 'null');
      sidebar.value.outer = listState(saved?.outer, true);
      for (const [id, state] of Object.entries(saved?.projects ?? {})) {
        if (
          (validId(id) || id === 'default') &&
          state &&
          typeof state === 'object' &&
          'open' in state &&
          typeof state.open === 'boolean'
        )
          sidebar.value.projects[id] = listState(state);
      }
    } catch {
      // Continue with defaults if storage is unavailable or damaged.
    }
  }
  function save() {
    if (library.value) device.write(key(), JSON.stringify(sidebar.value));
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
    const state = group(pid);
    state.open = !state.open;
    save();
  }
  function resizeList(more: boolean, pid?: string) {
    const state = group(pid);
    state.limit = more ? state.limit + pageSize : pageSize;
    save();
  }
  function clamp(count: number, pid?: string) {
    const state = pid ? sidebar.value.projects[pid] : sidebar.value.outer;
    if (state && state.limit > listLimit(count)) {
      state.limit = listLimit(count);
      save();
    }
  }
  function reveal(pid: string, projectRank: number, rootRank: number) {
    const outer = group();
    const inner = group(pid);
    outer.open = inner.open = true;
    outer.limit = Math.max(outer.limit, listLimit(projectRank));
    inner.limit = Math.max(inner.limit, listLimit(rootRank));
    save();
  }
  return { sidebar, initial, restore, toggleList, resizeList, clamp, reveal };
}
