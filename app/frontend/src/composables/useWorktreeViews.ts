import { computed, onScopeDispose, ref, shallowRef, watch, type Ref } from 'vue';
import { useTreeStore } from '@/stores/tree';
import { ApiError } from '@/lib/errorMessages';
import { useDevelopment,directoryKey, type WorktreeView} from '@/lib/development';
import { canOpenFileInSidebar } from '@/engine/runDetails';
import type { Project } from '@/types/api';

// Owned by the window, never by the project catalog or the message composer.
export function useWorktreeViews(project: Readonly<Ref<Project | undefined>>, selected: Ref<string | undefined> = ref()) {
const {files} = useDevelopment();
  const conversations = useTreeStore();
  const trees = shallowRef<WorktreeView[]>([]);
  const current = computed(() => trees.value.find((t) => t.view_id === selected.value));
  const base = computed(() => project.value?.development);
  const viewing = computed(() => {
    const tree = current.value;
    const original = project.value;
    if (!tree?.view_id || !original?.development) return original;
    return {
      ...original,
      development: { ...original.development, path: tree.path, view_id: tree.view_id },
    };
  });
  const at = (path: string) => trees.value.find((t) => directoryKey(t.path) === directoryKey(path));
  function select(path?: string) {
    if (!path || (base.value && directoryKey(path) === directoryKey(base.value.path))) {
      selected.value = undefined;
      return true;
    }
    const tree = at(path);
    if (!tree?.view_id) return false;
    selected.value = tree.view_id;
    return true;
  }

  // Only absolute tool locations can identify a sibling. Relative paths keep
  // their original meaning, even while the user is browsing another tree.
  function locate(path: string) {
    if (!base.value) return;
    if (!/^(?:\/|[a-z]:[\\/])/i.test(path))
      return canOpenFileInSidebar(path) ? { path, tree: undefined } : undefined;
    const key = directoryKey(path);
    const roots = [base.value, ...trees.value.filter((t) => t.view_id)]
      .filter((t) => key.startsWith(directoryKey(t.path) + '/'))
      .sort((a, b) => b.path.length - a.path.length);
    const root = roots[0];
    if (!root) return;
    let relative = path.slice(root.path.length + 1);
    if (/^[a-z]:/i.test(path)) relative = relative.replaceAll('\\', '/');
    if (canOpenFileInSidebar(relative))
      return { path: relative, tree: root === base.value ? undefined : root };
  }

  let controller: AbortController | undefined;
  let pending: Promise<void> | undefined;
  let scheduled: ReturnType<typeof setTimeout> | undefined;
  let running = false;
  let due = Infinity;
  let generation = 0;
  const revision = ref(0);
  const unavailable = ref(false);
  function reset() {
    generation++;
    controller?.abort();
    controller = undefined;
    pending = undefined;
    clearTimeout(scheduled);
    scheduled = undefined;
    running = false;
    due = Infinity;
    trees.value = [];
    unavailable.value = false;
  }
  watch(() => base.value?.id, reset, { flush: 'sync' });
  function resume() {
    if (!document.hidden && (running || trees.value.length)) void refresh();
  }
  document.addEventListener('visibilitychange', resume);
  onScopeDispose(() => {
    document.removeEventListener('visibilitychange', resume);
    reset();
  });

  function apply(views: WorktreeView[], fromPanel = false) {
    unavailable.value = false;
    if (selected.value && !views.some((tree) => tree.view_id === selected.value)) selected.value = undefined;
    if (JSON.stringify(views) === JSON.stringify(trees.value)) return;
    trees.value = views;
    if (!fromPanel) revision.value++;
  }
  function fromPanel(views: WorktreeView[]) {
    if (current.value) return;
    controller?.abort();
    pending = undefined;
    apply(views, true);
  }
  async function fetchViews(original: Project, signal: AbortSignal) {
    try {
      const { views } = await files<{ views: WorktreeView[] }>(original, 'worktrees', {}, signal);
      if (signal.aborted || !views) return;
      apply(views);
    } catch (error) {
      // A failed probe does not prove removal. Keep the original view and drafts.
      if (
        !signal.aborted &&
        error instanceof ApiError &&
        ['PATH_UNAVAILABLE', 'DIRECTORY_CHANGED'].includes(error.code)
      )
        unavailable.value = true;
    }
  }
  function refresh() {
    const original = project.value;
    if (!original?.development || original.state !== 'active') return;
    if (pending) return pending;
    controller = new AbortController();
    const { signal } = controller;
    pending = fetchViews(original, signal).finally(() => {
      if (!signal.aborted) pending = undefined;
    });
    return pending;
  }

  // Keep this independent of whether a particular answer bubble is mounted.
  // Worktree lists are cheap compared with refreshing every tree's git status.
  function schedule(delay = 400) {
    if (!base.value || due <= Date.now() + delay) return;
    clearTimeout(scheduled);
    due = Date.now() + delay;
    const epoch = generation;
    scheduled = setTimeout(async () => {
      due = Infinity;
      if (pending) await pending;
      if (epoch !== generation) return;
      if (!document.hidden) await refresh();
      if (running) schedule(4000);
    }, delay);
  }
  watch(
    () => {
      const item = project.value;
      if (!item?.development) return '';
      return conversations
        .rootsFor(item.id)
        .flatMap((root) => {
          const detail = conversations.treeDetailsById[root.id];
          return (detail?.branches ?? [root.root])
            .map((branch) => branch.active_run?.run_id)
            .filter(Boolean);
        })
        .join(',');
    },
    (ids, old) => {
      running = !!ids;
      if (running || old) schedule(0);
    },
    { immediate: true },
  );
  return {
    trees,
    current,
    viewing,
    at,
    select,
    locate,
    refresh,
    revision,
    unavailable,
    schedule,
    fromPanel,
  };
}
