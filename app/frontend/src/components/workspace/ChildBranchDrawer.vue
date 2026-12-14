<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  GitBranchPlus,
  Loader2,
  Quote,
  X,
} from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Textarea from '@/components/ui/Textarea.vue';
import { formatErrorDisplay } from '@/lib/errorMessages';
import { computeFloatingCardPosition, type FloatingPlacement } from '@/lib/floatingPosition';
import { clamp } from '@/lib/utils';
import { useBranchStore, useSettingsStore } from '@/stores';
import ModelEffortPicker from './ModelEffortPicker.vue';

const CARD_ESTIMATED_WIDTH = 392;
const CARD_ESTIMATED_HEIGHT = 420;
const VIEWPORT_MARGIN = 12;

const emit = defineEmits<{
  created: [payload: { treeId: string; branchId: string; runId: string | null }];
}>();

const branchStore = useBranchStore();
const settingsStore = useSettingsStore();

const cardRef = ref<HTMLElement | null>(null);
const questionInputRef = ref<InstanceType<typeof Textarea> | null>(null);
const quoteExpanded = ref(false);

const viewport = ref({
  width: typeof window !== 'undefined' ? window.innerWidth : 1280,
  height: typeof window !== 'undefined' ? window.innerHeight : 800,
});
const cardSize = ref({ width: CARD_ESTIMATED_WIDTH, height: CARD_ESTIMATED_HEIGHT });
const manualPos = ref<{ left: number; top: number } | null>(null);
const isDragging = ref(false);
let dragStartPointer = { x: 0, y: 0 };
let dragStartCard = { left: 0, top: 0 };
let outsideListenReady = false;
let outsideTimer: ReturnType<typeof setTimeout> | null = null;
let resizeObserver: ResizeObserver | null = null;

const drawer = computed(() => branchStore.childDrawer);
const isPreparing = computed(() => drawer.value.status === 'preparing');
const hasDraft = computed(() => Boolean(drawer.value.question.trim() || drawer.value.title.trim()));

const parentBranchTitle = computed(() => {
  const parentId = drawer.value.parentBranchId;
  if (!parentId) return '';
  return branchStore.branchesById[parentId]?.title ?? '';
});

const effortMismatch = computed(() => {
  const cap = settingsStore.getModelCapabilityById(drawer.value.model);
  if (!cap || !cap.supports_effort) return false;
  if (!drawer.value.effort) return true;
  return !cap.efforts.some((e) => e.value === drawer.value.effort);
});

const modelUnavailable = computed(() => {
  const cap = settingsStore.getModelCapabilityById(drawer.value.model);
  return Boolean(cap && !cap.available);
});

const canSubmit = computed(() => {
  if (isPreparing.value) return false;
  if (!drawer.value.question.trim()) return false;
  if (effortMismatch.value || modelUnavailable.value) return false;
  return true;
});

const computedPosition = computed<{ left: number; top: number; placement: FloatingPlacement }>(() => {
  const effectiveWidth = Math.min(cardSize.value.width, Math.max(240, viewport.value.width - VIEWPORT_MARGIN * 2));
  const effectiveHeight = Math.min(cardSize.value.height, Math.max(200, viewport.value.height - VIEWPORT_MARGIN * 2));

  if (manualPos.value) {
    const maxLeft = Math.max(VIEWPORT_MARGIN, viewport.value.width - effectiveWidth - VIEWPORT_MARGIN);
    const maxTop = Math.max(VIEWPORT_MARGIN, viewport.value.height - effectiveHeight - VIEWPORT_MARGIN);
    return {
      left: Math.round(clamp(manualPos.value.left, VIEWPORT_MARGIN, maxLeft)),
      top: Math.round(clamp(manualPos.value.top, VIEWPORT_MARGIN, maxTop)),
      placement: 'center',
    };
  }

  return computeFloatingCardPosition(
    drawer.value.anchorRect,
    { width: effectiveWidth, height: effectiveHeight },
    viewport.value,
    { gap: 10, margin: VIEWPORT_MARGIN },
  );
});

const cardStyle = computed(() => ({
  left: `${computedPosition.value.left}px`,
  top: `${computedPosition.value.top}px`,
}));

function measureCard() {
  const el = cardRef.value;
  if (!el) return;
  const rect = el.getBoundingClientRect();
  if (rect.width > 0 && rect.height > 0) {
    cardSize.value = {
      width: Math.ceil(rect.width),
      height: Math.ceil(rect.height),
    };
  }
}

function attachResizeObserver() {
  detachResizeObserver();
  if (typeof ResizeObserver === 'undefined' || !cardRef.value) return;
  resizeObserver = new ResizeObserver(() => {
    measureCard();
  });
  resizeObserver.observe(cardRef.value);
}

function detachResizeObserver() {
  if (resizeObserver) {
    resizeObserver.disconnect();
    resizeObserver = null;
  }
}

function requestClose() {
  if (isPreparing.value) return;
  branchStore.closeChildDrawer();
}

function handleKeydown(event: KeyboardEvent) {
  if (!drawer.value.open) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    requestClose();
  }
}

function handlePointerDownOutside(event: MouseEvent) {
  if (!drawer.value.open || !outsideListenReady) return;
  if (isPreparing.value || isDragging.value) return;
  const target = event.target as Node | null;
  if (target && cardRef.value?.contains(target)) {
    return;
  }
  // 已有输入草稿时避免点击正文对照/复制而误关，用户仍可点关闭、取消或按 Esc
  if (hasDraft.value) {
    return;
  }
  requestClose();
}

function handleWindowResize() {
  viewport.value = {
    width: window.innerWidth,
    height: window.innerHeight,
  };
  measureCard();
}

function startHeaderDrag(event: MouseEvent) {
  if (event.button !== 0) return;
  event.preventDefault();
  isDragging.value = true;
  dragStartPointer = { x: event.clientX, y: event.clientY };
  dragStartCard = {
    left: computedPosition.value.left,
    top: computedPosition.value.top,
  };
  document.body.style.userSelect = 'none';
}

function onDragMouseMove(event: MouseEvent) {
  if (!isDragging.value) return;
  const dx = event.clientX - dragStartPointer.x;
  const dy = event.clientY - dragStartPointer.y;
  manualPos.value = {
    left: dragStartCard.left + dx,
    top: dragStartCard.top + dy,
  };
}

function stopHeaderDrag() {
  if (!isDragging.value) return;
  isDragging.value = false;
  document.body.style.userSelect = '';
}

watch(
  () => [drawer.value.open, drawer.value.anchor] as const,
  ([isOpen, anchor], prev) => {
    if (prev && prev[0] === isOpen && prev[1] === anchor) {
      return;
    }
    if (outsideTimer) {
      clearTimeout(outsideTimer);
      outsideTimer = null;
    }
    if (!isOpen) {
      outsideListenReady = false;
      manualPos.value = null;
      quoteExpanded.value = false;
      detachResizeObserver();
      return;
    }

    manualPos.value = null;
    quoteExpanded.value = false;
    viewport.value = {
      width: window.innerWidth,
      height: window.innerHeight,
    };
    cardSize.value = {
      width: Math.min(CARD_ESTIMATED_WIDTH, Math.max(240, window.innerWidth - VIEWPORT_MARGIN * 2)),
      height: CARD_ESTIMATED_HEIGHT,
    };
    outsideListenReady = false;
    outsideTimer = setTimeout(() => {
      outsideListenReady = true;
    }, 0);

    void nextTick(() => {
      measureCard();
      attachResizeObserver();
      questionInputRef.value?.focus();
    });
  },
  { immediate: true },
);

async function handleModelChange(modelId: string) {
  const cap = settingsStore.getModelCapabilityById(modelId);
  if (cap && !cap.supports_effort) {
    branchStore.updateChildDrawerField({ model: modelId, effort: null });
    await settingsStore.selectGlobalCombo(modelId, null);
    return;
  }
  const currentEffort = drawer.value.effort;
  const valid = Boolean(cap && currentEffort && cap.efforts.some((e) => e.value === currentEffort));
  branchStore.updateChildDrawerField({
    model: modelId,
    effort: valid ? currentEffort : null,
  });
  await settingsStore.selectGlobalModel(modelId);
}

async function handleEffortChange(effort: string | null) {
  branchStore.updateChildDrawerField({ effort });
  if (drawer.value.model) {
    await settingsStore.selectGlobalCombo(drawer.value.model, effort);
  }
}

async function handleSubmit() {
  if (!canSubmit.value) return;
  const result = await branchStore.submitChildDrawer();
  if (result) {
    emit('created', result);
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown);
  window.addEventListener('resize', handleWindowResize);
  window.addEventListener('mousemove', onDragMouseMove);
  window.addEventListener('mouseup', stopHeaderDrag);
  document.addEventListener('mousedown', handlePointerDownOutside, true);
});

onBeforeUnmount(() => {
  if (outsideTimer) {
    clearTimeout(outsideTimer);
    outsideTimer = null;
  }
  detachResizeObserver();
  stopHeaderDrag();
  window.removeEventListener('keydown', handleKeydown);
  window.removeEventListener('resize', handleWindowResize);
  window.removeEventListener('mousemove', onDragMouseMove);
  window.removeEventListener('mouseup', stopHeaderDrag);
  document.removeEventListener('mousedown', handlePointerDownOutside, true);
});
</script>

<template>
  <Teleport to="body">
    <Transition name="curio-popover">
      <div
        v-if="drawer.open && drawer.anchor"
        ref="cardRef"
        role="dialog"
        aria-modal="false"
        aria-label="深入学习 · 新建子分支"
        data-testid="child-branch-popover"
        :data-placement="computedPosition.placement"
        class="fixed z-50 flex max-h-[min(560px,calc(100vh-24px))] w-[min(392px,calc(100vw-24px))] flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)] ring-1 ring-[var(--accent-primary)]/15"
        :style="cardStyle"
      >
        <!-- 紧凑标题栏（支持按住微调浮层位置） -->
        <div
          class="flex cursor-grab items-center justify-between gap-2 border-b border-[var(--border-default)] bg-[var(--bg-canvas)]/60 px-3.5 py-2.5 active:cursor-grabbing"
          @mousedown="startHeaderDrag"
        >
          <div class="flex min-w-0 items-center gap-2">
            <span
              class="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
            >
              <GitBranchPlus :size="14" :stroke-width="1.85" />
            </span>
            <div class="min-w-0">
              <h2 class="truncate text-xs font-semibold text-[var(--text-primary)]">
                深入学习 · 新建子分支
              </h2>
              <p
                v-if="parentBranchTitle"
                class="truncate text-[11px] text-[var(--text-muted)]"
              >
                基于「{{ parentBranchTitle }}」
              </p>
            </div>
          </div>

          <button
            v-if="!isPreparing"
            type="button"
            class="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            aria-label="关闭新建子分支浮层"
            @mousedown.stop
            @click="requestClose"
          >
            <X :size="15" :stroke-width="1.75" />
          </button>
        </div>

        <!-- 主体表单区 -->
        <div class="min-h-0 flex-1 space-y-3 overflow-y-auto px-3.5 py-3">
          <!-- 准备态冻结横幅（preparing 期间冻结全部输入与按钮、阻止关闭与重复提交） -->
          <Alert
            v-if="isPreparing"
            variant="info"
            class="items-center"
            data-testid="drawer-preparing-banner"
          >
            <Loader2 :size="15" :stroke-width="1.75" class="shrink-0 animate-spin text-[var(--accent-primary)]" />
            <div class="min-w-0 flex-1 text-xs">
              <p class="font-medium text-[var(--text-primary)]">
                {{ drawer.stageMessage || '正在整理上下文并创建分支…' }}
              </p>
              <p class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                请稍候，准备完成后将自动进入新子分支。
              </p>
            </div>
          </Alert>

          <!-- 失败提示（保留选文与草稿，不创建空分支） -->
          <Alert v-if="drawer.error" variant="danger" class="items-start text-xs">
            <AlertTriangle :size="14" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-danger)]" />
            <div class="min-w-0 flex-1">
              <p class="font-medium">{{ formatErrorDisplay(drawer.error) }}</p>
              <p class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                已保留选文和草稿，未创建空分支，可调整后重试。
              </p>
            </div>
          </Alert>

          <!-- 原文引用块（紧凑展示，长文可展开） -->
          <div class="space-y-1">
            <div class="flex items-center justify-between text-[11px] font-medium text-[var(--text-muted)]">
              <span class="inline-flex items-center gap-1">
                <Quote :size="12" :stroke-width="1.75" class="text-[var(--anchor-line)]" />
                所选原文
              </span>
              <button
                v-if="drawer.anchor.exact_text.length > 60"
                type="button"
                class="inline-flex items-center gap-0.5 text-[11px] text-[var(--accent-primary)] hover:underline"
                @click="quoteExpanded = !quoteExpanded"
              >
                <ChevronUp v-if="quoteExpanded" :size="12" />
                <ChevronDown v-else :size="12" />
                {{ quoteExpanded ? '收起' : '展开' }}
              </button>
            </div>
            <blockquote
              class="rounded-[var(--radius-md)] border-l-2 border-[var(--anchor-line)] bg-[var(--bg-subtle)]/80 px-2.5 py-1.5 text-xs leading-relaxed text-[var(--text-secondary)]"
              :class="quoteExpanded ? 'whitespace-pre-wrap' : 'line-clamp-2'"
            >
              {{ drawer.anchor.exact_text }}
            </blockquote>
          </div>

          <!-- 提问输入 -->
          <div class="space-y-1">
            <label class="block text-xs font-semibold text-[var(--accent-primary)]">
              提问
            </label>
            <Textarea
              ref="questionInputRef"
              :model-value="drawer.question"
              :rows="3"
              :disabled="isPreparing"
              class="border-[var(--accent-primary)]/40 ring-1 ring-[var(--accent-primary)]/12 hover:border-[var(--accent-primary)]/75 focus:border-[var(--accent-primary)] focus:ring-[var(--accent-primary)]/30"
              placeholder="针对选中的内容，你想深入弄清什么？"
              @update:model-value="branchStore.updateChildDrawerField({ question: $event })"
              @keydown="
                if ($event.key === 'Enter' && ($event.ctrlKey || $event.metaKey)) {
                  $event.preventDefault();
                  handleSubmit();
                }
              "
            />
          </div>

          <!-- 标题（选填） -->
          <div class="space-y-1">
            <label class="block text-xs font-medium text-[var(--text-secondary)]">
              标题
            </label>
            <Input
              :model-value="drawer.title"
              :disabled="isPreparing"
              class="h-8 text-xs"
              placeholder="留空自动概括，也可手动命名"
              @update:model-value="branchStore.updateChildDrawerField({ title: $event })"
            />
          </div>

          <!-- 模型与思考强度（预选父分支当前组合，改选有效组合后同步全局） -->
          <div class="space-y-1">
            <label class="block text-xs font-medium text-[var(--text-secondary)]">
              模型与思考强度
            </label>
            <ModelEffortPicker
              :model="drawer.model"
              :effort="drawer.effort"
              :disabled="isPreparing"
              compact
              @update:model="handleModelChange"
              @update:effort="handleEffortChange"
            />
          </div>
        </div>

        <!-- 底部操作栏 -->
        <div
          class="flex items-center justify-end gap-2 border-t border-[var(--border-default)] bg-[var(--bg-canvas)]/55 px-3.5 py-2.5"
        >
          <Button
            variant="outline"
            size="xs"
            :disabled="isPreparing"
            @click="requestClose"
          >
            取消
          </Button>
          <Button
            size="xs"
            :disabled="!canSubmit"
            @click="handleSubmit"
          >
            <Loader2 v-if="isPreparing" :size="13" class="animate-spin" />
            <GitBranchPlus v-else :size="13" :stroke-width="1.75" />
            {{ isPreparing ? '正在准备分支…' : '创建并提问' }}
          </Button>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
