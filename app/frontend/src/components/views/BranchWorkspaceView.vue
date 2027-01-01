<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { recoverRead } from '@/lib/readRecovery';
import { paneMin, useSidebarLayout } from '@/composables/useSidebarLayout';
import { useNavigation } from '@/composables/workspaceNavigation';
import OpeningFeedback from '@/components/workspace/OpeningFeedback.vue';
import { useRouter } from 'vue-router';
import AttachmentPreviewPopover from '@/components/attachments/AttachmentPreviewPopover.vue';
import AttachmentViewerModal from '@/components/attachments/AttachmentViewerModal.vue';
import MaterialsPanel from '@/components/attachments/MaterialsPanel.vue';
import RightSidebar from '@/components/workspace/RightSidebar.vue';
import WorkspaceSplit from '@/components/workspace/WorkspaceSplit.vue';
import { provideRightSidebar } from '@/composables/useRightSidebar';
import AnchorBranchesPopover from '@/components/workspace/AnchorBranchesPopover.vue';
import BranchPane from '@/components/workspace/BranchPane.vue';
import ChildPane from '@/components/workspace/ChildPane.vue';
import SelectionPopover from '@/components/workspace/SelectionPopover.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import {
  type ActiveSlideTransition,
  type LayerTransitionDirection,
  captureTransitionGhost,
  computeSlideDistancePx,
  playLayerSlideTransition,
  resolveLayerTransitionDirection,
} from '@/lib/layerTransition';
import type { ChildSession } from '@/composables/useChildDrafts';
import { pushToast } from '@/lib/toast';
import { pointCount, shift } from '@/lib/pathSpans';
import { formatQuestion, splitQuestion } from '@/lib/questionQuotes';
import { clamp } from '@/lib/utils';
import { useBranchStore, useProjectStore, useSettingsStore, useTreeStore } from '@/stores';
import type { WorkspaceViewMode } from '@/stores/settings';
import type { AnchorInput, AnchorRecord, BranchOrigin, MaterialRecord } from '@/types/api';
import { splitKey, useDevicePreferences } from '@/lib/devicePreferences';

const device = useDevicePreferences();
const MIN_SPLIT_RATIO = 30;
const MAX_SPLIT_RATIO = 70;
const DEFAULT_SPLIT_RATIO = 50;

const props = defineProps<{
  treeId: string;
  branchId: string;
  childSession?: ChildSession | null;
}>();

const router = useRouter();
const navigation = useNavigation();
const blocked = computed(() => navigation?.blocked.value);
const opening = computed(() => navigation?.opening.value);
let targetSeq = 0;
let parentSeq = 0;
const treeStore = useTreeStore();
const projects = useProjectStore();
const branchStore = useBranchStore();
const settingsStore = useSettingsStore();

const workspaceActions = inject<{
  isMobile: { value: boolean };
  isSidebarCollapsed: { value: boolean };
  openSidebar: () => void;
  openPanorama: () => void;
  closeMobileSidebar?: () => void;
}>('workspaceActions');

const loadError = ref<string | null>(null);
const parentLoadError = ref<string | null>(null);
const autoLocatedLeftForVisit = ref(false);
let leftLocateRequestSeq = 0;
const anchorPopover = ref<{
  anchors: AnchorRecord[];
  rect: { top: number; left: number; width: number; height: number };
} | null>(null);

const workspaceStageRef = ref<HTMLElement | null>(null);
const splitContainerRef = ref<HTMLElement | null>(null);
const currentPaneRef = ref<InstanceType<typeof BranchPane> | null>(null);
const parentPaneRef = ref<InstanceType<typeof BranchPane> | null>(null);
const childPaneRef = ref<InstanceType<typeof ChildPane> | null>(null);
const child = computed(() => props.childSession);
const isResizingSplit = ref(false);
const activeTransitionDir = ref<LayerTransitionDirection>('none');
let activeSlideTransition: ActiveSlideTransition | null = null;
let transitionSeq = 0;

function loadInitialSplitRatio(): number {
  const stored = device.preference(splitKey);
  if (stored === null) return DEFAULT_SPLIT_RATIO;
  const raw = Number(stored);
  return Number.isFinite(raw) ? clamp(raw, MIN_SPLIT_RATIO, MAX_SPLIT_RATIO) : DEFAULT_SPLIT_RATIO;
}

const leftPanePercent = ref(loadInitialSplitRatio());

const currentBranch = computed(() => branchStore.branchesById[props.branchId] ?? null);
const newChat = computed(
  () => projects.chatDraftId === props.treeId && !child.value && !currentBranch.value?.turns.length,
);
const ancestorPath = computed(() => treeStore.getAncestorPath(props.branchId));
const isMobile = computed(() => workspaceActions?.isMobile.value ?? false);
const viewMode = computed<WorkspaceViewMode>(() => settingsStore.localPrefs.workspaceViewMode);

const parentBranchId = computed<string | null>(() => {
  if (child.value) return child.value.parentBranchId;
  const fromTree = treeStore.getBranchById(props.branchId)?.parent_branch_id ?? null;
  if (fromTree) return fromTree;
  return currentBranch.value?.parent_branch_id ?? null;
});

// 首问页的路由仍指向父分支，返回时应定位这次新建分支的来源。
const parentAnchor = computed(() => child.value?.anchor ?? currentBranch.value?.source?.anchor);

// 按实际正文宽度判断，左右侧栏和窗口缩放都不会改写用户的双栏选择。
const { viewportWidth, overlayRight } = useSidebarLayout();
const stageWidth = ref(viewportWidth.value);
watch(workspaceStageRef, (stage, _, cleanup) => {
  if (!stage || typeof ResizeObserver === 'undefined') return;
  const observer = new ResizeObserver(([entry]) => {
    if (entry.contentRect.width > 0) stageWidth.value = entry.contentRect.width;
  });
  observer.observe(stage);
  cleanup(() => observer.disconnect());
});
const allowDual = computed(() => !isMobile.value && stageWidth.value >= 2 * paneMin);
const isDualActive = computed<boolean>(
  () => viewMode.value === 'dual' && allowDual.value && Boolean(parentBranchId.value),
);

const keepParent = computed(() => {
  const target = opening.value;
  if (!target || !isDualActive.value) return false;
  return (
    (target.draft
      ? target.branchId
      : treeStore.getBranchById(target.branchId)?.parent_branch_id) === parentBranchId.value
  );
});

const rightSidebar = provideRightSidebar(isMobile, workspaceActions?.closeMobileSidebar);

function handleOpenMaterialsForPane(pane: 'current' | 'parent') {
  branchStore.setActiveComposerPane(pane);
  rightSidebar.show('materials');
}

async function handleLocateSourceQuestion(material: MaterialRecord) {
  if (isMobile.value || overlayRight.value) rightSidebar.change(false);
  const targetBranchId = material.source_branch_id;
  const targetMsgId = material.source_question_message_id;
  const targetQVerId = material.source_answer_version_id ?? material.source_question_version_id;

  branchStore.setQuestionHighlight(
    targetBranchId,
    targetMsgId,
    targetQVerId,
    material.source_guidance_item_id,
  );
  const pending = branchStore.questionHighlightTarget;
  if (targetBranchId !== props.branchId || (child.value && !isDualActive.value)) {
    await router.push({
      name: 'branch',
      params: { treeId: props.treeId, branchId: targetBranchId },
    });
  }
  if (targetQVerId && pending === branchStore.questionHighlightTarget) {
    try {
      await branchStore.openVersionView(targetQVerId, undefined, {
        branchId: targetBranchId,
        current: () => branchStore.questionHighlightTarget === pending,
      });
    } catch {
      if (branchStore.questionHighlightTarget === pending) {
        branchStore.clearQuestionHighlight();
        pushToast('未能找到这条附件所在的提问，请重试', { variant: 'warning' });
      }
    }
  }
}

function handleAskHarnessFromPreview(payload: {
  attachmentId: string;
  targetComposerBranchId: string | null;
  targetChildKey?: string;
}) {
  if (payload.targetChildKey) {
    if (
      child.value?.key !== payload.targetChildKey ||
      child.value.parentBranchId !== payload.targetComposerBranchId
    )
      return;
    branchStore.toggleChildFocusAttachment(payload.attachmentId, true);
    void nextTick(() => {
      childPaneRef.value?.focusComposer();
    });
    pushToast('已在新分支引用文件，输入问题后即可发送', { variant: 'info' });
    return;
  }

  const targetBranchId =
    payload.targetComposerBranchId ??
    (isDualActive.value && branchStore.activeComposerPane === 'parent' && parentBranchId.value
      ? parentBranchId.value
      : props.branchId);

  if (branchStore.historicalViewByBranch[targetBranchId]?.is_historical) {
    pushToast('历史版本只读，回到最新对话后才能继续提问', { variant: 'warning' });
    return;
  }

  branchStore.addQuestionFocusAttachment(targetBranchId, payload.attachmentId);
  const isParentTarget = isDualActive.value && targetBranchId === parentBranchId.value;
  branchStore.setActiveComposerPane(isParentTarget ? 'parent' : 'current');
  void nextTick(() => {
    if (isParentTarget) {
      parentPaneRef.value?.focusComposer();
    } else {
      currentPaneRef.value?.focusComposer();
    }
  });
  pushToast('已引用文件，输入问题后即可发送', { variant: 'info' });
}

watch(rightSidebar.coversConversation, (full) => {
  if (full) anchorPopover.value = null;
});
const visibleSelection = computed(() => {
  if (rightSidebar.coversConversation.value) return null;
  const sel = branchStore.activeSelection;
  if (sel?.sideOnly && !rightSidebar.sideAllowed.value) return null;
  if (!sel || blocked.value || branchStore.versionBusy(sel.branchId)) return null;
  const isVisibleBranch =
    sel.branchId === props.branchId ||
    (isDualActive.value && sel.branchId === parentBranchId.value);
  if (!isVisibleBranch) return null;
  if (branchStore.historicalViewByBranch[sel.branchId]?.is_historical) return null;
  return sel;
});

async function loadParentBranch(targetParentId: string, fresh = false) {
  const visit = ++parentSeq;
  parentLoadError.value = null;
  try {
    const alreadyCached = Boolean(branchStore.branchesById[targetParentId]);
    await recoverRead(
      () => branchStore.loadBranch(targetParentId, { silent: alreadyCached, fresh, setCurrent: false }),
      () => parentSeq === visit && parentBranchId.value === targetParentId,
    );
  } catch (err) {
    if (parentSeq === visit && parentBranchId.value === targetParentId) {
      parentLoadError.value = err instanceof Error ? err.message : '加载上级对话失败';
    }
  }
}

async function syncRouteTarget(treeId: string, branchId: string, fresh = false) {
  const visit = ++targetSeq;
  const current = () => visit === targetSeq && props.treeId === treeId && props.branchId === branchId;
  loadError.value = null;
  anchorPopover.value = null;
  branchStore.clearActiveSelection();

  try {
    if (treeStore.currentTreeId !== treeId || !treeStore.treeDetailsById[treeId]) {
      await recoverRead(() => treeStore.loadTree(treeId), current);
    }
    if (!current()) return;
    if (!treeStore.treeDetailsById[treeId]?.branches.some((b) => b.id === branchId)) {
      const fallbackRoot = treeStore.treeDetailsById[treeId]?.root_branch_id;
      if (fallbackRoot && fallbackRoot !== branchId) {
        await router.replace({
          name: 'branch',
          params: { treeId, branchId: fallbackRoot },
        });
        return;
      }
      await router.replace({ name: 'home' });
      return;
    }
    await recoverRead(
      () => branchStore.loadBranch(branchId, { setCurrent: true, fresh, tree: treeId }),
      current,
    );
  } catch (err) {
    if (current()) {
      loadError.value = err instanceof Error ? err.message : '加载对话失败';
    }
  }
}

async function triggerAutoLocateLeft(branchId: string, source: BranchOrigin) {
  const seq = ++leftLocateRequestSeq;
  try {
    await branchStore.openVersionView(source.anchor.message_version_id, source.anchor, {
      branchId: source.parent_branch_id,
      targetPane: 'parent',
      current: () =>
        seq === leftLocateRequestSeq &&
        props.branchId === branchId &&
        isDualActive.value &&
        !blocked.value,
    });
  } catch {
    // 自动定位失败时静默降级，不阻断正常阅读
  }
}

watch(
  () => ({ treeId: props.treeId, branchId: props.branchId, draft: child.value }),
  ({ treeId, branchId, draft }, prev) => {
    // 首问创建成功时，左栏仍是原来的来源面板，不重新滚动定位。
    const created = branchStore.childCreated;
    const switched = !draft && branchStore.switchCreated?.branchId === branchId &&
      branchStore.switchCreated.visit + 1 === branchStore.switchVisit;
    autoLocatedLeftForVisit.value =
      isDualActive.value &&
      !draft &&
      (switched || (created?.branchId === branchId &&
      prev?.draft?.requestId === created.requestId));
    leftLocateRequestSeq += 1;

    // 层级深度变化时（切向父/祖或子/后代），在 DOM 更新前抓取旧窗口快照并触发 GPU 推挤过渡
    if (prev) {
      const fromNode = treeStore.getBranchById(prev.branchId);
      const toNode = treeStore.getBranchById(branchId);
      // 首问路由使用父节点 ID，但打开首问时已经进入子层。
      const direction = resolveLayerTransitionDirection(
        fromNode && { depth: fromNode.depth + (prev.draft ? 1 : 0) },
        toNode && { depth: toNode.depth + (draft ? 1 : 0) },
        prev.treeId === treeId,
      );

      const seq = ++transitionSeq;
      activeSlideTransition?.cancel();
      activeSlideTransition = null;

      if (!switched && direction !== 'none' && workspaceStageRef.value && splitContainerRef.value) {
        const wasDual =
          viewMode.value === 'dual' &&
          allowDual.value &&
          Boolean(prev.draft || fromNode?.parent_branch_id);
        const ghost = captureTransitionGhost(splitContainerRef.value);
        activeTransitionDir.value = direction;

        void nextTick(() => {
          if (seq !== transitionSeq) return;
          const stageEl = workspaceStageRef.value;
          const contentEl = splitContainerRef.value;
          if (!stageEl || !contentEl) {
            activeTransitionDir.value = 'none';
            return;
          }
          const distancePx = computeSlideDistancePx(
            stageEl.getBoundingClientRect().width,
            direction,
            wasDual,
            isDualActive.value,
            leftPanePercent.value,
          );
          activeSlideTransition = playLayerSlideTransition({
            stageEl,
            contentEl,
            ghost,
            direction,
            distancePx,
            onSettled: () => {
              if (seq === transitionSeq) {
                activeTransitionDir.value = 'none';
                activeSlideTransition = null;
              }
            },
          });
        });
      } else {
        activeTransitionDir.value = 'none';
      }
    }

    if (prev?.treeId !== treeId || prev.branchId !== branchId) {
      void syncRouteTarget(treeId, branchId);
    }
  },
  { immediate: true, flush: 'pre' },
);

watch(
  [isDualActive, parentBranchId],
  ([dual, parentId]) => {
    if (dual && parentId) {
      branchStore.setSecondaryBranch(parentId);
      if (!child.value || !branchStore.branchesById[parentId]) void loadParentBranch(parentId);
    } else {
      parentLoadError.value = null;
      branchStore.setSecondaryBranch(null);
    }
  },
  { immediate: true },
);

// 打开非根分支时若已处于双层视图，或打开后首次从单层切为双层视图，均在左侧自动定位该节点的来源原文一次；
// 停留在同一节点反复切换单/双层时不再重复触发自动定位。
// 注意：若有显式「定位来源问题」请求，优先执行来源问题定位，不抢占。
watch(
  [isDualActive, () => props.branchId, () => currentBranch.value?.source ?? null],
  ([dual, bId, source]) => {
    if (child.value || !dual || !source || autoLocatedLeftForVisit.value) return;
    if (currentBranch.value?.id !== bId) return;
    if (branchStore.questionHighlightTarget) return;
    autoLocatedLeftForVisit.value = true;
    void triggerAutoLocateLeft(bId, source);
  },
  { immediate: true },
);

function handleUpdateViewMode(mode: WorkspaceViewMode) {
  settingsStore.setWorkspaceViewMode(mode);
  if (mode === 'dual' && allowDual.value && !parentBranchId.value) {
    pushToast('已开启双栏对照：当前是主对话，进入任意分支后左侧会自动显示上级对话', {
      variant: 'info',
    });
  }
}

async function openSource(branchId:string, version:string) {
  const target = { name:'branch',params:{treeId:props.treeId,branchId} };
  const current = () => router.currentRoute.value.params.branchId === branchId;
  try {
    await (navigation ? navigation.go(target) : router.push(target));
    if (current()) await branchStore.openVersionView(version, undefined, {branchId,targetPane:'primary',current});
  } catch (error) {
    if (current()) pushToast(error instanceof Error ? error.message : '原对话定位失败', { variant: 'danger' });
  }
}

function navigateBranch(targetBranchId: string) {
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  const target = { name: 'branch', params: { treeId: props.treeId, branchId: targetBranchId } };
  if (navigation) void navigation.go(target);
  else void router.push(target);
}

async function handleJumpToParent() {
  const parentId = parentBranchId.value;
  const anchor = parentAnchor.value;
  if (!parentId || !anchor) return;
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  const dual = isDualActive.value;
  const target = { name: 'branch', params: { treeId: props.treeId, branchId: parentId } };
  const path = router.resolve(target).fullPath;
  const current = () => (opening.value?.path ?? router.currentRoute.value.fullPath) === path;
  try {
    if (dual) branchStore.clearJumpHighlight();
    await (navigation ? navigation.go(target) : router.push(target));
    if (!dual && current()) {
      await branchStore.openVersionView(anchor.message_version_id, anchor, {
        branchId: parentId,
        targetPane: 'primary',
        current,
      });
    }
  } catch (err) {
    if (current())
      pushToast(err instanceof Error ? err.message : '返回上级对话失败', { variant: 'danger' });
  }
}

function handleBranchSource(payload: {
  branchId: string;
  anchor: AnchorInput;
  sideOnly?: boolean;
  rect: { top: number; left: number; width: number; height: number };
}) {
  if (payload.anchor.kind === 'answer') {
    anchorPopover.value = null;
    startChild(payload.branchId, payload.anchor);
    window.getSelection()?.removeAllRanges();
    return;
  }
  branchStore.setActiveSelection({
    branchId: payload.branchId,
    anchor: payload.anchor,
    sideOnly: payload.sideOnly,
    rect: payload.rect,
  });
}

function addToChat(note: string, focusComposer: boolean) {
  const sel = visibleSelection.value;
  if (!sel || isMobile.value || branchStore.questionFilesLocked(sel.branchId)) return;
  const { quotes, body } = splitQuestion(branchStore.getDraft(sel.branchId));
  quotes.push({ text: sel.anchor.exact_text, note });
  const full = formatQuestion(quotes, body);
  const spans = branchStore.questionDraftsByBranch[sel.branchId]?.path_spans;
  branchStore.setDraft(sel.branchId, full, shift(spans, pointCount(full) - pointCount(branchStore.getDraft(sel.branchId))));
  branchStore.clearActiveSelection();
  window.getSelection()?.removeAllRanges();
  if (!focusComposer) return;
  const parent = isDualActive.value && sel.branchId === parentBranchId.value;
  (parent ? parentPaneRef : currentPaneRef).value?.focusComposer();
}

function addToSideChat() {
  const sel = visibleSelection.value;
  if (!sel || !rightSidebar.sideAllowed.value) return;
  rightSidebar.side.start(sel.branchId, {
    branch_id: sel.branchId,
    version: sel.anchor.message_version_id,
    text: sel.anchor.exact_text,
  });
  branchStore.clearActiveSelection();
  window.getSelection()?.removeAllRanges();
}

function handleOpenChild() {
  const sel = visibleSelection.value;
  if (!sel) return;
  startChild(sel.branchId, sel.anchor);
  window.getSelection()?.removeAllRanges();
}

function startChild(branchId: string, anchor: AnchorInput) {
  branchStore.clearActiveSelection();
  if (blocked.value && !(keepParent.value && branchId === parentBranchId.value)) return;
  const draft = branchStore.stageChild(branchId, anchor);
  if (child.value && (draft === child.value.draftId || draft === child.value.key)) {
    childPaneRef.value?.focusComposer();
    return;
  }
  void router.push({
    name: 'branch',
    params: { treeId: props.treeId, branchId },
    query: { draft },
  });
}

function startResizeSplit(event: MouseEvent) {
  if (!isDualActive.value) return;
  event.preventDefault();
  isResizingSplit.value = true;
  document.body.style.cursor = 'col-resize';
  document.body.style.userSelect = 'none';
}

function onSplitMouseMove(event: MouseEvent) {
  if (!isResizingSplit.value || !splitContainerRef.value) return;
  const rect = splitContainerRef.value.getBoundingClientRect();
  if (rect.width <= 0) return;
  const ratio = ((event.clientX - rect.left) / rect.width) * 100;
  leftPanePercent.value = clamp(Math.round(ratio * 10) / 10, MIN_SPLIT_RATIO, MAX_SPLIT_RATIO);
}

function stopResizeSplit() {
  if (!isResizingSplit.value) return;
  isResizingSplit.value = false;
  document.body.style.cursor = '';
  document.body.style.userSelect = '';
  device.write(splitKey, String(leftPanePercent.value));
}

function syncReadOnVisibility() {
  if (document.visibilityState === 'visible') {
    branchStore.syncVisibleReadState();
  }
}

watch(
  () => [
    branchStore.currentBranchId,
    branchStore.secondaryBranchId,
    Boolean(child.value),
    Boolean(branchStore.activeSession),
    branchStore.branchesById[props.branchId]?.event_version ?? 0,
    branchStore.branchesById[props.branchId]?.unread ?? null,
    treeStore.getBranchById(props.branchId)?.event_version ?? 0,
    treeStore.getBranchById(props.branchId)?.unread ?? null,
    branchStore.historicalViewByBranch[props.branchId]?.is_historical ?? false,
    parentBranchId.value ? (branchStore.branchesById[parentBranchId.value]?.event_version ?? 0) : 0,
    parentBranchId.value ? (branchStore.branchesById[parentBranchId.value]?.unread ?? null) : null,
    parentBranchId.value ? (treeStore.getBranchById(parentBranchId.value)?.event_version ?? 0) : 0,
    parentBranchId.value ? (treeStore.getBranchById(parentBranchId.value)?.unread ?? null) : null,
    parentBranchId.value
      ? (branchStore.historicalViewByBranch[parentBranchId.value]?.is_historical ?? false)
      : false,
  ],
  () => {
    branchStore.syncVisibleReadState();
  },
  { immediate: true },
);

onMounted(() => {
  branchStore.setViewMounted(true);
  document.addEventListener('visibilitychange', syncReadOnVisibility);
  window.addEventListener('mousemove', onSplitMouseMove);
  window.addEventListener('mouseup', stopResizeSplit);
});

onBeforeUnmount(() => {
  branchStore.setViewMounted(false);
  document.removeEventListener('visibilitychange', syncReadOnVisibility);
  if (isResizingSplit.value) {
    document.body.style.cursor = document.body.style.userSelect = '';
    isResizingSplit.value = false;
  }
  targetSeq++;
  parentSeq++;
  leftLocateRequestSeq++;
  activeSlideTransition?.cancel();
  activeSlideTransition = null;
  window.removeEventListener('mousemove', onSplitMouseMove);
  window.removeEventListener('mouseup', stopResizeSplit);
  branchStore.setSecondaryBranch(null);
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <WorkspaceSplit class="min-h-0 flex-1">
      <template #header>
        <WorkspaceHeader
          :title="newChat ? '新聊天' : undefined"
          :ancestor-path="ancestorPath"
          :children-map="treeStore.childrenMap"
          :composing-child="!!child"
          :is-mobile="isMobile"
          :is-sidebar-collapsed="workspaceActions?.isSidebarCollapsed.value ?? false"
          :view-mode="viewMode"
          :dual-unavailable="!allowDual"
          :can-open-panorama="currentBranch?.tree_id === treeId"
          :has-parent="!!parentBranchId"
          :parent-anchor="parentAnchor"
          @open-sidebar="workspaceActions?.openSidebar()"
          @select-branch="navigateBranch"
          @jump-parent="handleJumpToParent"
          @update:view-mode="handleUpdateViewMode"
          @open-panorama="workspaceActions?.openPanorama()"
        />
      </template>
      <div
        ref="workspaceStageRef"
        data-testid="workspace-stage"
        :data-transition-direction="activeTransitionDir"
        class="relative flex min-h-0 min-w-0 flex-1 overflow-hidden bg-[var(--bg-canvas)]"
      >
        <div
          ref="splitContainerRef"
          class="flex h-full w-full min-h-0 flex-1 overflow-hidden bg-[var(--bg-canvas)]"
        >
          <template v-if="isDualActive && parentBranchId">
            <div
              class="flex min-h-0 shrink-0 flex-col overflow-hidden"
              :style="{ width: `${leftPanePercent}%` }"
            >
              <BranchPane
                ref="parentPaneRef"
                :inert="blocked && !keepParent"
                :branch-id="parentBranchId"
                role="parent"
                :load-error="parentLoadError"
                @jump-child="navigateBranch" @open-source="openSource"
                @open-anchor-popover="anchorPopover = $event"
                @branch-source="handleBranchSource"
                @reload="loadParentBranch($event, true)"
                @activate-pane="branchStore.setActiveComposerPane('parent')"
                @open-materials="handleOpenMaterialsForPane('parent')"
              />
            </div>

            <!-- 双层视图拖拽分栏手柄 (30% ~ 70%) -->
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="调整左右两栏宽度"
              data-testid="dual-split-handle"
              class="relative -mx-[3px] z-10 w-1.5 shrink-0 cursor-col-resize after:pointer-events-none after:absolute after:inset-y-0 after:left-1/2 after:-translate-x-1/2 after:transition-[width,background-color] after:duration-150"
              :class="
                isResizingSplit
                  ? 'after:w-[2px] after:bg-[var(--control-outline)]'
                  : 'after:w-px after:bg-[var(--border-default)] hover:after:w-[2px] hover:after:bg-[var(--control-outline)]/70'
              "
              @mousedown="startResizeSplit"
            />
          </template>

          <ChildPane
            v-if="child"
            :key="child.key"
            ref="childPaneRef"
            :inert="blocked"
            :session="child"
            :dual="isDualActive"
            @open-materials="handleOpenMaterialsForPane('current')"
            @discarded="navigateBranch(branchId)"
          />
          <BranchPane
            v-else
            ref="currentPaneRef"
            :inert="blocked"
            :branch-id="branchId"
            :role="isDualActive ? 'current' : 'single'"
            :load-error="loadError"
            @jump-child="navigateBranch" @open-source="openSource"
            @open-anchor-popover="anchorPopover = $event"
            @branch-source="handleBranchSource"
            @reload="syncRouteTarget(treeId, branchId, true)"
            @activate-pane="branchStore.setActiveComposerPane('current')"
            @open-materials="handleOpenMaterialsForPane('current')"
          />
        </div>
        <OpeningFeedback
          v-if="blocked && opening && navigation"
          :style="keepParent ? { left: leftPanePercent + '%' } : undefined"
          :started="opening.started"
          :error="navigation.error.value"
          can-cancel
          @retry="navigation.retry"
          @cancel="navigation.cancel"
        />
      </div>

      <template #sidebar>
        <RightSidebar v-if="!branchStore.activeSession" :mobile="isMobile" :inert="blocked">
          <MaterialsPanel
            :is-mobile="isMobile"
            :is-dual-active="isDualActive"
            :active-pane="branchStore.activeComposerPane"
            :current-branch-id="branchId"
            :parent-branch-id="parentBranchId"
            @switch-pane="branchStore.setActiveComposerPane($event)"
            @locate-source="handleLocateSourceQuestion"
          />
        </RightSidebar>
      </template>
    </WorkspaceSplit>

    <!-- 划词正上方浮条（支持左侧上一层与右侧当前层任一有效选区） -->
    <SelectionPopover
      v-if="visibleSelection"
      :selection="visibleSelection"
      :allow-quote="!isMobile && !visibleSelection.sideOnly"
      :allow-side="rightSidebar.sideAllowed.value"
      :locked="branchStore.questionFilesLocked(visibleSelection.branchId)"
      @add-to-side="addToSideChat"
      @start-quote="visibleSelection.editingQuote = true"
      @add-to-chat="addToChat"
      @create-child="handleOpenChild"
      @dismiss="branchStore.clearActiveSelection()"
    />

    <!-- 重叠锚点多子分支选择浮层 -->
    <AnchorBranchesPopover
      v-if="anchorPopover"
      :anchors="anchorPopover.anchors"
      :rect="anchorPopover.rect"
      @select-branch="navigateBranch"
      @close="anchorPopover = null"
    />

    <!-- 受控附件悬浮预览与站内只读查看器 -->
    <AttachmentPreviewPopover @ask-harness="handleAskHarnessFromPreview" />
    <AttachmentViewerModal @ask-harness="handleAskHarnessFromPreview" />
  </div>
</template>
