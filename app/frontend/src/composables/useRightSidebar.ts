import { computed, inject, provide, ref, watch, type InjectionKey, type Ref } from 'vue';
import { useRouter } from 'vue-router';
import { turnCount } from '@/engine/branchSync';
import { useBranchStore, useProjectStore } from '@/stores';
import { useTimelineStore } from '@/stores/timeline';
import { useAuthStore } from '@/stores/auth';
import { useWorktreeViews } from './useWorktreeViews';
import { useSidebarSwipe } from '@/composables/useSidebarSwipe';
import { useSideChats } from './useSideChats';
import { useSidebarTabs, type RightTab } from './useSidebarTabs';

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
  const router = useRouter();
  const onBranch = computed(() => router.currentRoute.value.name === 'branch');
  const projects = useProjectStore();
  const branches = useBranchStore();
  const auth = useAuthStore();
  const timelines = useTimelineStore();
  const expanded = ref(false);
  const pendingFile = ref<{ path: string; seq: number; view?: string; tab: number } | null>(null);
  let fileSeq = 0;
  const currentProject = computed(() => {
    const id = branches.activeSession?.project ?? projects.currentId;
    return projects.projects.find((p) => p.id === id);
  });
  const canUseDirectory = computed(
    () => auth.view?.state === 'authenticated' && auth.view.user.role === 'admin',
  );
  const boundProject = computed(() => {
    if (!canUseDirectory.value) return;
    const item = currentProject.value;
    if (item?.development && item.state === 'active') return item;
  });
  const project = computed(() => {
    if (!canUseDirectory.value) return;
    if (boundProject.value) return boundProject.value;
    const item = currentProject.value;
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
  const scope = computed(() => {
    const session = branches.activeSession;
    const key = [
      projects.libraryId,
      session?.project ?? projects.currentId,
      session || !onBranch.value ? null : branches.currentBranchId,
      project.value?.development?.id,
    ];
    return 'curio.sidebar.tabs.v1.' + JSON.stringify(key);
  });
  const sideScope = computed(
    () =>
      onBranch.value &&
      auth.view?.state === 'authenticated' &&
      auth.view.user.role === 'admin' &&
      !!branches.currentBranchId &&
      !branches.activeSession,
  );
  const sideAllowed = computed(
    () =>
      sideScope.value &&
      (!!branches.currentBranch?.active_run || turnCount(branches.currentBranch ?? undefined) > 0),
  );
  const choices = computed<RightTab[]>(() => {
    const tools: RightTab[] = project.value
      ? ['files', 'terminal', 'git', 'materials']
      : ['materials'];
    if (sideScope.value) tools.push('side');
    return tools;
  });
  const tabs = useSidebarTabs(scope, choices);
  const active = computed(() => tabs.current.value.kind);
  const worktrees = useWorktreeViews(project, tabs.worktree);
  const showToggle = computed(
    () =>
      !mobile.value || (!!project.value && !branches.activeSession && !!branches.currentBranchId),
  );
  const open = computed(() => (mobile.value ? tabs.state.value.mobile : tabs.state.value.desktop));
  // 直接关闭全宽侧栏时，面板保留全宽滑出，对话和导航立即开始恢复。
  const coversConversation = computed(() => !mobile.value && open.value && expanded.value);
  function change(visible: boolean) {
    if (mobile.value) {
      if (visible) closeLeft?.();
      tabs.state.value.mobile = visible;
    } else {
      if (visible) expanded.value = tabs.state.value.full;
      tabs.state.value.desktop = visible;
    }
  }
  const side = useSideChats(tabs, open, change);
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
    tabs.state.value.full = value;
    expanded.value = value;
  }
  function toggleExpanded() {
    setExpanded(!expanded.value);
  }
  function resetExpanded() {
    expanded.value = false;
  }
  function show(tab: RightTab) {
    if (!open.value) change(true);
    tabs.open(tab);
  }
  function showProjectFiles() {
    worktrees.select();
    show('files');
  }
  function openFile(path: string) {
    const file = worktrees.locate(path);
    if (!file || !worktrees.select(file.tree?.path)) return;
    show('files');
    pendingFile.value = {
      path: file.path,
      seq: ++fileSeq,
      view: file.tree?.view_id ?? undefined,
      tab: tabs.current.value.number,
    };
  }
  function clearPendingFile(seq?: number) {
    if (seq === undefined || pendingFile.value?.seq === seq) pendingFile.value = null;
  }
  watch(
    [scope, mobile],
    () => {
      pendingFile.value = null;
      expanded.value = !mobile.value && open.value && tabs.state.value.full;
      if (mobile.value && open.value) closeLeft?.();
    },
    { immediate: true, flush: 'sync' },
  );
  return {
    active,
    side,
    sideAllowed,
    scope,
    tabs,
    open,
    expanded,
    coversConversation,
    project,
    boundProject,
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
