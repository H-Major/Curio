import { computed, inject, provide, ref, watch, type InjectionKey, type Ref } from 'vue';
import { useBranchStore, useProjectStore, useSettingsStore } from '@/stores';
import { useTimelineStore } from '@/stores/timeline';
import { useAuthStore } from '@/stores/auth';
import { useWorktreeViews } from './useWorktreeViews';
import { useSidebarSwipe } from '@/composables/useSidebarSwipe';

export type RightTab = 'materials' | 'files' | 'terminal' | 'git';

const key: InjectionKey<ReturnType<typeof createSidebar>> = Symbol('rightSidebar');

interface OpeningGesture {
  enabled: () => boolean;
  viewportWidth: Readonly<Ref<number>>;
}

function createSidebar(
  mobile: Readonly<Ref<boolean>>,
  closeLeft?: () => void,
  gesture?: OpeningGesture,
) {
  const settings = useSettingsStore();
  const projects = useProjectStore();
  const branches = useBranchStore();
  const auth = useAuthStore();
  const timelines = useTimelineStore();
  const active = ref<RightTab>('materials');
  const drawer = ref(false);
  const expanded = ref(false);
  const pendingFile = ref<{ path: string; seq: number; view?: string } | null>(null);
  let fileSeq = 0;
  const project = computed(() => {
    if (auth.view?.state !== 'authenticated' || auth.view.user.role !== 'admin') return;
    const id = branches.activeSession?.project ?? projects.currentId;
    const item = projects.projects.find((p) => p.id === id);
    if (item?.development && item.state === 'active') return item;
    const folder = timelines.workspaces[branches.currentBranchId ?? ''];
    if (!folder || (item && item.id !== folder.project_id)) return;
    return {
      ...(item ?? {
        id: folder.project_id,
        title: '对话工作目录',
        state: 'active' as const,
        archived_at: null,
        created_at: '',
        updated_at: '',
        tree_count: 1,
        branch_count: 1,
      }),
      development: folder,
    };
  });
  const worktrees = useWorktreeViews(project);
  const showToggle = computed(
    () => !mobile.value || (!!project.value && !branches.activeSession && !!branches.currentBranchId),
  );
  const open = computed(() =>
    mobile.value ? drawer.value : settings.localPrefs.materialsDrawerOpen,
  );
  // 直接关闭全宽侧栏时，面板保留全宽滑出，对话和导航立即开始恢复。
  const coversConversation = computed(() => !mobile.value && open.value && expanded.value);
  function change(visible: boolean) {
    if (mobile.value) {
      if (visible) closeLeft?.();
      drawer.value = visible;
    } else {
      settings.setMaterialsDrawerOpen(visible);
    }
  }
  const swipe = gesture
    ? useSidebarSwipe(
        () => mobile.value && !open.value && gesture.enabled(),
        () => open.value,
        () => gesture.viewportWidth.value,
        change,
        undefined,
        'right',
      )
    : undefined;
  if (gesture && swipe) watch(gesture.viewportWidth, swipe.cancel, { flush: 'sync' });
  function setExpanded(value: boolean) {
    if (value && (mobile.value || !open.value)) return;
    expanded.value = value;
  }
  function toggleExpanded() {
    setExpanded(!expanded.value);
  }
  function resetExpanded() {
    expanded.value = false;
  }
  function show(tab: RightTab) {
    active.value = tab;
    if (!open.value) change(true);
  }
  function showProjectFiles() {
    worktrees.select();
    show('files');
  }
  function openFile(path: string) {
    const file = worktrees.locate(path);
    if (!file || !worktrees.select(file.tree?.path)) return;
    pendingFile.value = { path: file.path, seq: ++fileSeq, view: file.tree?.view_id ?? undefined };
    show('files');
  }
  function clearPendingFile(seq?: number) {
    if (seq === undefined || pendingFile.value?.seq === seq) pendingFile.value = null;
  }
  watch(mobile, () => {
    drawer.value = false;
    expanded.value = false;
  });
  watch(
    () => project.value?.development?.id,
    (binding) => {
      pendingFile.value = null;
      active.value =
        binding && project.value?.development?.environment !== 'Curio' ? 'git' : 'materials';
    },
    { immediate: true },
  );
  return {
    active,
    open,
    expanded,
    coversConversation,
    project,
    worktrees,
    showProjectFiles,
    pendingFile,
    showToggle,
    swipe,
    show,
    openFile,
    clearPendingFile,
    change,
    setExpanded,
    toggleExpanded,
    resetExpanded,
  };
}

export function provideRightSidebar(
  mobile: Readonly<Ref<boolean>>,
  closeLeft?: () => void,
  gesture?: OpeningGesture,
) {
  const sidebar = inject(key, null) ?? createSidebar(mobile, closeLeft, gesture);
  provide(key, sidebar);
  return sidebar;
}

export const useRightSidebar = () => inject(key, null);
