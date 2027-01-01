import { computed } from 'vue';
import { CHATS, pageSize } from '@/engine/catalog';
import type { Owner } from '@/remote/deviceDirectory';
import { useProjectStore, useTreeStore } from '@/stores';
import { useFlatRows } from './useFlatRows';

export function useBranchRows(pid: string, owner?: Owner) {
  const trees = useTreeStore(owner?.source.pinia);
  const projects = useProjectStore(owner?.source.pinia);
  const flat = useFlatRows(pid, owner?.source.pinia);
  const showFlat = computed(
    () => !(projects.aggregate?.treeMode ?? projects.treeMode) && !!projects.flatPages[pid],
  );
  const state = computed(() =>
    owner
      ? { open: owner.source.open.has(pid), limit: owner.source.limits[pid] ?? pageSize(pid) }
      : projects.sidebar.projects[pid],
  );
  const roots = computed(() => {
    const rows = trees.rootsFor(pid);
    return pid === CHATS ? rows.filter((t) => t.id !== projects.chatDraftId) : rows;
  });
  const flatRows = computed(() => [
    ...flat.value.pending,
    ...flat.value.rows.slice(0, state.value.limit),
  ]);
  const visibleRoots = computed(() => roots.value.slice(0, state.value.limit));
  return { flat, showFlat, state, roots, flatRows, visibleRoots };
}
