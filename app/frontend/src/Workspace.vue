<script setup lang="ts">
import { getActivePinia } from 'pinia';

import {
  computed,
  defineAsyncComponent,
  nextTick,
  onScopeDispose,
  provide,
  ref,
  shallowRef,
  watch,
  type Ref,
} from 'vue';
import { useAuthStore } from '@/stores/auth';
import { useRouter } from 'vue-router';
import FirstUsePage from '@/components/views/FirstUsePage.vue';
import SessionWriting from '@/components/workspace/SessionWriting.vue';
import { provideClientUpdates } from '@/composables/useClientUpdates';
import ClientUpdateAction from '@/components/layout/ClientUpdateAction.vue';
import ClientUpdatePrompt from '@/components/modals/ClientUpdatePrompt.vue';
import ConnectionFeedback from '@/components/layout/ConnectionFeedback.vue';
import OpeningFeedback from '@/components/workspace/OpeningFeedback.vue';
import AppShell from '@/components/layout/AppShell.vue';
import Sidebar from '@/components/layout/Sidebar.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import RenameDialog from '@/components/modals/RenameDialog.vue';
import ToastContainer from '@/components/modals/ToastContainer.vue';
import SettingsLayout from '@/components/settings/SettingsLayout.vue';
import Button from '@/components/ui/Button.vue';
import Dialog from '@/components/ui/Dialog.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import { pushToast } from '@/lib/toast';
import { ARCHIVED_CHATS, CHATS } from '@/engine/catalog';
import {
  useBranchStore,
  useRunStore,
  useSettingsStore,
  useTreeStore,
  useUsageStore,
  useProjectStore,
} from '@/stores';
import type { BranchNodeSummary, Project, Impact, ImpactKind } from '@/types/api';
import { catalogActionsKey, type CatalogActions } from '@/composables/useCatalogActions';
import RightSidebar from '@/components/workspace/RightSidebar.vue';
import { provideRightSidebar } from '@/composables/useRightSidebar';
import { bindingKey, hasDrafts, provideSourceDrafts } from '@/composables/useSourceDrafts';
import { hasLocalWork } from '@/composables/useLauncherUpdates';
import { provideSidebarLayout } from '@/composables/useSidebarLayout';
import { settingsVisibleKey } from '@/composables/useSettingsNavigation';
import { useControls } from '@/remote/controller';
import { openConnectionKey } from '@/composables/useConnectionSettings';
import { useWorkspace } from '@/composables/useWorkspace';
import type { Notice } from '@/lib/development';
import { interruptedRead } from '@/lib/readRecovery';
import type { WorkspaceReads } from '@/api/transport';

const props = defineProps<{ takeReads?: () => WorkspaceReads | undefined }>();
const router = useRouter();
const pinia = getActivePinia();
const auth = useAuthStore(pinia);
const admin = computed(
  () => auth.view?.state === 'authenticated' && auth.view.user.role === 'admin',
);
const DirectoryPicker = defineAsyncComponent(
  () => import('@/components/development/DirectoryPicker.vue'),
);
const SessionImportDialog = defineAsyncComponent(
  () => import('@/components/development/SessionImportDialog.vue'),
);
// A minimized transfer stays scoped to its original workspace and directory binding.
const sessionImports = ref(new Map<string, { project: Project; open: boolean }>());
const directoryPicker = ref<Project | 'new'>();
// Keep an open editor tied to its original binding even if another device rebinds.
const editingProject = shallowRef<Project>();
const directoryError = ref<Notice>();
const createDirectory = ref('');
const nameDialog = ref<InstanceType<typeof RenameDialog>>();
async function chooseDirectory(path: string | null) {
  const target = directoryPicker.value;
  if (!target || busy.value) return;
  if (target === 'new') {
    createDirectory.value = path ?? '';
    if (path) nameDialog.value?.suggest(path.split('/').pop() || path);
  } else {
    busy.value = true;
    directoryError.value = undefined;
    try {
      const { bindDirectory } = await import('@/lib/development');
      await bindDirectory(target, path,pinia);
      if (editingProject.value?.id === target.id) editingProject.value = undefined;
    } catch (e) {
      const uncertain = interruptedRead(e);
      directoryError.value = {
        uncertain,
        message: uncertain
          ? '尚未确认绑定结果，请核对项目的工作目录。'
          : e instanceof Error ? e.message : '无法绑定目录',
      };
      return;
    } finally {
      busy.value = false;
    }
  }
  directoryPicker.value = undefined;
}
const sharedNotice = computed(() =>
  auth.view?.state === 'authenticated' && auth.view.user.role === 'demo'
    ? '此操作会影响所有体验者。'
    : '',
);
const settings = useSettingsStore(),
  trees = useTreeStore(),
  branches = useBranchStore();
const projects = useProjectStore(),
  runs = useRunStore(),
  usage = useUsageStore();
const appShellRef = ref<InstanceType<typeof AppShell> | null>(null);
const { isMobile, viewportWidth, overlayRight } = provideSidebarLayout();
const mobileDrawerOpen = ref(false);
const drafts = provideSourceDrafts(() => projects.projects);
defineExpose({hasEdits:()=>drafts.size>0});
const clientUpdates = provideClientUpdates(() => drafts.size > 0);
// The native window asks only at close time. Never expose store contents to the host.
function checkDesktopClose(event: Event) {
  if (!document.documentElement.hasAttribute('data-curio-desktop')) return;
  if (event instanceof CustomEvent && event.detail === 'flush') {
    for (const [id, draft] of Object.entries(branches.questionDraftsByBranch)) {
      if (
        draft.conflict === undefined &&
        !draft.syncError &&
        (draft.hasUnsyncedText || draft.hasUnsyncedFocus)
      )
        void branches.flushQuestionDraftSync(id);
    }
  }
  if (drafts.size || hasLocalWork(pinia)) event.preventDefault();
}
document.addEventListener('curio-check-close', checkDesktopClose);
onScopeDispose(() => document.removeEventListener('curio-check-close', checkDesktopClose));
const panoramaOpen = ref(false);
const {
  confirmed,
  confirmedChild,
  openHome,
  failure,
  retry,
  settingsPage,
  settingsError,
  loadSettings,
  navigation,
  syncError,
  retryRecovery,
  revoked,
} = useWorkspace(() => {
  panoramaOpen.value = false;
}, props.takeReads);
const { opening, blocked, go } = navigation;
const { visible: settingsOpen, target: settingsTarget } = settingsPage;
const controls = useControls();
const directory = controls?.directory;
const settingsRequest = controls?.settingsRequest;
if (settingsRequest) {
  watch(settingsRequest, (target) => {
    if (target) void settingsPage.open(target);
  });
}
const rightSidebar = provideRightSidebar(
  isMobile,
  () => {
    mobileDrawerOpen.value = false;
  },
  {
    viewportWidth,
    enabled: () =>
      !!confirmed.value &&
      !blocked.value &&
      !branches.activeSession &&
      !mobileDrawerOpen.value &&
      !settingsOpen.value &&
      !panoramaOpen.value &&
      !editingProject.value,
  },
);
const rightSwipe = rightSidebar.swipe;
watch([confirmed, confirmedChild], () => rightSwipe?.cancel(), { flush: 'sync' });
watch(mobileDrawerOpen, (open) => {
  if (open && isMobile.value) rightSidebar.change(false);
});
const showFirstUse = computed(
  () => !!settings.accountSettings && settings.needsFirstUseConfirmation,
);
watch(
  showFirstUse,
  (first, previous) => {
    if (previous && !first && settings.isInitialized && !revoked.value) openHome(CHATS);
  },
);
// Mount on first open, then preserve tab and viewport state between visits.
function lazyPanel<T>(
  open: Readonly<Ref<boolean>>,
  load: () => Promise<{ default: T }>,
  close: () => void,
) {
  const component = shallowRef<T>();
  watch(
    open,
    async (visible, _, cleanup) => {
      if (!visible || component.value) return;
      let cancelled = false;
      cleanup(() => (cancelled = true));
      try {
        const loaded = await load();
        if (!cancelled) component.value = loaded.default;
      } catch {
        if (cancelled) return;
        close();
        pushToast('加载失败，请重新打开或刷新页面。', { variant: 'danger' });
      }
    },
    { immediate: true },
  );
  return component;
}
const SettingsModal = lazyPanel(
  settingsOpen,
  () => import('@/components/modals/SettingsModal.vue'),
  () => settingsPage.close(),
);
const PanoramaOverlay = lazyPanel(
  panoramaOpen,
  () => import('@/components/panorama/PanoramaOverlay.vue'),
  () => {
    panoramaOpen.value = false;
  },
);
provide(settingsVisibleKey, settingsOpen);
provide(openConnectionKey, settingsPage.open);
watch(
  [settingsOpen, panoramaOpen],
  ([settings, panorama]) => {
    branches.setReadingObscured(settings || panorama);
  },
  { immediate: true },
);
const activeTreeId = computed(() => trees.currentTreeId);
const activeBranchId = computed(() => String(confirmed.value?.params.branchId ?? '') || null);
const settingsRetryNeeded = computed(() => {
  if (!settingsError.value) return false;
  if (confirmedChild.value) return !confirmedChild.value.model;
  const id = activeBranchId.value;
  if (id) return !(branches.questionDraftsByBranch[id]?.target ?? branches.combo(id)).model;
  const project = projects.currentId;
  const choice = branches.homeDrafts[project]?.choice;
  const harness = settings.sessionHarness(project);
  return !(choice?.model ?? (harness && settings.newSessionCombo(harness, project).model));
});
const busy = ref(false),
  legacy = ref(''),
  nameError = ref(''),
  nameUncertain = ref(false);
const labels = {
  'create-project': '新建项目',
  'rename-tree': '重命名对话',
  'rename-project': '重命名项目',
  'rename-branch': '重命名分支',
};
const rename = ref<{
  mode: keyof typeof labels;
  id: string;
  title: string;
  revision: number;
} | null>(null);
const move = ref<{
  id: string;
  title: string;
  from: string;
  revision: number;
  version: number;
} | null>(null);
function dialogAnchor(event?: MouseEvent) {
  if (!event) return;
  if (event.clientX || event.clientY || event.detail) return { x: event.clientX, y: event.clientY };
  // 键盘触发没有指针坐标，在菜单卸载前取按钮中心。
  if (event.currentTarget instanceof Element) {
    const rect = event.currentTarget.getBoundingClientRect();
    return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
  }
}

const impactAnchor = ref<ReturnType<typeof dialogAnchor>>();
const deleting = ref<{
  id: string;
  title: string;
  count: number;
  revision: number;
  anchor: ReturnType<typeof dialogAnchor>;
} | null>(null);
const exporting = ref<Project | null>(null);
const impact = ref<Impact | null>(null);
const undoLabels: Record<ImpactKind, string> = {
  archive_project: '归档项目',
  delete_project: '删除项目',
  delete_tree: '删除会话',
};
let settingsTrigger: HTMLElement | null = null;
let settingsSession = 0;
const settingsOpenedWhileLoading = ref(false);
watch(settingsOpen, (open, _, onCleanup) => {
  settingsSession++;
  if (open) {
    if (controls?.onDeviceTabSelect) {
      onCleanup(
        controls.onDeviceTabSelect(() => {
          // Keep focus on the selected tab when the settings history entry closes.
          settingsTrigger = null;
          settingsPage.close();
        }),
      );
    }
    void clientUpdates.checkAutomatically();
    settingsOpenedWhileLoading.value = !SettingsModal.value;
    if (branches.activeSession?.action) branches.hideSession();
    settingsTrigger =
      document.activeElement instanceof HTMLElement ? document.activeElement : document.body;
    mobileDrawerOpen.value = false;
    return;
  }
  if (impact.value?.action === 'delete_project') impact.value = null;
  const trigger = settingsTrigger;
  settingsTrigger = null;
  if (!trigger) return;
  void nextTick(() => {
    if (settingsOpen.value) return;
    const fallback = document.querySelector<HTMLElement>(
      '[data-sidebar-trigger], [data-testid="sidebar-settings-section"] button',
    );
    const el =
      trigger.isConnected && trigger !== document.body && !trigger.closest('[inert]')
        ? trigger
        : fallback;
    el?.focus({ preventScroll: true });
  });
});
const archiving = computed(() => impact.value?.action === 'archive_project');
const impactName = computed(() => (impact.value?.tree_id ? '对话' : '项目'));
const impactText = computed(() => {
  const v = impact.value;
  if (!v) return '';
  const subject = v.tree_id
    ? (v.project_id === CHATS ? '' : `项目「${v.project_title}」中的`) +
      `对话「${v.tree_title}」` +
      (v.branch_count > 1 ? '（包含 ' + (v.branch_count - 1) + ' 个下级分支）。' : '。')
    : '项目「' +
      v.project_title +
      '」包含 ' +
      v.tree_count +
      ' 个对话、共 ' +
      v.branch_count +
      ' 个分支。';
  return (
    subject +
    (v.terminal_count
      ? (archiving.value ? '保留 ' : '停止 ') + v.terminal_count + ' 个终端或后台程序。'
      : '') +
    (v.development ? '部署机上的工作目录和源文件会保留。' : '') +
    (archiving.value
      ? '归档后会保留全部对话和附件，之后可在「设置 → 已归档内容」中恢复。'
      : '涉及 ' +
        v.draft_count +
        ' 份草稿、' +
        v.attachment_count +
        ' 份附件' +
        (v.active_run_count > 0
          ? '，并将停止 ' + v.active_run_count + ' 个正在生成的回答。'
          : '。'))
  );
});
function error(e: unknown) {
  const message = e instanceof Error ? e.message : '操作失败，请重试';
  pushToast(message, { variant: 'danger' });
  return message;
}
function navigateToBranch(treeId: string, branchId: string) {
  if (branches.activeSession && branches.activeSession.branch !== branchId) branches.hideSession();
  appShellRef.value?.closeForNavigation();
  if (activeBranchId.value === branchId) {
    projects.reveal(projects.currentId, treeId, branchId);
    if (projects.treeMode) trees.expandAncestors(branchId);
  }
  void go({ name: 'branch', params: { treeId, branchId } });
}
function selectProject(projectId: string) {
  branches.hideSession();
  mobileDrawerOpen.value = false;
  if (projects.currentId !== projectId) void go({ name: 'project', params: { projectId } });
  else if (blocked.value) navigation.cancel();
}
function openName(mode: keyof typeof labels, id = '', title = '', revision = projects.revision) {
  nameError.value = legacy.value = createDirectory.value = '';
  rename.value = { mode, id, title, revision };
  if (mode === 'rename-tree')
    void trees
      .legacyTitles(id)
      .then((v) => {
        if (rename.value?.id === id && v.tree_title && v.root_title !== v.tree_title)
          legacy.value = '原对话名称为「' + v.tree_title + '」，原主分支标题为「' + v.root_title + '」';
      })
      .catch(error);
}
const writing = ref<InstanceType<typeof SessionWriting>>();
function createTree(pid: string, retryCheck = false) {
  if (!pid || busy.value || !projects.libraryId || !projects.hasGroup(pid)) return;
  mobileDrawerOpen.value = false;
  // A project can still own unsent text on the home page, even while reading another project.
  if (!settings.isInitialized || (!branches.sessions[pid] && branches.homeDrafts[pid]?.text)) {
    branches.hideSession();
    openHome(pid);
    return;
  }
  if (retryCheck && failure.value) retry();
  if (branches.activeSession?.project !== pid && activeBranchId.value)
    void branches.flushQuestionDraftSync(activeBranchId.value).catch(() => {});
  void branches.beginSession(pid, settings.sessionHarness(pid), retryCheck);
  void nextTick(() => writing.value?.focus());
}

// Only the currently visible opening can navigate. An HTTP response may be
// useful later, after the user explicitly returns to the same project or row.
watch(
  () => router.currentRoute.value.fullPath,
  () => {
    const item = branches.activeSession;
    const to = router.currentRoute.value;
    if (item && (!item.branch || to.params.branchId !== item.branch || to.query.draft))
      branches.hideSession();
  },
);
watch(confirmed, (route) => {
  const item = branches.sessions[projects.currentId];
  if (!item || !route || route.query.draft || !item.branch || route.params.branchId !== item.branch)
    return;
  if (!branches.activeSession && !item.error) createTree(item.project);
});
watch(
  () =>
    [
      branches.activeSession,
      branches.activeSession?.state,
      branches.activeSession?.composing,
      confirmed.value,
      settingsOpen.value,
      failure.value,
    ] as const,
  ([item, state, composing, route, inSettings, issue]) => {
    if (!item || inSettings || state !== 'opened' || !item.branch || !item.tree) return;
    if (issue) {
      item.action = undefined;
      item.error = issue;
      item.state = 'failed';
    } else if (route?.params.branchId === item.branch && !route.query.draft && !blocked.value) {
      projects.reveal(item.project, item.tree);
      if (!composing) void branches.checkSession(item);
    } else if (
      router.currentRoute.value.params.branchId !== item.branch ||
      router.currentRoute.value.query.draft
    ) {
      navigateToBranch(item.tree, item.branch);
    }
  },
  { flush: 'post' },
);
watch(
  () => projects.projects,
  () => {
    for (const pid of Object.keys(branches.homeDrafts)) {
      if (!projects.hasGroup(pid)) delete branches.homeDrafts[pid];
    }
    for (const pid of Object.keys(branches.sessions)) {
      if (!projects.hasGroup(pid)) branches.forgetSession(pid);
    }
  },
);

function renameBranch(node: BranchNodeSummary) {
  const root = !node.parent_branch_id;
  openName(
    root ? 'rename-tree' : 'rename-branch',
    root ? node.tree_id : node.id,
    node.title,
    trees.summaries[node.tree_id].revision,
  );
}
async function saveName(title: string) {
  const form = rename.value;
  if (!form || busy.value) return;
  nameError.value = '';
  nameUncertain.value = false;
  busy.value = true;
  try {
    switch (form.mode) {
      case 'create-project': {
        const result = await projects.command(
          {
            kind: 'create_project',
            title,
            ...(admin.value && createDirectory.value
              ? { working_directory: createDirectory.value }
              : {}),
          },
          form.revision,
        );
        if (result.project && !result.replayed) {
          projects.reveal(result.project.id);
          selectProject(result.project.id);
        }
        break;
      }
      case 'rename-project':
        await projects.command({ kind: 'rename_project', id: form.id, title }, form.revision);
        break;
      case 'rename-tree':
        await trees.renameTree(form.id, title, form.revision);
        if (trees.summaries[form.id])
          await branches.refreshBranchIfLoaded(trees.summaries[form.id].root_branch_id);
        break;
      case 'rename-branch':
        await trees.renameBranch(form.id, title, form.revision);
        await branches.refreshBranchIfLoaded(form.id);
    }
    rename.value = null;
  } catch (e) {
    nameUncertain.value = interruptedRead(e);
    nameError.value = nameUncertain.value
      ? '尚未确认保存结果，请先核对侧栏中的名称。'
      : e instanceof Error ? e.message : '操作失败，请重试';
    if ((e as { code: string }).code === 'CATALOG_CONFLICT') {
      await projects.refresh().catch(error);
      form.revision = projects.revision;
    }
    if ((e as { code: string }).code === 'REVISION_CONFLICT') {
      const tid = form.mode === 'rename-tree' ? form.id : trees.getBranchById(form.id)?.tree_id;
      if (tid)
        await trees
          .loadTree(tid)
          .then((t) => {
            form.revision = t.revision;
          })
          .catch(error);
    }
  } finally {
    busy.value = false;
  }
}
async function preview(kind: ImpactKind, id: string, event?: MouseEvent) {
  if (busy.value) return;
  const anchor = dialogAnchor(event);
  busy.value = true;
  try {
    const current = kind === 'delete_tree' ? activeTreeId.value : projects.currentId;
    if (id === current) {
      for (const branch of [branches.currentBranchId, branches.secondaryBranchId]) {
        if (branch) await branches.flushQuestionDraftSync(branch);
      }
    }
    const session = settingsSession;
    const result = await projects.impact(kind, id);
    if (session === settingsSession) {
      impactAnchor.value = anchor;
      impact.value = result;
    }
  } catch (e) {
    error(e);
  } finally {
    busy.value = false;
  }
}
async function confirmImpact() {
  const session = settingsSession;
  const view = impact.value;
  if (!view || busy.value) return;
  busy.value = true;
  try {
    await projects.command({ kind: 'confirm', impact: view });
    if (
      (view.tree_id && view.tree_id === activeTreeId.value) ||
      (!view.tree_id && view.project_id === projects.currentId)
    )
      panoramaOpen.value = false;
    impact.value = null;
  } catch (e) {
    error(e);
    impact.value = null;
    if (['IMPACT_CHANGED', 'REVISION_CONFLICT'].includes((e as { code: string }).code)) {
      await projects
        .impact(view.action, view.tree_id ?? view.project_id)
        .then((v) => {
          if (session === settingsSession) impact.value = v;
        })
        .catch(error);
    }
  } finally {
    busy.value = false;
  }
}
function deleteBranch(node: BranchNodeSummary, event: MouseEvent) {
  if (!node.parent_branch_id) return void preview('delete_tree', node.tree_id, event);
  deleting.value = {
    anchor: dialogAnchor(event),
    id: node.id,
    title: node.title,
    count: trees.getDescendantCount(node.id),
    revision: trees.treeDetailsById[node.tree_id].revision,
  };
}
async function confirmBranch() {
  const target = deleting.value;
  if (!target || busy.value) return;
  busy.value = true;
  try {
    const { treeId, parentBranchId, deletedIds } = await trees.deleteBranch(
      target.id,
      target.revision,
    );
    runs.markBranchesDeleted(deletedIds);
    branches.removeDeletedBranches(deletedIds);
    usage.removeBranchContext(deletedIds);
    if (parentBranchId) {
      if (activeBranchId.value && deletedIds.includes(activeBranchId.value))
        await router.replace({ name: 'branch', params: { treeId, branchId: parentBranchId } });
      await branches.refreshBranchIfLoaded(parentBranchId);
    }
  } catch (e) {
    error(e);
  } finally {
    deleting.value = null;
    busy.value = false;
  }
}
async function moveTree(to: string, target = move.value) {
  if (!target || busy.value) return;
  busy.value = true;
  try {
    if (to === ARCHIVED_CHATS) await branches.flushTreeDrafts(target.id);
    await projects.command(
      { kind: 'move_tree', id: target.id, from: target.from, to, revision: target.revision },
      to === ARCHIVED_CHATS ? projects.revision : target.version,
    );
    if (to === ARCHIVED_CHATS) pushToast('聊天已归档，可在「设置 → 已归档内容」中恢复');
    else if (to === CHATS) pushToast('聊天已恢复');
    else if (target.from === CHATS) {
      projects.reveal(to, target.id);
      const project = projects.projects.find((p) => p.id === to);
      if (project) pushToast('已移至「' + project.title + '」');
    }
  } catch (e) {
    error(e);
  } finally {
    busy.value = false;
    move.value = null;
  }
}
async function download() {
  if (!exporting.value || busy.value) return;
  busy.value = true;
  try {
    const session = auth.view?.state === 'authenticated' ? auth.view.session.id : null;
    const library = projects.libraryId;
    const project = await projects.exportProject(exporting.value.id);
    if (
      revoked.value ||
        (auth.masked ||
          auth.view?.state !== 'authenticated' ||
          session !== auth.view.session.id ||
          library !== projects.libraryId)
    )
      return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(project)], { type: 'application/json;charset=utf-8' }),
    );
    const link = document.createElement('a');
    link.href = url;
    link.download = 'curio-project-' + project.project.id + '.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    exporting.value = null;
  } catch (e) {
    error(e);
  } finally {
    busy.value = false;
  }
}
const projectAction: CatalogActions['project'] = (action, p, event) => {
  if (action === 'create') return openName('create-project');
  if (!p || busy.value) return;
  switch (action) {
    case 'import-sessions':
      if (p.development) sessionImports.value.set(p.development.id, { project: p, open: true });
      break;
    case 'directory':
      if (hasDrafts(drafts, p)) {
        pushToast('请先在「文件系统」保存修改，再更换工作目录。', { variant: 'warning' });
        return;
      }
      directoryError.value = undefined;
      directoryPicker.value = p;
      break;
    case 'tools':
      mobileDrawerOpen.value = false;
      if (rightSidebar.project.value?.id === p.id) rightSidebar.showProjectFiles();
      else editingProject.value = { ...p };
      break;
    case 'rename':
      openName('rename-project', p.id, p.title);
      break;
    case 'archive':
      void preview('archive_project', p.id, event);
      break;
    case 'delete':
      void preview('delete_project', p.id, event);
      break;
    case 'restore':
      busy.value = true;
      void projects
        .command({ kind: 'restore_project', id: p.id })
        .catch(error)
        .finally(() => {
          busy.value = false;
        });
      break;
    case 'export':
      exporting.value = p;
      break;
  }
};
const catalogActions: CatalogActions = {
  project: projectAction,
  moveChat(chat, to) {
    const from = to === CHATS ? ARCHIVED_CHATS : CHATS;
    void moveTree(to, {
      id: chat.id,
      title: chat.title,
      revision: chat.revision,
      from,
      version: projects.revision,
    });
  },
  move(node) {
    const t = trees.summaries[node.tree_id];
    if (!t) return;
    move.value = {
      id: t.id,
      title: t.title,
      from: t.project_id,
      revision: t.revision,
      version: projects.revision,
    };
  },
};
provide(catalogActionsKey, catalogActions);
const workspaceActions = {
  treeMode: computed(() => directory?.enabled.value ? directory.view.treeMode : projects.treeMode),
  toggleTreeMode() {
    if (directory?.enabled.value) return directory.toggleMode();
    projects.toggleTreeMode();
    const session = branches.activeSession;
    const tid = session ? session.tree : trees.currentTreeId;
    const bid = session ? session.branch : activeBranchId.value;
    if (!tid || !bid || tid === projects.chatDraftId) return;
    const child = !session && branches.childSession;
    const pid = trees.summaries[tid]?.project_id;
    if (!pid || !projects.hasGroup(pid)) return;
    projects.reveal(pid, tid, child ? child.draftId ?? child.key : bid);
    if (projects.treeMode) trees.expandAncestors(bid, !!child);
    void nextTick(() => document.getElementById(child ? 'draft-row-' + child.key : 'branch-row-' + bid)
      ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' }));
  },
  createTree,
  newSessionProject: computed(() => branches.activeSession?.project ?? projects.currentId),
  openChild(treeId: string, branchId: string, draft: string) {
    branches.hideSession();
    appShellRef.value?.closeForNavigation();
    void go({ name: 'branch', params: { treeId, branchId }, query: { draft } });
  },
  isMobile,
  isSidebarCollapsed: computed(() => appShellRef.value?.isCollapsed ?? false),
  openSidebar: () => appShellRef.value?.expandSidebar(),
  openPanorama: () => {
    if (activeTreeId.value) panoramaOpen.value = true;
  },
  closeMobileSidebar: () => {
    mobileDrawerOpen.value = false;
  },
  navigateToBranch,
};
provide('workspaceActions', workspaceActions);
if (pinia && directory) {
  directory.register(controls?.machineId ?? '', {
    pinia,
    admin,
    navigation,
    actions: catalogActions,
    createTree,
    select: selectNode,
    rename: renameBranch,
    remove: deleteBranch,
    openChild: workspaceActions.openChild,
    closeDrawer: workspaceActions.closeMobileSidebar,
  });
}
function selectNode(id: string) {
  const node = trees.getBranchById(id);
  if (node) navigateToBranch(node.tree_id, id);
}
</script>
<template>
  <template v-if="!revoked">
    <ClientUpdatePrompt v-if="confirmed && !showFirstUse" />
    <FirstUsePage v-if="showFirstUse && settings.isInitialized" />
    <main v-else-if="showFirstUse" class="grid h-full place-items-center">
      <Button v-if="settingsError" variant="outline" @click="loadSettings()">
        {{ settingsError }}，重试
      </Button>
      <p v-else role="status" class="text-sm text-[var(--text-secondary)]">正在加载可用模型…</p>
    </main>
    <AppShell
      v-else
      ref="appShellRef"
      v-model:mobile-drawer-open="mobileDrawerOpen"
      :settings-open="settingsOpen"
    >
      <template #sidebar>
        <Sidebar
          :active-branch-id="activeBranchId"
          @create-tree="createTree($event)"
          @select-branch="selectNode"
          @rename-branch="renameBranch"
          @delete-branch="deleteBranch"
          @open-settings="settingsPage.open()"
        >
          <ClientUpdateAction v-if="confirmed" />
          <ConnectionFeedback v-if="confirmed" :error="syncError" @retry="retryRecovery" />
        </Sidebar>
      </template>
      <template #main>
        <Button v-if="settingsRetryNeeded" variant="outline" class="m-2 self-center" @click="loadSettings()">
          {{ settingsError }}，重试
        </Button>
        <div
          class="relative min-h-0 flex-1"
          :inert="((isMobile || overlayRight) && rightSidebar.open.value) || !!editingProject"
          @touchstart.capture.passive="rightSwipe?.start($event)"
          @compositionstart.capture="rightSwipe?.composition($event)"
          @compositionend.capture="rightSwipe?.composition($event)"
        >
          <SessionWriting
            v-if="branches.activeSession"
            :key="branches.activeSession.project"
            ref="writing"
            :session="branches.activeSession"
            @retry="createTree(branches.activeSession!.project, true)"
          />
          <div v-if="confirmed" :inert="!!branches.activeSession" class="h-full">
            <RouterView :route="confirmed" :child-session="confirmedChild" />
          </div>
          <OpeningFeedback
            v-if="!confirmed || (confirmed.name !== 'branch' && blocked)"
            :started="opening?.started ?? 0"
            :error="failure"
            :can-cancel="!!confirmed"
            @retry="retry"
            @cancel="navigation.cancel"
          />
        </div>
      </template>
    </AppShell>
    <PanoramaOverlay
      v-if="PanoramaOverlay"
      v-model:open="panoramaOpen"
      :tree-id="activeTreeId"
      :active-branch-id="activeBranchId"
      @select-branch="selectNode"
      @rename-branch="renameBranch"
      @delete-branch="deleteBranch"
    />
    <SettingsModal
      v-if="SettingsModal && !showFirstUse"
      :open="settingsOpen"
      :already-visible="settingsOpenedWhileLoading"
      :start-archived="settingsTarget === 'archive'"
      :connection-target="settingsTarget === 'archive' ? undefined : settingsTarget"
      @update:open="settingsPage.close()"
    />
    <SettingsLayout
      v-else-if="settingsOpen && !showFirstUse"
      page="loading"
      title="设置"
      :menu="isMobile ? 'initial' : undefined"
      loading
      @back="settingsPage.close()"
    />
    <RightSidebar
      v-if="admin && editingProject"
      :key="bindingKey(editingProject)"
      :standalone="editingProject"
      :mobile="isMobile"
      @close="editingProject = undefined"
    />
    <RenameDialog
      v-if="rename"
      ref="nameDialog"
      open
      :title="labels[rename.mode]"
      :initial-value="rename.title"
      :submit-label="rename.mode.startsWith('create') ? '创建' : '保存'"
      :placeholder="rename.mode.includes('project') ? '请输入项目名称' : '请输入名称'"
      :loading="busy"
      @update:open="rename = null"
      @submit="saveName"
    >
      <div v-if="admin && rename.mode === 'create-project'" class="space-y-2 text-sm">
        <button
          type="button"
          class="flex w-full items-center justify-between gap-2 rounded-lg border border-[var(--border-default)] px-3 py-2 hover:bg-[var(--bg-subtle)]"
          :disabled="busy"
          @click="
            directoryError = undefined;
            directoryPicker = 'new';
          "
        >
          <span class="truncate">{{ createDirectory || '工作目录（可选）' }}</span>
          <span class="flex items-center gap-1.5 text-[var(--accent-primary)]">
            <PulseDots v-if="directoryPicker === 'new'" />浏览
          </span>
        </button>
      </div>
      <p v-if="legacy" class="text-xs text-[var(--text-secondary)]">{{ legacy }}</p>
      <p
        v-if="nameError"
        :role="nameUncertain ? 'status' : 'alert'"
        class="text-xs"
        :class="nameUncertain ? 'text-[var(--text-secondary)]' : 'text-[var(--status-danger)]'"
      >
        {{ nameError }}
      </p>
    </RenameDialog>
    <template v-if="admin && !revoked">
      <SessionImportDialog
        v-for="[key, entry] in sessionImports"
        :key="key"
        :project="entry.project"
        :open="entry.open"
        @minimize="entry.open = false"
        @close="sessionImports.delete(key)"
      />
    </template>
    <DirectoryPicker
      v-if="admin && directoryPicker"
      :busy="busy"
      :binding-error="directoryError"
      :initial="directoryPicker === 'new' ? createDirectory : directoryPicker.development?.path"
      :bound="directoryPicker !== 'new' && !!directoryPicker.development"
      @clear-error="directoryError = undefined"
      @close="directoryPicker = undefined"
      @select="chooseDirectory"
    />
    <Dialog
      v-if="move"
      open
      title="移动到项目"
      max-width-class="max-w-sm"
      :description="'将对话「' + move.title + '」及所有下级分支移到所选项目。'"
      :prevent-close="busy"
      @update:open="move = null"
    >
      <p v-if="projects.projects.length < 2" class="text-sm text-[var(--text-secondary)]">
        请先新建其他项目。
      </p>
      <button
        v-for="p in projects.projects.filter((p) => p.id !== move?.from)"
        :key="p.id"
        class="block w-full truncate rounded px-3 py-2 text-left text-sm hover:bg-[var(--bg-subtle)]"
        :disabled="busy"
        @click="moveTree(p.id)"
      >
        {{ p.title }}
      </button>
    </Dialog>
    <ConfirmDialog
      v-if="impact"
      open
      :title="(archiving ? '确认归档' : '确认删除') + impactName"
      :description="sharedNotice + impactText"
      :anchor="impactAnchor"
      :detail="archiving ? '' : '未撤销的内容将永久删除。撤销后不会自动继续已停止的回答。'"
      :confirm-label="archiving ? '确认归档' : '确认删除'"
      :loading="busy"
      @update:open="impact = null"
      @confirm="confirmImpact"
    />
    <ConfirmDialog
      v-if="deleting"
      open
      title="确认删除分支"
      :anchor="deleting.anchor"
      :description="
        deleting.count > 0
          ? '将永久删除「' +
            deleting.title +
            '」及其下 ' +
            deleting.count +
            ' 个下级分支，停止正在生成的回答并清除对应的划词标记。'
          : '将永久删除「' + deleting.title + '」，停止正在生成的回答并清除对应的划词标记。'
      "
      :detail="sharedNotice + '删除后无法恢复。'"
      :confirm-label="deleting.count > 0 ? '连同下级一起删除' : '确认删除'"
      :loading="busy"
      @update:open="deleting = null"
      @confirm="confirmBranch"
    />
    <ConfirmDialog
      v-if="exporting"
      open
      title="导出项目"
      :description="'将「' + exporting.title + '」中的全部对话导出为 JSON 文件？'"
      detail="导出文件包含全部问答记录、历史版本和附件名称（分享前请注意隐私）。不包含附件原文件和未发送草稿，不能用于全量备份恢复。"
      confirm-label="确认导出"
      :danger="false"
      :loading="busy"
      @update:open="exporting = null"
      @confirm="download"
    />
    <Teleport to="body">
      <div
        aria-live="polite"
        class="pointer-events-none fixed bottom-[26dvh] left-1/2 z-[100] flex max-h-[60dvh] w-max max-w-[94vw] -translate-x-1/2 flex-col gap-2 overflow-auto desktop:top-4 desktop:bottom-auto"
      >
        <div
          v-for="op in projects.operations"
          :key="op.id"
          class="pointer-events-auto flex shrink-0 items-center justify-between gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] pr-1 pl-3 text-sm whitespace-nowrap text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
        >
          <span>{{ undoLabels[op.kind] }}</span>
          <button
            type="button"
            class="min-h-11 min-w-11 shrink-0 rounded px-2 font-medium text-[var(--text-primary)] hover:bg-[var(--control-selected)] focus-visible:outline-offset-[-2px] desktop:min-h-8"
            :aria-label="'撤销' + undoLabels[op.kind] + (op.target_title ? `「${op.target_title}」` : '')"
            :disabled="projects.undoing.has(op.id) || (busy && impact?.project_id === op.target_id)"
            @click="projects.undo(op.id)"
          >
            撤销
          </button>
        </div>
      </div>
    </Teleport>
    <ToastContainer />
  </template>
</template>
