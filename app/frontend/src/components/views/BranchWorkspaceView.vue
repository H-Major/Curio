<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import AttachmentPreviewPopover from '@/components/attachments/AttachmentPreviewPopover.vue';
import AttachmentViewerModal from '@/components/attachments/AttachmentViewerModal.vue';
import MaterialsDrawer from '@/components/attachments/MaterialsDrawer.vue';
import AnchorBranchesPopover from '@/components/workspace/AnchorBranchesPopover.vue';
import BranchPane from '@/components/workspace/BranchPane.vue';
import ChildBranchDrawer from '@/components/workspace/ChildBranchDrawer.vue';
import SelectionPopover from '@/components/workspace/SelectionPopover.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import WorkspaceStatusBar from '@/components/workspace/WorkspaceStatusBar.vue';
import {
  type ActiveSlideTransition,
  type LayerTransitionDirection,
  captureTransitionGhost,
  computeSlideDistancePx,
  playLayerSlideTransition,
  resolveLayerTransitionDirection,
} from '@/lib/layerTransition';
import { pushToast } from '@/lib/toast';
import { clamp } from '@/lib/utils';
import { useBranchStore, useSettingsStore, useTreeStore } from '@/stores';
import type { WorkspaceViewMode } from '@/stores/settings';
import type {
  AnchorInput,
  AnchorRecord,
  BranchSourceInfo,
  DraftRecord,
  MaterialRecord,
} from '@/types/api';

const STORAGE_SPLIT_KEY = 'curiotree.dual.splitRatio';
const MIN_SPLIT_RATIO = 30;
const MAX_SPLIT_RATIO = 70;
const DEFAULT_SPLIT_RATIO = 50;

const props = defineProps<{
  treeId: string;
  branchId: string;
}>();

const router = useRouter();
const treeStore = useTreeStore();
const branchStore = useBranchStore();
const settingsStore = useSettingsStore();

const workspaceActions = inject<{
  isMobile: { value: boolean };
  isSidebarCollapsed: { value: boolean };
  openSidebar: () => void;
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
const statusBarRef = ref<InstanceType<typeof WorkspaceStatusBar> | null>(null);
const currentPaneRef = ref<InstanceType<typeof BranchPane> | null>(null);
const parentPaneRef = ref<InstanceType<typeof BranchPane> | null>(null);
const childDrawerRef = ref<InstanceType<typeof ChildBranchDrawer> | null>(null);
const mobileMaterialsOpen = ref(false);
const isResizingSplit = ref(false);
const activeTransitionDir = ref<LayerTransitionDirection>('none');
let activeSlideTransition: ActiveSlideTransition | null = null;
let transitionSeq = 0;

function loadInitialSplitRatio(): number {
  if (typeof localStorage === 'undefined') return DEFAULT_SPLIT_RATIO;
  const stored = localStorage.getItem(STORAGE_SPLIT_KEY);
  if (stored === null) return DEFAULT_SPLIT_RATIO;
  const raw = Number(stored);
  return Number.isFinite(raw) ? clamp(raw, MIN_SPLIT_RATIO, MAX_SPLIT_RATIO) : DEFAULT_SPLIT_RATIO;
}

const leftPanePercent = ref(loadInitialSplitRatio());

const currentBranch = computed(() => branchStore.branchesById[props.branchId] ?? null);
const ancestorPath = computed(() => treeStore.getAncestorPath(props.branchId));
const isMobile = computed(() => workspaceActions?.isMobile.value ?? false);
const viewMode = computed<WorkspaceViewMode>(() => settingsStore.localPrefs.workspaceViewMode);

const parentBranchId = computed<string | null>(() => {
  const fromTree = treeStore.getBranchById(props.branchId)?.parent_branch_id ?? null;
  if (fromTree) return fromTree;
  return currentBranch.value?.parent_branch_id ?? null;
});

const isDualActive = computed<boolean>(
  () => viewMode.value === 'dual' && !isMobile.value && Boolean(parentBranchId.value),
);

const materialsDrawerOpen = computed<boolean>({
  get: () =>
    isMobile.value ? mobileMaterialsOpen.value : settingsStore.localPrefs.materialsDrawerOpen,
  set: (val: boolean) => {
    if (isMobile.value) {
      if (val) workspaceActions?.closeMobileSidebar?.();
      mobileMaterialsOpen.value = val;
    } else {
      settingsStore.setMaterialsDrawerOpen(val);
    }
  },
});

function handleOpenMaterialsForPane(pane: 'current' | 'parent') {
  const prevPane = branchStore.activeComposerPane;
  branchStore.setActiveComposerPane(pane);
  if (materialsDrawerOpen.value && prevPane === pane) {
    materialsDrawerOpen.value = false;
  } else {
    materialsDrawerOpen.value = true;
  }
}

function handleResumeChildDraft(draft: DraftRecord) {
  branchStore.openChildDrawerFromSavedDraft(draft);
}

async function handleLocateSourceQuestion(material: MaterialRecord) {
  const targetBranchId = material.source_branch_id;
  const targetMsgId = material.source_question_message_id;
  const targetQVerId = material.source_question_version_id;

  branchStore.setQuestionHighlight(targetBranchId, targetMsgId, targetQVerId);

  if (targetBranchId !== props.branchId) {
    await router.push({
      name: 'branch',
      params: { treeId: props.treeId, branchId: targetBranchId },
    });
  } else {
    // 若该问题版本不在当前续问路径（例如历史版本），按只读方式打开而不激活旧路径
    const detail = branchStore.branchesById[targetBranchId];
    const onCurrentPath = Boolean(
      detail?.turns.some((t) => t.question_message_id === targetMsgId),
    );
    if (!onCurrentPath && targetQVerId) {
      try {
        await branchStore.openVersionView(targetQVerId);
      } catch {
        // 忽略只读版本定位降级
      }
    }
  }
}

function handleAskHarnessFromPreview(payload: {
  attachmentId: string;
  targetComposerBranchId: string | null;
  targetIsChildDrawer: boolean;
}) {
  if (payload.targetIsChildDrawer && branchStore.childDrawer.open) {
    branchStore.addChildFocusAttachment(payload.attachmentId);
    void nextTick(() => {
      childDrawerRef.value?.focusQuestion();
    });
    pushToast('已将该资料设为子分支首问重点，请输入问题后主动发送', { variant: 'info' });
    return;
  }

  const targetBranchId =
    payload.targetComposerBranchId ??
    (isDualActive.value && branchStore.activeComposerPane === 'parent' && parentBranchId.value
      ? parentBranchId.value
      : props.branchId);

  if (branchStore.historicalViewByBranch[targetBranchId]?.is_historical) {
    pushToast('历史版本仅可查看，返回当前路径后可提问', { variant: 'warning' });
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
  pushToast('已将该资料设为本轮重点，请输入问题后发送', { variant: 'info' });
}

const visibleSelection = computed(() => {
  const sel = branchStore.activeSelection;
  if (!sel) return null;
  const isVisibleBranch =
    sel.branchId === props.branchId || (isDualActive.value && sel.branchId === parentBranchId.value);
  if (!isVisibleBranch) return null;
  if (branchStore.historicalViewByBranch[sel.branchId]?.is_historical) return null;
  return sel;
});

async function loadParentBranch(targetParentId: string) {
  parentLoadError.value = null;
  try {
    const alreadyCached = Boolean(branchStore.branchesById[targetParentId]);
    await branchStore.loadBranch(targetParentId, {
      silent: alreadyCached,
      setCurrent: false,
    });
  } catch (err) {
    parentLoadError.value = err instanceof Error ? err.message : '加载上一层分支失败';
  }
}

async function syncRouteTarget(treeId: string, branchId: string) {
  loadError.value = null;
  anchorPopover.value = null;
  branchStore.clearActiveSelection();

  try {
    if (treeStore.currentTreeId !== treeId || !treeStore.treeDetailsById[treeId]) {
      await treeStore.loadTree(treeId);
    }
    if (!treeStore.hasBranch(branchId)) {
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
    treeStore.expandAncestors(branchId);
    await branchStore.loadBranch(branchId, { setCurrent: true });
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '加载分支失败';
    // 若树或分支不存在则回退到首页
    if (treeStore.trees.length > 0) {
      const first = treeStore.trees[0];
      if (first.id !== treeId) {
        await router.replace({
          name: 'branch',
          params: { treeId: first.id, branchId: first.root_branch_id },
        });
        return;
      }
    }
  }
}

async function triggerAutoLocateLeft(branchId: string, source: BranchSourceInfo) {
  const seq = ++leftLocateRequestSeq;
  try {
    const res = await branchStore.openVersionView(
      source.anchor.message_version_id,
      source.anchor,
      { targetPane: 'parent' },
    );
    if (seq !== leftLocateRequestSeq || props.branchId !== branchId || !isDualActive.value) {
      if (branchStore.jumpHighlightTarget?.branchId === res.branch_id) {
        branchStore.clearJumpHighlight();
      }
    }
  } catch {
    // 自动定位失败时静默降级，不阻断正常阅读
  }
}

watch(
  () => [props.treeId, props.branchId] as const,
  ([tId, bId], prev) => {
    autoLocatedLeftForVisit.value = false;
    leftLocateRequestSeq += 1;

    // 层级深度变化时（切向父/祖或子/后代），在 DOM 更新前抓取旧窗口快照并触发 GPU 推挤过渡
    if (prev) {
      const [oldTreeId, oldBranchId] = prev;
      const fromNode = treeStore.getBranchById(oldBranchId);
      const toNode = treeStore.getBranchById(bId);
      const direction = resolveLayerTransitionDirection(fromNode, toNode, oldTreeId === tId);

      activeSlideTransition?.cancel();
      activeSlideTransition = null;

      if (direction !== 'none' && workspaceStageRef.value && splitContainerRef.value) {
        const wasDual =
          viewMode.value === 'dual' && !isMobile.value && Boolean(fromNode?.parent_branch_id);
        const ghost = captureTransitionGhost(splitContainerRef.value);
        const seq = ++transitionSeq;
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

    void syncRouteTarget(tId, bId);
  },
  { immediate: true, flush: 'pre' },
);

watch(
  [isDualActive, parentBranchId],
  ([dual, parentId]) => {
    if (dual && parentId) {
      branchStore.setSecondaryBranch(parentId);
      void loadParentBranch(parentId);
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
    if (!dual || !source || autoLocatedLeftForVisit.value) return;
    if (currentBranch.value?.id !== bId) return;
    if (branchStore.questionHighlightTarget) return;
    autoLocatedLeftForVisit.value = true;
    void triggerAutoLocateLeft(bId, source);
  },
  { immediate: true },
);

function handleUpdateViewMode(mode: WorkspaceViewMode) {
  settingsStore.setWorkspaceViewMode(mode);
  if (mode === 'dual' && !isMobile.value && !parentBranchId.value) {
    pushToast('已开启双层视图：当前为根分支，进入任意子分支后左侧将同步显示上一层', {
      variant: 'info',
    });
  }
}

function navigateBranch(targetBranchId: string) {
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  void router.push({
    name: 'branch',
    params: { treeId: props.treeId, branchId: targetBranchId },
  });
}

async function handleJumpToParent(source: BranchSourceInfo) {
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  try {
    const isDualMode = viewMode.value === 'dual' && !isMobile.value;
    if (isDualMode) {
      // 双层视图下点击「返回上一层」：原上一层移至右侧保持位置不动；
      // 若其存在再上一层，新节点打开后由上方双层访问监听在左侧自动定位其来源原文一次
      branchStore.clearJumpHighlight();
      await router.push({
        name: 'branch',
        params: { treeId: props.treeId, branchId: source.parent_branch_id },
      });
      return;
    }

    // 单层视图下点击「返回上一层」：切至父分支并在主面板自动定位原选区一次
    await branchStore.openVersionView(source.anchor.message_version_id, source.anchor, {
      targetPane: 'primary',
    });
    await router.push({
      name: 'branch',
      params: { treeId: props.treeId, branchId: source.parent_branch_id },
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '返回上一层失败', { variant: 'danger' });
  }
}

async function handleLocateSourceInParent(source: BranchSourceInfo) {
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  try {
    await branchStore.openVersionView(source.anchor.message_version_id, source.anchor, {
      targetPane: 'parent',
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '定位原文失败', { variant: 'danger' });
  }
}

function handleValidSelection(payload: {
  branchId: string;
  anchor: AnchorInput;
  rect: { top: number; left: number; width: number; height: number };
}) {
  branchStore.setActiveSelection({
    branchId: payload.branchId,
    anchor: payload.anchor,
    rect: payload.rect,
  });
}

function handleOpenCreateDrawer() {
  const sel = visibleSelection.value;
  if (!sel) return;
  branchStore.openChildDrawer(sel.branchId, sel.anchor, sel.rect);
  window.getSelection()?.removeAllRanges();
}

function handleFocusModelPicker() {
  statusBarRef.value?.focusModelPicker();
}

function handleChildBranchCreated(result: { treeId: string; branchId: string; runId: string | null }) {
  pushToast('已创建子分支并开始回答首问', { variant: 'success' });
  void router.push({
    name: 'branch',
    params: { treeId: result.treeId || props.treeId, branchId: result.branchId },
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
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem(STORAGE_SPLIT_KEY, String(leftPanePercent.value));
  }
}

onMounted(() => {
  window.addEventListener('mousemove', onSplitMouseMove);
  window.addEventListener('mouseup', stopResizeSplit);
});

onBeforeUnmount(() => {
  activeSlideTransition?.cancel();
  activeSlideTransition = null;
  window.removeEventListener('mousemove', onSplitMouseMove);
  window.removeEventListener('mouseup', stopResizeSplit);
  branchStore.setSecondaryBranch(null);
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <!-- 顶部面包屑导航 + 右上角单/双层视图切换 -->
    <WorkspaceHeader
      :ancestor-path="ancestorPath"
      :is-mobile="isMobile"
      :is-sidebar-collapsed="workspaceActions?.isSidebarCollapsed.value ?? false"
      :view-mode="viewMode"
      :has-parent-branch="Boolean(parentBranchId)"
      @open-sidebar="
        mobileMaterialsOpen = false;
        workspaceActions?.openSidebar();
      "
      @select-branch="navigateBranch"
      @update:view-mode="handleUpdateViewMode"
    />

    <!-- 工作区主体：单层/双层对话区 + 右侧可折叠资料栏 -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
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
                :branch-id="parentBranchId"
                role="parent"
                :load-error="parentLoadError"
                @jump-child="navigateBranch"
                @jump-parent="handleJumpToParent"
                @focus-branch="navigateBranch"
                @open-anchor-popover="anchorPopover = $event"
                @valid-selection="handleValidSelection"
                @reload="loadParentBranch"
                @focus-model-picker="handleFocusModelPicker"
                @activate-pane="branchStore.setActiveComposerPane('parent')"
                @open-materials="handleOpenMaterialsForPane('parent')"
                @resume-child-draft="handleResumeChildDraft"
              />
            </div>

            <!-- 双层视图拖拽分栏手柄 (30% ~ 70%) -->
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="调整双层视图左右宽度"
              data-testid="dual-split-handle"
              class="relative w-1 shrink-0 cursor-col-resize border-r border-[var(--border-default)] transition-colors"
              :class="
                isResizingSplit ? 'bg-[var(--accent-primary)]/40' : 'hover:bg-[var(--accent-primary)]/25'
              "
              @mousedown="startResizeSplit"
            />

            <BranchPane
              ref="currentPaneRef"
              :branch-id="branchId"
              role="current"
              :load-error="loadError"
              :show-locate-in-parent="true"
              @jump-child="navigateBranch"
              @jump-parent="handleJumpToParent"
              @locate-parent="handleLocateSourceInParent"
              @open-anchor-popover="anchorPopover = $event"
              @valid-selection="handleValidSelection"
              @reload="syncRouteTarget(treeId, branchId)"
              @focus-model-picker="handleFocusModelPicker"
              @activate-pane="branchStore.setActiveComposerPane('current')"
              @open-materials="handleOpenMaterialsForPane('current')"
              @resume-child-draft="handleResumeChildDraft"
            />
          </template>

          <BranchPane
            v-else
            ref="currentPaneRef"
            :branch-id="branchId"
            role="single"
            :load-error="loadError"
            @jump-child="navigateBranch"
            @jump-parent="handleJumpToParent"
            @open-anchor-popover="anchorPopover = $event"
            @valid-selection="handleValidSelection"
            @reload="syncRouteTarget(treeId, branchId)"
            @focus-model-picker="handleFocusModelPicker"
            @activate-pane="branchStore.setActiveComposerPane('current')"
            @open-materials="handleOpenMaterialsForPane('current')"
            @resume-child-draft="handleResumeChildDraft"
          />
        </div>
      </div>

      <!-- 可折叠右侧资料栏（宽屏分栏 / 窄屏抽屉，双层视图严格跟随当前活动面板） -->
      <MaterialsDrawer
        v-model:open="materialsDrawerOpen"
        :is-mobile="isMobile"
        :is-dual-active="isDualActive"
        :active-pane="branchStore.activeComposerPane"
        :current-branch-id="branchId"
        :parent-branch-id="parentBranchId"
        @switch-pane="branchStore.setActiveComposerPane($event)"
        @locate-source="handleLocateSourceQuestion"
      />
    </div>

    <!-- 页面最底部统一状态栏：单双层视图共用同一套模型/思考强度选择与 5h/Week 额度显示 -->
    <WorkspaceStatusBar ref="statusBarRef" />

    <!-- 划词正上方浮条（支持左侧上一层与右侧当前层任一有效选区） -->
    <SelectionPopover
      v-if="visibleSelection"
      :selection="visibleSelection"
      @create-child="handleOpenCreateDrawer"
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

    <!-- 划词位置附近浮出的新建子分支控件（含 preparing 冻结态与附件草稿） -->
    <ChildBranchDrawer ref="childDrawerRef" @created="handleChildBranchCreated" />

    <!-- 受控附件悬浮预览与站内只读查看器 -->
    <AttachmentPreviewPopover @ask-harness="handleAskHarnessFromPreview" />
    <AttachmentViewerModal @ask-harness="handleAskHarnessFromPreview" />
  </div>
</template>
