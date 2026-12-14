<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  FolderTree,
  Maximize2,
  Minus,
  Pencil,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  UnfoldHorizontal,
  X,
} from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import {
  type ManualNodeOffset,
  type PanoramaLayoutNode,
  type PanoramaViewport,
  clampPanoramaScale,
  computeCollapseToDepthSet,
  computeFitViewport,
  computeFocusNodeViewport,
  computeHorizontalTreeLayout,
  getAncestorIdSet,
} from '@/engine/panoramaLayout';
import { loadPanoramaTreeState, savePanoramaTreeState } from '@/lib/panoramaStorage';
import { useBranchStore, useRunStore, useTreeStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';
import PanoramaHoverCard from './PanoramaHoverCard.vue';
import PanoramaMinimap from './PanoramaMinimap.vue';
import PanoramaPreviewCard from './PanoramaPreviewCard.vue';

const props = defineProps<{
  open: boolean;
  treeId: string | null;
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  'update:open': [value: boolean];
  'select-branch': [branchId: string];
  'rename-branch': [branch: BranchNodeSummary];
  'delete-branch': [branch: BranchNodeSummary];
}>();

const treeStore = useTreeStore();
const branchStore = useBranchStore();
const runStore = useRunStore();

const stageRef = ref<HTMLElement | null>(null);
const stageWidth = ref(typeof window !== 'undefined' ? window.innerWidth : 1280);
const stageHeight = ref(typeof window !== 'undefined' ? window.innerHeight : 800);

const viewport = ref<PanoramaViewport>({ x: 64, y: 64, scale: 1 });
const collapsedIds = ref<Set<string>>(new Set());
const manualOffsets = ref<Record<string, ManualNodeOffset>>({});

// 选中 & 悬停状态
const selectedBranchId = ref<string | null>(null);
const hoveredBranchId = ref<string | null>(null);
const hoveredRect = ref<{ left: number; right: number; top: number; bottom: number } | null>(null);
let hoverFetchTimer: ReturnType<typeof setTimeout> | null = null;

// 右键菜单
const contextMenu = ref<{ node: BranchNodeSummary; x: number; y: number } | null>(null);

// 折叠式快速搜索（未点击时折叠为紧凑图标，点击后展开输入框）
const searchExpanded = ref(false);
const searchQuery = ref('');
const activeMatchIdx = ref(0);
const searchInputRef = ref<HTMLInputElement | null>(null);
const searchBoxRef = ref<HTMLElement | null>(null);

// 拖拽状态（画布平移 vs 节点位置微调）
const isPanning = ref(false);
const panStart = ref({ x: 0, y: 0, vpX: 0, vpY: 0 });
const draggingNode = ref<{
  branchId: string;
  startClientX: number;
  startClientY: number;
  origDx: number;
  origDy: number;
  moved: boolean;
} | null>(null);
let suppressNextNodeClick = false;

// 5 秒后台静默校准定时器
let reconcileTimer: ReturnType<typeof setInterval> | null = null;
let reconciling = false;

const currentTree = computed(() =>
  props.treeId ? (treeStore.treeDetailsById[props.treeId] ?? null) : null,
);
const branches = computed<BranchNodeSummary[]>(() => currentTree.value?.branches ?? []);

const layout = computed(() =>
  computeHorizontalTreeLayout(branches.value, {
    collapsedIds: collapsedIds.value,
    manualOffsets: manualOffsets.value,
  }),
);

const hasManualOffsets = computed(() => Object.keys(manualOffsets.value).length > 0);
const scalePercent = computed(() => Math.round(viewport.value.scale * 100));

// 当前节点祖先路径 & 悬停节点祖先路径
const currentAncestorSet = computed(() => getAncestorIdSet(branches.value, props.activeBranchId));
const hoveredAncestorSet = computed(() => getAncestorIdSet(branches.value, hoveredBranchId.value));

// 搜索匹配节点（按标题大小写不敏感匹配）
const normalizedSearch = computed(() => searchQuery.value.trim().toLowerCase());
const matchedBranchIds = computed<string[]>(() => {
  const q = normalizedSearch.value;
  if (!q) return [];
  return branches.value
    .filter((b) => b.title.toLowerCase().includes(q))
    .map((b) => b.id);
});
const matchedIdSet = computed(() => new Set(matchedBranchIds.value));
const activeMatchedBranchId = computed<string | null>(
  () => matchedBranchIds.value[activeMatchIdx.value] ?? null,
);

// 悬停与选中预览数据
const hoveredNode = computed<BranchNodeSummary | null>(() =>
  hoveredBranchId.value ? (branches.value.find((b) => b.id === hoveredBranchId.value) ?? null) : null,
);
const hoveredPreview = computed(() =>
  hoveredBranchId.value ? branchStore.getOrProjectPreview(hoveredBranchId.value) : null,
);
const hoveredLoading = computed(() =>
  hoveredBranchId.value ? branchStore.isPreviewLoading(hoveredBranchId.value) : false,
);

const selectedNode = computed<BranchNodeSummary | null>(() =>
  selectedBranchId.value
    ? (branches.value.find((b) => b.id === selectedBranchId.value) ?? null)
    : null,
);
const selectedAncestorPath = computed(() =>
  selectedBranchId.value ? treeStore.getAncestorPath(selectedBranchId.value) : [],
);
const selectedPreview = computed(() =>
  selectedBranchId.value ? branchStore.getOrProjectPreview(selectedBranchId.value) : null,
);
const selectedLoading = computed(() =>
  selectedBranchId.value ? branchStore.isPreviewLoading(selectedBranchId.value) : false,
);

// SVG 画布尺寸（覆盖所有节点坐标，防负坐标裁剪）
const svgBox = computed(() => {
  const b = layout.value.bounds;
  const pad = 200;
  const x = Math.min(-pad, b.minX - pad);
  const y = Math.min(-pad, b.minY - pad);
  const maxX = Math.max(pad, b.maxX + pad);
  const maxY = Math.max(pad, b.maxY + pad);
  return { x, y, width: maxX - x, height: maxY - y };
});

function getStatusDot(node: BranchNodeSummary): 'approval' | 'running' | 'danger' | null {
  if (node.active_run) {
    return node.active_run.has_pending_approval ? 'approval' : 'running';
  }
  if (node.last_visible_status === 'failed' || node.last_visible_status === 'interrupted') {
    return 'danger';
  }
  return null;
}

function isNodeDimmed(branchId: string): boolean {
  if (hoveredBranchId.value) {
    return !hoveredAncestorSet.value.has(branchId);
  }
  if (normalizedSearch.value && matchedBranchIds.value.length > 0) {
    return !matchedIdSet.value.has(branchId);
  }
  return false;
}

function getEdgeTone(edge: { parentId: string; childId: string }): 'hover' | 'current' | 'default' {
  if (hoveredBranchId.value) {
    return hoveredAncestorSet.value.has(edge.parentId) && hoveredAncestorSet.value.has(edge.childId)
      ? 'hover'
      : 'default';
  }
  return currentAncestorSet.value.has(edge.parentId) && currentAncestorSet.value.has(edge.childId)
    ? 'current'
    : 'default';
}

function isEdgeDimmed(edge: { parentId: string; childId: string }): boolean {
  if (hoveredBranchId.value) {
    return getEdgeTone(edge) !== 'hover';
  }
  if (normalizedSearch.value && matchedBranchIds.value.length > 0) {
    return !matchedIdSet.value.has(edge.childId);
  }
  return false;
}

function measureStage() {
  const el = stageRef.value;
  if (el) {
    const rect = el.getBoundingClientRect();
    if (rect.width > 0 && rect.height > 0) {
      stageWidth.value = rect.width;
      stageHeight.value = rect.height;
      return;
    }
  }
  if (typeof window !== 'undefined') {
    stageWidth.value = window.innerWidth;
    stageHeight.value = window.innerHeight;
  }
}

function persistTreeState() {
  if (!props.treeId) return;
  savePanoramaTreeState(props.treeId, {
    viewport: viewport.value,
    collapsedIds: Array.from(collapsedIds.value),
    manualOffsets: manualOffsets.value,
  });
}

function fitToTree() {
  measureStage();
  viewport.value = computeFitViewport(layout.value.bounds, stageWidth.value, stageHeight.value, 84);
  persistTreeState();
}

function expandAncestorsFor(branchId: string) {
  const anc = getAncestorIdSet(branches.value, branchId);
  let changed = false;
  const next = new Set(collapsedIds.value);
  for (const id of anc) {
    if (id !== branchId && next.has(id)) {
      next.delete(id);
      changed = true;
    }
  }
  if (changed) {
    collapsedIds.value = next;
  }
}

function focusNode(branchId: string, preserveScale = false) {
  expandAncestorsFor(branchId);
  void nextTick(() => {
    measureStage();
    const target = layout.value.nodesById[branchId];
    if (!target) return;
    const scale = preserveScale ? viewport.value.scale : Math.max(0.85, Math.min(1.1, viewport.value.scale < 0.6 ? 1 : viewport.value.scale));
    viewport.value = computeFocusNodeViewport(target, stageWidth.value, stageHeight.value, scale);
    persistTreeState();
  });
}

function focusCurrentNode() {
  if (!props.activeBranchId) {
    fitToTree();
    return;
  }
  focusNode(props.activeBranchId, false);
}

function zoomAtCenter(deltaScale: number) {
  const nextScale = clampPanoramaScale(Number((viewport.value.scale + deltaScale).toFixed(2)));
  zoomAroundPoint(nextScale, stageWidth.value / 2, stageHeight.value / 2);
}

function zoomAroundPoint(nextScale: number, screenX: number, screenY: number) {
  const prevScale = viewport.value.scale;
  if (Math.abs(nextScale - prevScale) < 0.0001) return;
  const worldX = (screenX - viewport.value.x) / prevScale;
  const worldY = (screenY - viewport.value.y) / prevScale;
  viewport.value = {
    x: Math.round(screenX - worldX * nextScale),
    y: Math.round(screenY - worldY * nextScale),
    scale: nextScale,
  };
  persistTreeState();
}

function handleWheel(event: WheelEvent) {
  if (!stageRef.value) return;
  const rect = stageRef.value.getBoundingClientRect();
  const sx = event.clientX - rect.left;
  const sy = event.clientY - rect.top;
  const factor = event.deltaY < 0 ? 1.12 : 0.89;
  const nextScale = clampPanoramaScale(Number((viewport.value.scale * factor).toFixed(3)));
  zoomAroundPoint(nextScale, sx, sy);
}

function handleStageMouseDown(event: MouseEvent) {
  if (event.button !== 0) return;
  contextMenu.value = null;
  isPanning.value = true;
  panStart.value = {
    x: event.clientX,
    y: event.clientY,
    vpX: viewport.value.x,
    vpY: viewport.value.y,
  };
}

function handleStageClick(event: MouseEvent) {
  // 点击画布空白处关闭预览卡与右键菜单
  if (event.target === stageRef.value || (event.target as HTMLElement)?.dataset?.panoramaBackdrop === 'true') {
    selectedBranchId.value = null;
    contextMenu.value = null;
  }
}

function handleNodeMouseDown(event: MouseEvent, item: PanoramaLayoutNode) {
  if (event.button !== 0) return;
  event.stopPropagation();
  contextMenu.value = null;
  const existing = manualOffsets.value[item.branch.id] ?? { dx: 0, dy: 0 };
  draggingNode.value = {
    branchId: item.branch.id,
    startClientX: event.clientX,
    startClientY: event.clientY,
    origDx: existing.dx,
    origDy: existing.dy,
    moved: false,
  };
}

function handleGlobalMouseMove(event: MouseEvent) {
  if (draggingNode.value) {
    const drag = draggingNode.value;
    const rawDx = event.clientX - drag.startClientX;
    const rawDy = event.clientY - drag.startClientY;
    if (!drag.moved && Math.hypot(rawDx, rawDy) > 5) {
      drag.moved = true;
      hoveredBranchId.value = null;
      hoveredRect.value = null;
    }
    if (drag.moved) {
      const worldDx = Math.round(drag.origDx + rawDx / viewport.value.scale);
      const worldDy = Math.round(drag.origDy + rawDy / viewport.value.scale);
      manualOffsets.value = {
        ...manualOffsets.value,
        [drag.branchId]: { dx: worldDx, dy: worldDy },
      };
    }
    return;
  }

  if (isPanning.value) {
    const dx = event.clientX - panStart.value.x;
    const dy = event.clientY - panStart.value.y;
    viewport.value = {
      ...viewport.value,
      x: Math.round(panStart.value.vpX + dx),
      y: Math.round(panStart.value.vpY + dy),
    };
  }
}

function handleGlobalMouseUp() {
  if (draggingNode.value) {
    if (draggingNode.value.moved) {
      suppressNextNodeClick = true;
      persistTreeState();
      setTimeout(() => {
        suppressNextNodeClick = false;
      }, 0);
    }
    draggingNode.value = null;
  }
  if (isPanning.value) {
    isPanning.value = false;
    persistTreeState();
  }
}

function handleNodeClick(branchId: string) {
  if (suppressNextNodeClick) return;
  contextMenu.value = null;
  selectedBranchId.value = branchId;
  void branchStore.fetchBranchPreview(branchId);
}

function handleNodeDblClick(branchId: string) {
  enterBranch(branchId);
}

function enterBranch(branchId: string) {
  persistTreeState();
  closeOverlay();
  emit('select-branch', branchId);
}

function handleNodeMouseEnter(event: MouseEvent, branchId: string) {
  if (draggingNode.value?.moved || isPanning.value) return;
  const el = event.currentTarget as HTMLElement | null;
  if (el) {
    const r = el.getBoundingClientRect();
    hoveredRect.value = { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
  }
  hoveredBranchId.value = branchId;

  if (hoverFetchTimer !== null) {
    clearTimeout(hoverFetchTimer);
    hoverFetchTimer = null;
  }
  if (!branchStore.getOrProjectPreview(branchId)) {
    hoverFetchTimer = setTimeout(() => {
      hoverFetchTimer = null;
      if (hoveredBranchId.value === branchId) {
        void branchStore.fetchBranchPreview(branchId);
      }
    }, 180);
  }
}

function handleNodeMouseLeave(branchId: string) {
  if (hoveredBranchId.value === branchId) {
    hoveredBranchId.value = null;
    hoveredRect.value = null;
  }
  if (hoverFetchTimer !== null) {
    clearTimeout(hoverFetchTimer);
    hoverFetchTimer = null;
  }
}

function toggleNodeCollapse(branchId: string) {
  const next = new Set(collapsedIds.value);
  if (next.has(branchId)) {
    next.delete(branchId);
  } else {
    next.add(branchId);
  }
  collapsedIds.value = next;
  persistTreeState();
}

function expandAllNodes() {
  collapsedIds.value = new Set();
  persistTreeState();
}

function collapseToDepth(level: number) {
  // 第 N 层（1-based）对应 depth = level - 1，折叠所有 depth >= level - 1 且有子节点的分支
  collapsedIds.value = computeCollapseToDepthSet(branches.value, Math.max(0, level - 1));
  persistTreeState();
}

function resetAutoLayout() {
  manualOffsets.value = {};
  persistTreeState();
}

function openNodeContextMenu(event: MouseEvent, node: BranchNodeSummary) {
  event.preventDefault();
  event.stopPropagation();
  hoveredBranchId.value = null;
  hoveredRect.value = null;
  const menuW = 168;
  const menuH = 92;
  const x = Math.min(event.clientX, window.innerWidth - menuW - 8);
  const y = Math.min(event.clientY, window.innerHeight - menuH - 8);
  contextMenu.value = { node, x: Math.max(8, x), y: Math.max(8, y) };
}

// 折叠式快速搜索交互
function openSearch() {
  searchExpanded.value = true;
  void nextTick(() => {
    searchInputRef.value?.focus();
  });
}

function handleSearchFocusOut(event: FocusEvent) {
  const nextTarget = event.relatedTarget as Node | null;
  if (nextTarget && searchBoxRef.value?.contains(nextTarget)) return;
  if (!searchQuery.value.trim()) {
    searchExpanded.value = false;
  }
}

function clearAndCollapseSearch() {
  searchQuery.value = '';
  activeMatchIdx.value = 0;
  searchExpanded.value = false;
}

function jumpToMatch(delta: number) {
  const list = matchedBranchIds.value;
  if (list.length === 0) return;
  activeMatchIdx.value = (activeMatchIdx.value + delta + list.length) % list.length;
  const targetId = list[activeMatchIdx.value];
  if (targetId) {
    focusNode(targetId, true);
  }
}

function handleSearchKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.stopPropagation();
    clearAndCollapseSearch();
    return;
  }
  if (event.key === 'Enter') {
    event.preventDefault();
    jumpToMatch(event.shiftKey ? -1 : 1);
  }
}

watch(matchedBranchIds, (list) => {
  activeMatchIdx.value = 0;
  if (list.length > 0 && normalizedSearch.value) {
    focusNode(list[0], true);
  }
});

// 后台静默校准（符合接口设计：打开/重连/页面可见及可见期间每 5 秒合并校准）
async function reconcileTreeInBackground() {
  if (!props.open || !props.treeId || reconciling) return;
  reconciling = true;
  try {
    const prevSnapshot = new Map<string, BranchNodeSummary>();
    for (const b of branches.value) {
      prevSnapshot.set(b.id, b);
    }
    const refreshed = await treeStore.loadTree(props.treeId);
    for (const next of refreshed.branches) {
      const prev = prevSnapshot.get(next.id);
      if (!prev) continue;
      const statusChanged =
        prev.active_run?.run_id !== next.active_run?.run_id ||
        prev.active_run?.visible_status !== next.active_run?.visible_status ||
        prev.active_run?.has_pending_approval !== next.active_run?.has_pending_approval ||
        prev.last_visible_status !== next.last_visible_status ||
        prev.updated_at !== next.updated_at;
      if (statusChanged) {
        branchStore.invalidatePreview(next.id);
      }
    }
    // 未订阅但持续生成的节点在预览卡可见时随校准重取该卡预览
    const visiblePreviewId = selectedBranchId.value;
    if (visiblePreviewId) {
      const node = refreshed.branches.find((b) => b.id === visiblePreviewId);
      if (!node) {
        selectedBranchId.value = null;
      } else if (node.active_run || !branchStore.getOrProjectPreview(visiblePreviewId)) {
        void branchStore.fetchBranchPreview(visiblePreviewId, { force: true });
      }
    }
  } catch {
    // 后台校准失败静默忽略，不打断浏览
  } finally {
    reconciling = false;
  }
}

function startReconcileLoop() {
  stopReconcileLoop();
  reconcileTimer = setInterval(() => {
    if (document.visibilityState === 'visible') {
      void reconcileTreeInBackground();
    }
  }, 5000);
}

function stopReconcileLoop() {
  if (reconcileTimer !== null) {
    clearInterval(reconcileTimer);
    reconcileTimer = null;
  }
}

function closeOverlay() {
  persistTreeState();
  contextMenu.value = null;
  hoveredBranchId.value = null;
  hoveredRect.value = null;
  emit('update:open', false);
}

// Esc 分级退出：右键菜单 -> 搜索框 -> 选中预览卡 -> 退出全景图（若上层 Dialog 打开则交由 Dialog 处理）
function handleGlobalKeydown(event: KeyboardEvent) {
  if (!props.open || event.key !== 'Escape') return;
  if (document.querySelector('[role="dialog"][aria-modal="true"]')) return;
  if (contextMenu.value) {
    contextMenu.value = null;
    return;
  }
  if (searchExpanded.value) {
    clearAndCollapseSearch();
    return;
  }
  if (selectedBranchId.value) {
    selectedBranchId.value = null;
    return;
  }
  closeOverlay();
}

function handleVisibilityChange() {
  if (props.open && document.visibilityState === 'visible') {
    void reconcileTreeInBackground();
  }
}

function initializeForTree(treeId: string) {
  selectedBranchId.value = null;
  hoveredBranchId.value = null;
  hoveredRect.value = null;
  contextMenu.value = null;
  clearAndCollapseSearch();

  const saved = loadPanoramaTreeState(treeId);
  collapsedIds.value = new Set(saved.collapsedIds);
  manualOffsets.value = saved.manualOffsets;

  void nextTick(() => {
    measureStage();
    if (saved.viewport) {
      viewport.value = saved.viewport;
    } else {
      viewport.value = computeFitViewport(
        layout.value.bounds,
        stageWidth.value,
        stageHeight.value,
        84,
      );
    }
  });
}

watch(
  () => [props.open, props.treeId] as const,
  ([isOpen, tId]) => {
    if (isOpen && tId) {
      initializeForTree(tId);
      void reconcileTreeInBackground();
      startReconcileLoop();
    } else {
      stopReconcileLoop();
      if (hoverFetchTimer !== null) {
        clearTimeout(hoverFetchTimer);
        hoverFetchTimer = null;
      }
    }
  },
  { immediate: true },
);

watch(
  () => runStore.wsState,
  (state) => {
    if (props.open && state === 'connected') {
      void reconcileTreeInBackground();
    }
  },
);

// 删除节点时同步清理悬停/选中/已删节点的手动偏移
watch(branches, (list) => {
  const validIds = new Set(list.map((b) => b.id));
  if (selectedBranchId.value && !validIds.has(selectedBranchId.value)) {
    selectedBranchId.value = null;
  }
  if (hoveredBranchId.value && !validIds.has(hoveredBranchId.value)) {
    hoveredBranchId.value = null;
    hoveredRect.value = null;
  }
  let offsetDirty = false;
  const cleanedOffsets: Record<string, ManualNodeOffset> = {};
  for (const [id, off] of Object.entries(manualOffsets.value)) {
    if (validIds.has(id)) {
      cleanedOffsets[id] = off;
    } else {
      offsetDirty = true;
    }
  }
  if (offsetDirty) {
    manualOffsets.value = cleanedOffsets;
    persistTreeState();
  }
});

onMounted(() => {
  window.addEventListener('resize', measureStage);
  window.addEventListener('mousemove', handleGlobalMouseMove);
  window.addEventListener('mouseup', handleGlobalMouseUp);
  window.addEventListener('keydown', handleGlobalKeydown);
  document.addEventListener('visibilitychange', handleVisibilityChange);
});

onBeforeUnmount(() => {
  stopReconcileLoop();
  if (hoverFetchTimer !== null) clearTimeout(hoverFetchTimer);
  window.removeEventListener('resize', measureStage);
  window.removeEventListener('mousemove', handleGlobalMouseMove);
  window.removeEventListener('mouseup', handleGlobalMouseUp);
  window.removeEventListener('keydown', handleGlobalKeydown);
  document.removeEventListener('visibilitychange', handleVisibilityChange);
});
</script>

<template>
  <Teleport to="body">
    <Transition name="curio-panorama">
      <div
        v-if="open"
        data-testid="panorama-overlay"
        role="region"
        aria-label="学习树全景图"
        class="fixed inset-0 z-50 flex flex-col overflow-hidden curio-panorama-grid text-[var(--text-primary)] select-none"
      >
        <!-- 顶部悬浮栏：左树名与统计 / 中折叠式搜索框 / 右关闭返回按钮 -->
        <header
          class="pointer-events-none fixed top-0 right-0 left-0 z-[65] flex items-center justify-between gap-3 px-4 py-3"
        >
          <!-- 左侧学习树标题胶囊 -->
          <div
            class="pointer-events-auto flex min-w-0 items-center gap-2 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)]/92 px-3 py-1.5 shadow-[var(--shadow-popover)] backdrop-blur-md"
          >
            <FolderTree :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--accent-primary)]" />
            <span class="max-w-[220px] truncate text-xs font-semibold text-[var(--text-primary)]">
              {{ currentTree?.title ?? '学习树全景图' }}
            </span>
            <span class="shrink-0 text-[11px] tabular-nums text-[var(--text-muted)]">
              {{ branches.length }} 个节点
            </span>
          </div>

          <!-- 右侧：折叠式快速搜索框 + 返回对话按钮 -->
          <div class="pointer-events-auto flex items-center gap-2">
            <!-- 折叠式搜索控件（未点击时收起为紧凑图标，点击后平滑展开输入框） -->
            <div
              ref="searchBoxRef"
              data-testid="panorama-search-box"
              :data-expanded="String(searchExpanded)"
              class="flex h-8 items-center overflow-hidden border border-[var(--border-default)] bg-[var(--bg-surface)]/94 shadow-[var(--shadow-popover)] backdrop-blur-md transition-[width,padding,border-radius,border-color] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none focus-within:border-[var(--accent-primary)]"
              :class="
                searchExpanded
                  ? 'w-[280px] rounded-[var(--radius-lg)] px-2.5 sm:w-[320px]'
                  : 'w-8 cursor-pointer justify-center rounded-full hover:border-[var(--accent-primary)]/50'
              "
              @focusout="handleSearchFocusOut"
              @click="!searchExpanded && openSearch()"
            >
              <button
                type="button"
                data-testid="panorama-search-toggle"
                aria-label="搜索节点"
                title="搜索节点标题"
                class="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                @click.stop="openSearch"
              >
                <Search :size="14" :stroke-width="1.75" />
              </button>

              <template v-if="searchExpanded">
                <input
                  ref="searchInputRef"
                  v-model="searchQuery"
                  type="text"
                  data-testid="panorama-search-input"
                  placeholder="搜索节点标题…"
                  class="min-w-0 flex-1 bg-transparent px-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
                  @keydown="handleSearchKeydown"
                />
                <span
                  v-if="normalizedSearch"
                  data-testid="panorama-search-count"
                  class="shrink-0 px-1 text-[11px] tabular-nums text-[var(--text-muted)]"
                >
                  {{
                    matchedBranchIds.length > 0
                      ? `${activeMatchIdx + 1}/${matchedBranchIds.length}`
                      : '0/0'
                  }}
                </span>
                <div v-if="matchedBranchIds.length > 0" class="flex shrink-0 items-center">
                  <button
                    type="button"
                    aria-label="上一个匹配节点"
                    class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
                    @click.stop="jumpToMatch(-1)"
                  >
                    <ChevronLeft :size="13" :stroke-width="1.75" />
                  </button>
                  <button
                    type="button"
                    aria-label="下一个匹配节点"
                    class="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
                    @click.stop="jumpToMatch(1)"
                  >
                    <ChevronRight :size="13" :stroke-width="1.75" />
                  </button>
                </div>
                <button
                  type="button"
                  aria-label="清空并收起搜索"
                  class="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
                  @click.stop="clearAndCollapseSearch"
                >
                  <X :size="13" :stroke-width="1.75" />
                </button>
              </template>
            </div>

            <!-- 明确关闭 / 返回对话按钮 -->
            <Button
              variant="secondary"
              size="sm"
              data-testid="panorama-close-button"
              class="shadow-[var(--shadow-popover)]"
              @click="closeOverlay"
            >
              <X :size="14" :stroke-width="1.75" />
              返回对话
            </Button>
          </div>
        </header>

        <!-- 主画布舞台（拖拽平移 + 滚轮缩放，纯 GPU 单层 transform） -->
        <div
          ref="stageRef"
          data-testid="panorama-stage"
          data-panorama-backdrop="true"
          class="relative h-full w-full flex-1 overflow-hidden"
          :class="isPanning ? 'cursor-grabbing' : 'cursor-grab'"
          @mousedown="handleStageMouseDown"
          @click="handleStageClick"
          @wheel.prevent="handleWheel"
          @contextmenu.prevent
        >
          <div
            data-testid="panorama-world"
            data-panorama-backdrop="true"
            class="absolute top-0 left-0 origin-top-left will-change-transform"
            :style="{
              transform: `translate3d(${viewport.x}px, ${viewport.y}px, 0) scale(${viewport.scale})`,
            }"
          >
            <!-- 1. 平滑三次贝塞尔连线层 -->
            <svg
              :width="svgBox.width"
              :height="svgBox.height"
              :viewBox="`${svgBox.x} ${svgBox.y} ${svgBox.width} ${svgBox.height}`"
              :style="{
                left: `${svgBox.x}px`,
                top: `${svgBox.y}px`,
              }"
              class="pointer-events-none absolute overflow-visible"
            >
              <path
                v-for="edge in layout.edges"
                :key="edge.id"
                :data-edge-id="edge.id"
                :data-edge-tone="getEdgeTone(edge)"
                :d="edge.path"
                fill="none"
                :stroke="getEdgeTone(edge) === 'default' ? 'var(--text-muted)' : 'var(--accent-primary)'"
                :stroke-width="
                  getEdgeTone(edge) === 'hover' ? 2.4 : getEdgeTone(edge) === 'current' ? 2 : 1.6
                "
                :stroke-opacity="
                  isEdgeDimmed(edge)
                    ? 0.16
                    : getEdgeTone(edge) === 'hover'
                      ? 0.92
                      : getEdgeTone(edge) === 'current'
                        ? 0.42
                        : 0.45
                "
                stroke-linecap="round"
                class="transition-[stroke,stroke-opacity,stroke-width] duration-150"
              />
            </svg>

            <!-- 2. 暖纸感圆角节点卡片层 -->
            <div
              v-for="item in layout.nodes"
              :key="item.branch.id"
              :data-testid="`panorama-node-${item.branch.id}`"
              :data-current="String(item.branch.id === activeBranchId)"
              :data-selected="String(item.branch.id === selectedBranchId)"
              :data-dimmed="String(isNodeDimmed(item.branch.id))"
              :data-matched="String(matchedIdSet.has(item.branch.id))"
              :style="{
                left: `${item.x}px`,
                top: `${item.y}px`,
                width: `${item.width}px`,
                height: `${item.height}px`,
              }"
              class="group absolute flex cursor-pointer items-center gap-2 rounded-[var(--radius-lg)] border px-3 transition-[border-color,box-shadow,opacity,background-color] duration-150"
              :class="[
                item.branch.id === activeBranchId
                  ? 'border-[var(--accent-primary)] bg-[var(--bg-surface)] ring-2 ring-[var(--accent-primary)]/20 shadow-[var(--shadow-popover)]'
                  : item.branch.id === selectedBranchId || item.branch.id === activeMatchedBranchId
                    ? 'border-[var(--accent-primary)] bg-[var(--bg-surface)] ring-2 ring-[var(--accent-primary)]/25 shadow-[var(--shadow-popover)]'
                    : hoveredAncestorSet.has(item.branch.id)
                      ? 'border-[var(--accent-primary)]/50 bg-[var(--bg-surface)] shadow-[var(--shadow-bubble)]'
                      : 'border-[var(--border-default)] bg-[var(--bg-surface)] shadow-[var(--shadow-bubble)]',
                matchedIdSet.has(item.branch.id) && item.branch.id !== activeMatchedBranchId
                  ? 'ring-2 ring-[var(--accent-primary)]/35'
                  : '',
                'hover:border-[var(--accent-primary)] hover:shadow-[var(--shadow-popover)]',
                isNodeDimmed(item.branch.id) ? 'opacity-35' : 'opacity-100',
              ]"
              @mousedown="handleNodeMouseDown($event, item)"
              @click.stop="handleNodeClick(item.branch.id)"
              @dblclick.stop="handleNodeDblClick(item.branch.id)"
              @mouseenter="handleNodeMouseEnter($event, item.branch.id)"
              @mouseleave="handleNodeMouseLeave(item.branch.id)"
              @contextmenu="openNodeContextMenu($event, item.branch)"
            >
              <!-- 当前节点左侧强调色条 -->
              <span
                v-if="item.branch.id === activeBranchId"
                class="absolute top-2.5 bottom-2.5 left-0 w-[3px] rounded-r-full bg-[var(--accent-primary)]"
                aria-hidden="true"
              />

              <!-- 节点标题 + 迷你状态点 -->
              <div class="flex min-w-0 flex-1 items-center gap-1.5">
                <span class="min-w-0 flex-1 truncate text-xs font-medium text-[var(--text-primary)]">
                  {{ item.branch.title }}
                </span>

                <span
                  v-if="getStatusDot(item.branch)"
                  class="inline-block h-[7px] w-[7px] shrink-0 rounded-full"
                  :class="{
                    'bg-[var(--accent-primary)] curio-status-pulse':
                      getStatusDot(item.branch) === 'running',
                    'bg-[var(--status-warning)]': getStatusDot(item.branch) === 'approval',
                    'bg-[var(--status-danger)]': getStatusDot(item.branch) === 'danger',
                  }"
                />
              </div>

              <!-- 节点右侧：子树折叠/展开圆钮（折叠态显示隐藏后代数） -->
              <button
                v-if="item.hasChildren"
                type="button"
                :data-testid="`panorama-collapse-${item.branch.id}`"
                :aria-label="item.isCollapsed ? '展开子树' : '折叠子树'"
                :title="
                  item.isCollapsed
                    ? `展开子树（已隐藏 ${item.hiddenDescendantCount} 个节点）`
                    : '折叠子树'
                "
                class="absolute top-1/2 -right-3 inline-flex h-6 min-w-6 -translate-y-1/2 cursor-pointer items-center justify-center rounded-full border border-[var(--border-default)] bg-[var(--bg-surface)] px-1 text-[10px] font-medium tabular-nums shadow-xs transition-colors hover:border-[var(--accent-primary)] hover:text-[var(--accent-primary)]"
                :class="
                  item.isCollapsed
                    ? 'border-[var(--accent-primary)]/60 bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
                    : 'text-[var(--text-secondary)]'
                "
                @mousedown.stop
                @click.stop="toggleNodeCollapse(item.branch.id)"
                @dblclick.stop
              >
                <span v-if="item.isCollapsed">+{{ item.hiddenDescendantCount }}</span>
                <Minus v-else :size="11" :stroke-width="2" />
              </button>
            </div>
          </div>
        </div>

        <!-- 悬停节点详情浮层（完整标题 + 首问与回答预览） -->
        <PanoramaHoverCard
          v-if="hoveredNode && hoveredRect && !draggingNode?.moved"
          :node="hoveredNode"
          :preview="hoveredPreview"
          :loading="hoveredLoading"
          :anchor-rect="hoveredRect"
        />

        <!-- 单击选中节点轻量预览卡片（来源引文 + 最近问答 + 进入对话） -->
        <PanoramaPreviewCard
          v-if="selectedNode"
          :node="selectedNode"
          :ancestor-path="selectedAncestorPath"
          :preview="selectedPreview"
          :loading="selectedLoading"
          :is-current-branch="selectedNode.id === activeBranchId"
          @enter="enterBranch"
          @close="selectedBranchId = null"
        />

        <!-- 底部居中悬浮控制条 -->
        <div
          data-testid="panorama-toolbar"
          class="pointer-events-auto fixed bottom-4 left-1/2 z-[64] flex -translate-x-1/2 flex-wrap items-center gap-1 rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)]/94 px-2 py-1.5 shadow-[var(--shadow-popover)] backdrop-blur-md"
          @mousedown.stop
          @wheel.stop
        >
          <button
            type="button"
            aria-label="缩小画布"
            title="缩小"
            class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            @click="zoomAtCenter(-0.15)"
          >
            <Minus :size="14" :stroke-width="1.75" />
          </button>
          <span
            data-testid="panorama-scale-label"
            class="min-w-[42px] text-center text-xs font-medium tabular-nums text-[var(--text-primary)]"
          >
            {{ scalePercent }}%
          </span>
          <button
            type="button"
            aria-label="放大画布"
            title="放大"
            class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            @click="zoomAtCenter(0.15)"
          >
            <Plus :size="14" :stroke-width="1.75" />
          </button>

          <div class="mx-1 h-4 w-px bg-[var(--border-default)]" />

          <Button
            variant="ghost"
            size="xs"
            data-testid="panorama-fit-all"
            title="适应画布展示整棵学习树"
            @click="fitToTree"
          >
            <Maximize2 :size="13" :stroke-width="1.75" />
            适应全树
          </Button>

          <Button
            variant="ghost"
            size="xs"
            data-testid="panorama-focus-current"
            title="居中定位当前正在查看的节点"
            @click="focusCurrentNode"
          >
            <Crosshair :size="13" :stroke-width="1.75" />
            定位当前
          </Button>

          <div class="mx-1 h-4 w-px bg-[var(--border-default)]" />

          <Button
            variant="ghost"
            size="xs"
            data-testid="panorama-expand-all"
            title="展开全部子树"
            @click="expandAllNodes"
          >
            <UnfoldHorizontal :size="13" :stroke-width="1.75" />
            全部展开
          </Button>

          <DropdownMenu side="top" align="right" class="w-36">
            <template #trigger>
              <Button variant="ghost" size="xs" data-testid="panorama-collapse-depth-trigger">
                折叠到第 N 层
                <ChevronDown :size="12" :stroke-width="1.75" />
              </Button>
            </template>
            <template #default="{ close }">
              <button
                v-for="lvl in Math.max(3, Math.min(6, layout.maxDepth + 1))"
                :key="lvl"
                type="button"
                role="menuitem"
                :data-testid="`panorama-collapse-depth-${lvl}`"
                class="flex w-full cursor-pointer items-center justify-between rounded-[var(--radius-sm)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
                @click="
                  collapseToDepth(lvl);
                  close();
                "
              >
                <span>保留前 {{ lvl }} 层</span>
              </button>
            </template>
          </DropdownMenu>

          <template v-if="hasManualOffsets">
            <div class="mx-1 h-4 w-px bg-[var(--border-default)]" />
            <Button
              variant="subtle"
              size="xs"
              data-testid="panorama-reset-layout"
              title="清除手动拖拽偏移，恢复自动树形排版"
              @click="resetAutoLayout"
            >
              <RotateCcw :size="13" :stroke-width="1.75" />
              恢复自动排版
            </Button>
          </template>
        </div>

        <!-- 右下角缩略小地图 -->
        <PanoramaMinimap
          :nodes="layout.nodes"
          :edges="layout.edges"
          :bounds="layout.bounds"
          :viewport="viewport"
          :stage-width="stageWidth"
          :stage-height="stageHeight"
          :current-branch-id="activeBranchId"
          :selected-branch-id="selectedBranchId"
          @update:viewport="
            viewport = $event;
            persistTreeState();
          "
        />

        <!-- 节点右键菜单（重命名 & 红色警示删除非根分支） -->
        <div
          v-if="contextMenu"
          data-testid="panorama-context-menu"
          role="menu"
          :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }"
          class="fixed z-[75] w-40 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 text-xs shadow-[var(--shadow-popover)]"
          @mousedown.stop
          @click.stop
        >
          <button
            type="button"
            role="menuitem"
            data-testid="panorama-ctx-rename"
            class="flex w-full cursor-pointer items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
            @click="
              emit('rename-branch', contextMenu.node);
              contextMenu = null;
            "
          >
            <Pencil :size="13" :stroke-width="1.75" />
            重命名节点
          </button>
          <button
            v-if="contextMenu.node.parent_branch_id !== null"
            type="button"
            role="menuitem"
            data-testid="panorama-ctx-delete"
            class="flex w-full cursor-pointer items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[var(--status-danger)] hover:bg-[var(--status-danger-soft)]"
            @click="
              emit('delete-branch', contextMenu.node);
              contextMenu = null;
            "
          >
            <Trash2 :size="13" :stroke-width="1.75" />
            删除分支
          </button>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
