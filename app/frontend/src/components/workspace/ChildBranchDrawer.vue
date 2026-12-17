<script setup lang="ts">
import { FREE_WARNING, GO_WARNING } from '@/lib/opencode';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Files,
  GitBranchPlus,
  Loader2,
  Paperclip,
  Quote,
  Star,
  Trash2,
  X,
} from 'lucide-vue-next';
import AttachmentDropZone from '@/components/attachments/AttachmentDropZone.vue';
import DraftAttachmentsBar from '@/components/attachments/DraftAttachmentsBar.vue';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import Input from '@/components/ui/Input.vue';
import Textarea from '@/components/ui/Textarea.vue';
import {
  buildAcceptAttribute,
  evaluateSendGate,
  generateClipboardImageName,
  truncateFilenameMiddle,
} from '@/engine/attachmentRules';
import { attachmentAccess, hasMissingAttachmentInMaterials } from '@/lib/attachmentHelpers';
import { formatErrorDisplay } from '@/lib/errorMessages';
import { computeFloatingCardPosition, type FloatingPlacement } from '@/lib/floatingPosition';
import { pushToast } from '@/lib/toast';
import { clamp } from '@/lib/utils';
import { useBranchStore, useSettingsStore } from '@/stores';
import type { Attachment } from '@/types/api';
import BranchSummarySettings from '../modals/BranchSummarySettings.vue';
import CompressionProgress from './CompressionProgress.vue';
import HarnessPicker from './HarnessPicker.vue';
import ModelEffortPicker from './ModelEffortPicker.vue';
import VerbosityPicker from './VerbosityPicker.vue';

const CARD_ESTIMATED_WIDTH = 476;
const CARD_ESTIMATED_HEIGHT = 460;
const VIEWPORT_MARGIN = 12;

const emit = defineEmits<{
  created: [payload: { treeId: string; branchId: string; runId: string | null }];
}>();

const branchStore = useBranchStore();
const settingsStore = useSettingsStore();

const cardRef = ref<HTMLElement | null>(null);
const questionInputRef = ref<InstanceType<typeof Textarea> | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const quoteExpanded = ref(false);
const inheritedListOpen = ref(false);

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
const isStale = computed(() => drawer.value.isStale);

const hasDraftContent = computed(() =>
  Boolean(
    drawer.value.question.trim() ||
      drawer.value.title.trim() ||
      drawer.value.uploads.length > 0 ||
      drawer.value.focusAttachmentIds.length > 0,
  ),
);

const parentBranchTitle = computed(() => {
  const parentId = drawer.value.parentBranchId;
  if (!parentId) return '';
  return branchStore.branchesById[parentId]?.title ?? '';
});

// 子分支可继承的资料清单（按 draft_id 或 fork_version_id 隔离，绝不含父分支后续轮次）
const inheritedMaterialsResp = computed(() => {
  const parentId = drawer.value.parentBranchId;
  if (!parentId) return null;
  if (drawer.value.draftId) {
    const byDraft = branchStore.getCachedMaterials(parentId, { draft_id: drawer.value.draftId });
    if (byDraft) return byDraft;
  }
  if (drawer.value.anchor) {
    return branchStore.getCachedMaterials(parentId, {
      fork_version_id: drawer.value.anchor.message_version_id,
    });
  }
  return null;
});

const inheritedMaterials = computed(() => inheritedMaterialsResp.value?.items ?? []);
const inheritedAvailableCount = computed(() => inheritedMaterialsResp.value?.available_count ?? 0);

const effortMismatch = computed(() => {
  const cap = settingsStore
    .modelsFor(drawer.value.harnessId)
    .find((m) => m.id === drawer.value.model);
  if (!cap || !cap.supports_effort) return false;
  if (!drawer.value.effort) return true;
  return !cap.efforts.some((e) => e.value === drawer.value.effort);
});

const selectedModel = computed(() => settingsStore
  .modelsFor(drawer.value.harnessId)
  .find((m) => m.id === drawer.value.model));
const modelUnavailable = computed(() => !selectedModel.value?.available);
const access = computed(() =>
  attachmentAccess(
    settingsStore.harness(drawer.value.harnessId),
    selectedModel.value,
    drawer.value,
    inheritedMaterials.value,
    settingsStore.globalSettings.search_enabled,
  ),
);
const filesEnabled = computed(() => access.value.enabled);
const acceptAttr = computed(() => buildAcceptAttribute(access.value.extensions));

const hasMissingFocus = computed(() =>
  hasMissingAttachmentInMaterials(
    drawer.value.focusAttachmentIds,
    drawer.value.uploads,
    inheritedMaterials.value,
  ),
);

const sendGate = computed(() =>
  evaluateSendGate({
    question: drawer.value.question,
    uploads: drawer.value.uploads.map((u) => ({
      state: u.state,
      availability: u.attachment?.availability,
    })),
    hasMissingFocus: hasMissingFocus.value,
    filesBlockedMessage: access.value.blocked,
    isStale: isStale.value,
    isPreparing: isPreparing.value,
    isModelBlocked: effortMismatch.value || modelUnavailable.value,
  }),
);

const isSubmitDisabled = computed(() => {
  if (sendGate.value.allowed) return false;
  if (
    sendGate.value.reasonCode === 'EMPTY_QUESTION' &&
    (drawer.value.uploads.length > 0 || drawer.value.focusAttachmentIds.length > 0)
  ) {
    return false;
  }
  return true;
});

const computedPosition = computed<{ left: number; top: number; placement: FloatingPlacement }>(() => {
  const effectiveWidth = Math.min(
    cardSize.value.width,
    Math.max(240, viewport.value.width - VIEWPORT_MARGIN * 2),
  );
  const effectiveHeight = Math.min(
    cardSize.value.height,
    Math.max(200, viewport.value.height - VIEWPORT_MARGIN * 2),
  );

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
  // 入场动画会缩放视觉边界，定位按最终布局尺寸预留安全边距。
  const { offsetWidth: width, offsetHeight: height } = el;
  if (width > 0 && height > 0) {
    cardSize.value = { width, height };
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

/**
 * 关闭按钮 / Esc / 取消 / 点击外部（空草稿）：不保留子分支草稿，清理服务端草稿与关联上传
 */
async function handleExplicitCancel() {
  if (isPreparing.value) return;
  const ok = await branchStore.cancelChildDrawerDraft();
  if (!ok && drawer.value.syncError) {
    pushToast(drawer.value.syncError, { variant: 'danger' });
  }
}

function handleKeydown(event: KeyboardEvent) {
  if (!drawer.value.open) return;
  if (event.key === 'Escape') {
    // 若上层预览或查看器打开，交由它们先消费 Esc
    if (branchStore.activeAttachmentViewer || branchStore.activeAttachmentPreview) {
      return;
    }
    event.preventDefault();
    void handleExplicitCancel();
  }
}

function handlePointerDownOutside(event: MouseEvent) {
  if (!drawer.value.open || !outsideListenReady) return;
  if (isPreparing.value || isDragging.value) return;
  if (branchStore.activeAttachmentViewer || branchStore.activeAttachmentPreview) return;
  const target = event.target as HTMLElement | null;
  if (target && cardRef.value?.contains(target)) {
    return;
  }
  if (target?.closest('[data-testid="attachment-preview-popover"]')) {
    return;
  }
  if (hasDraftContent.value) {
    return;
  }
  void handleExplicitCancel();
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
      inheritedListOpen.value = false;
      detachResizeObserver();
      return;
    }

    manualPos.value = null;
    quoteExpanded.value = false;
    inheritedListOpen.value = false;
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
      if (!isStale.value && !isPreparing.value) {
        questionInputRef.value?.focus();
      }
    });
  },
  { immediate: true },
);

function handleIncomingFiles(files: readonly File[]) {
  if (!filesEnabled.value || isPreparing.value || isStale.value) return;
  const { rejected } = branchStore.enqueueChildFiles(files);
  if (rejected.length > 0) {
    const first = rejected[0];
    const extra = rejected.length > 1 ? `（共 ${rejected.length} 份未添加）` : '';
    pushToast(`${first.message}${extra}`, { variant: 'warning', durationMs: 3600 });
  }
}

function handleFileInputChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const list = Array.from(input.files ?? []);
  input.value = '';
  if (list.length > 0) {
    handleIncomingFiles(list);
  }
}

function handlePaste(event: ClipboardEvent) {
  if (!filesEnabled.value || isPreparing.value || isStale.value) return;
  const dt = event.clipboardData;
  if (!dt) return;
  const collected: File[] = [];
  if (dt.files && dt.files.length > 0) {
    for (const file of Array.from(dt.files)) {
      const normalized =
        !file.name || file.name === 'image.png'
          ? new File([file], generateClipboardImageName(file.type || 'image/png'), {
              type: file.type || 'image/png',
            })
          : file;
      collected.push(normalized);
    }
  } else if (dt.items && dt.items.length > 0) {
    for (const item of Array.from(dt.items)) {
      if (item.kind === 'file') {
        const f = item.getAsFile();
        if (f) {
          const normalized =
            !f.name || f.name === 'image.png'
              ? new File([f], generateClipboardImageName(f.type || 'image/png'), {
                  type: f.type || 'image/png',
                })
              : f;
          collected.push(normalized);
        }
      }
    }
  }
  if (collected.length > 0) {
    event.preventDefault();
    handleIncomingFiles(collected);
  }
}

function handlePreviewChildAttachment(payload: {
  attachment: Attachment;
  rect: { top: number; left: number; width: number; height: number };
  isDraftOwn: boolean;
}) {
  if (!drawer.value.parentBranchId) return;
  const contextQuery = drawer.value.draftId
    ? { draft_id: drawer.value.draftId }
    : drawer.value.anchor
      ? { fork_version_id: drawer.value.anchor.message_version_id }
      : {};
  branchStore.openAttachmentPreview({
    branchId: drawer.value.parentBranchId,
    attachment: payload.attachment,
    contextQuery,
    sourceLabel: payload.isDraftOwn ? '子分支首问新增（未提交）' : '分叉点继承资料',
    canFocusInTarget: !isStale.value && !isPreparing.value,
    targetComposerBranchId: drawer.value.parentBranchId,
    targetIsChildDrawer: true,
    isHistorical: isStale.value,
    anchorRect: payload.rect,
  });
}

async function handleModelChange(modelId: string) {
  const cap = settingsStore.modelsFor(drawer.value.harnessId).find((m) => m.id === modelId);
  if (cap && !cap.supports_effort) {
    branchStore.updateChildDrawerField({ model: modelId, effort: null });

    return;
  }
  const currentEffort = drawer.value.effort;
  const valid = Boolean(cap && currentEffort && cap.efforts.some((e) => e.value === currentEffort));
  branchStore.updateChildDrawerField({
    model: modelId,
    effort: valid ? currentEffort : null,
  });
}

async function handleEffortChange(effort: string | null) {
  branchStore.updateChildDrawerField({ effort });
}

async function handleSubmit() {
  if (!sendGate.value.allowed) {
    if (
      sendGate.value.reasonCode === 'EMPTY_QUESTION' &&
      (drawer.value.uploads.length > 0 || drawer.value.focusAttachmentIds.length > 0)
    ) {
      pushToast('请输入问题后再发送', { variant: 'warning', durationMs: 2400 });
      questionInputRef.value?.focus();
    } else if (sendGate.value.message) {
      pushToast(sendGate.value.message, { variant: 'warning', durationMs: 2400 });
    }
    return;
  }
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

defineExpose({
  focusQuestion: () => questionInputRef.value?.focus(),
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
        aria-label="深入探索 · 新建子分支"
        data-testid="child-branch-popover"
        :data-placement="computedPosition.placement"
        class="fixed z-50 flex max-h-[min(620px,calc(100vh-24px))] w-[min(476px,calc(100vw-24px))] flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)] ring-1 ring-[var(--accent-primary)]/15"
        :style="cardStyle"
        @paste="handlePaste"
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
                深入探索 · 新建子分支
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
            data-testid="child-popover-close"
            class="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
            title="关闭（不保留草稿）"
            aria-label="关闭新建子分支浮层"
            @mousedown.stop
            @click="handleExplicitCancel"
          >
            <X :size="15" :stroke-width="1.75" />
          </button>
        </div>

        <!-- 主体表单区（内置独立拖放承接区） -->
        <AttachmentDropZone
          :disabled="!filesEnabled || isPreparing || isStale"
          test-id="child-drawer-drop-zone"
          class="min-h-0 flex-1 overflow-y-auto"
          @files-dropped="handleIncomingFiles"
        >
          <div class="space-y-3 px-3.5 py-3">
            <!-- 来源失效只读回看提示 -->
            <Alert
              v-if="isStale"
              variant="warning"
              class="items-start text-xs"
              data-testid="child-draft-stale-banner"
            >
              <AlertTriangle :size="14" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-warning)]" />
              <div class="min-w-0 flex-1">
                <p class="font-medium text-[var(--text-primary)]">来源回答已离开当前路径</p>
                <p class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  该子分支草稿仅可回看或丢弃，禁止继续编辑或提交。
                </p>
              </div>
            </Alert>

            <CompressionProgress
              v-if="isPreparing && drawer.compression"
              :state="drawer.compression"
              @cancel="branchStore.cancelPreparation()"
            />
            <Alert
              v-if="isPreparing && !drawer.compression"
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

            <!-- 草稿同步提示 -->
            <Alert v-if="drawer.syncError" variant="warning" class="items-start text-xs">
              <AlertTriangle :size="14" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-warning)]" />
              <span class="min-w-0 flex-1">{{ drawer.syncError }}</span>
            </Alert>

            <!-- 失败后仍可编辑草稿 -->
            <Alert v-if="drawer.error" variant="danger" class="items-start text-xs">
              <AlertTriangle :size="14" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--status-danger)]" />
              <div class="min-w-0 flex-1">
                <p class="font-medium">{{ formatErrorDisplay(drawer.error) }}</p>
                <p class="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                  已保留草稿与附件，未创建空分支，可调整后重试。
                </p>
                <details
                  v-if="
                    ['SUMMARY_NOT_CONFIGURED', 'SUMMARY_UNAVAILABLE', 'SUMMARY_FAILED'].includes(
                      drawer.error.code,
                    )
                  "
                >
                  <summary class="cursor-pointer">设置分支摘要</summary>
                  <BranchSummarySettings />
                </details>
              </div>
            </Alert>

            <!-- 原文引用块 -->
            <div v-if="drawer.anchor.kind !== 'answer'" class="space-y-1">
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

            <!-- 提问输入（含回形针多选与分叉点继承资料点名） -->
            <div class="space-y-1.5">
              <div class="flex items-center justify-between gap-2">
                <label class="block text-xs font-semibold text-[var(--accent-primary)]">
                  提问
                </label>

                <div class="flex items-center gap-1.5">
                  <button
                    v-if="inheritedMaterials.length > 0"
                    type="button"
                    data-testid="child-inherited-materials-toggle"
                    class="inline-flex h-6 cursor-pointer items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-1.5 text-[11px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-primary)]/60 hover:text-[var(--accent-primary)]"
                    @click="inheritedListOpen = !inheritedListOpen"
                  >
                    <Files :size="11" :stroke-width="1.75" />
                    可继承资料 {{ inheritedAvailableCount }}
                  </button>

                  <button
                    v-if="filesEnabled && !isStale"
                    type="button"
                    data-testid="child-attach-button"
                    :disabled="isPreparing"
                    class="inline-flex h-6 cursor-pointer items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-1.5 text-[11px] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent-primary)]/60 hover:text-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-45"
                    title="添加资料（支持多选、拖放或粘贴截图）"
                    aria-label="为子分支首问添加附件"
                    @click="fileInputRef?.click()"
                  >
                    <Paperclip :size="11" :stroke-width="1.75" />
                    添加资料
                  </button>
                  <input
                    ref="fileInputRef"
                    type="file"
                    multiple
                    :accept="acceptAttr || undefined"
                    class="hidden"
                    data-testid="child-file-input"
                    @change="handleFileInputChange"
                  />
                </div>
              </div>

              <Textarea
                ref="questionInputRef"
                :model-value="drawer.question"
                :rows="3"
                :disabled="isPreparing || isStale"
                class="border-[var(--accent-primary)]/40 ring-1 ring-[var(--accent-primary)]/12 hover:border-[var(--accent-primary)]/75 focus:border-[var(--accent-primary)] focus:ring-[var(--accent-primary)]/30"
                :placeholder="drawer.anchor.kind === 'answer' ? '针对这条回答，你想继续问什么？' : '针对选中的内容，你想深入弄清什么？'"
                @update:model-value="branchStore.updateChildDrawerField({ question: $event })"
                @keydown="
                  if ($event.key === 'Enter' && ($event.ctrlKey || $event.metaKey)) {
                    $event.preventDefault();
                    handleSubmit();
                  }
                "
              />

              <!-- 子分支新增附件与已点名重点 -->
              <DraftAttachmentsBar
                :uploads="drawer.uploads"
                :focus-attachment-ids="drawer.focusAttachmentIds"
                :inherited-materials="inheritedMaterials"
                :disabled="isPreparing || isStale"
                compact
                @preview-attachment="handlePreviewChildAttachment"
                @remove-upload="branchStore.removeChildUpload($event)"
                @retry-upload="branchStore.retryChildUpload($event)"
                @reselect-upload="branchStore.retryChildUpload($event.uploadId, $event.file)"
                @toggle-focus="branchStore.toggleChildFocusAttachment($event)"
              />

              <!-- 展开的分叉点可继承资料快速点名区 -->
              <div
                v-if="inheritedListOpen && inheritedMaterials.length > 0"
                data-testid="child-inherited-materials-list"
                class="space-y-1 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)]/70 p-2"
              >
                <p class="text-[10px] font-medium text-[var(--text-muted)]">
                  截至分叉点可继承的资料（点星标设为本轮重点，不占新增配额）
                </p>
                <div class="max-h-28 space-y-1 overflow-y-auto">
                  <div
                    v-for="mat in inheritedMaterials"
                    :key="mat.attachment_id"
                    class="flex items-center justify-between gap-2 rounded-[var(--radius-sm)] px-1.5 py-1 text-xs hover:bg-[var(--bg-subtle)]"
                  >
                    <button
                      type="button"
                      class="min-w-0 flex-1 truncate text-left text-[var(--text-primary)] hover:underline disabled:cursor-not-allowed disabled:opacity-50"
                      :disabled="mat.availability === 'missing'"
                      @click="
                        handlePreviewChildAttachment({
                          attachment: mat,
                          rect: { top: 220, left: 260, width: 180, height: 30 },
                          isDraftOwn: false,
                        })
                      "
                    >
                      {{ truncateFilenameMiddle(mat.name, 26) }}
                      <span
                        v-if="mat.availability === 'missing'"
                        class="ml-1 text-[10px] text-[var(--status-danger)]"
                      >
                        原件缺失
                      </span>
                    </button>
                    <button
                      v-if="!isStale && !isPreparing && mat.availability === 'available'"
                      type="button"
                      class="inline-flex h-5 w-5 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--text-muted)] hover:text-[var(--accent-primary)]"
                      :class="
                        drawer.focusAttachmentIds.includes(mat.attachment_id)
                          ? 'text-[var(--accent-primary)]'
                          : ''
                      "
                      :aria-label="
                        drawer.focusAttachmentIds.includes(mat.attachment_id)
                          ? `取消 ${mat.name} 本轮重点`
                          : `将 ${mat.name} 设为本轮重点`
                      "
                      @click="branchStore.toggleChildFocusAttachment(mat.attachment_id)"
                    >
                      <Star
                        :size="12"
                        :stroke-width="1.8"
                        :class="
                          drawer.focusAttachmentIds.includes(mat.attachment_id)
                            ? 'fill-current'
                            : ''
                        "
                      />
                    </button>
                  </div>
                </div>
              </div>
            </div>

            <!-- 标题（选填） -->
            <div class="space-y-1">
              <label class="block text-xs font-medium text-[var(--text-secondary)]">
                标题
              </label>
              <Input
                :model-value="drawer.title"
                :disabled="isPreparing || isStale"
                class="h-8 text-xs"
                placeholder="留空自动概括，也可手动命名"
                @update:model-value="branchStore.updateChildDrawerField({ title: $event })"
              />
            </div>

            <!-- 创建前选择问答 Harness，窄屏分两行显示 -->
            <div class="space-y-1">
              <label class="block text-xs font-medium text-[var(--text-secondary)]">
                Harness · 模型 · 思考强度 · 回答详略度
              </label>
              <div
                data-testid="child-branch-options-row"
                class="grid grid-cols-2 items-center justify-items-start gap-2 min-[500px]:flex min-[500px]:flex-wrap"
              >
                <HarnessPicker
                  :model-value="drawer.harnessId"
                  :disabled="isPreparing || isStale"
                  @update:model-value="branchStore.setChildDrawerHarness"
                />
                <ModelEffortPicker
                  :harness-id="drawer.harnessId"
                  embedded
                  :model-align="viewport.width < 500 ? 'right' : 'left'"
                  :model="drawer.model"
                  :effort="drawer.effort"
                  :disabled="isPreparing || isStale"
                  compact
                  menu-side="top"
                  @update:model="handleModelChange"
                  @update:effort="handleEffortChange"
                />
                <VerbosityPicker
                  :model-value="drawer.responseVerbosity"
                  :disabled="isPreparing || isStale"
                  compact
                  menu-side="top"
                  align="right"
                  @update:model-value="branchStore.setChildDrawerVerbosity($event)"
                />
              </div>
              <p v-if="sendGate.reasonCode === 'FILES_UNSUPPORTED'" role="alert" class="text-xs leading-relaxed text-[var(--status-warning)]">
                {{ sendGate.message }}
              </p>
              <p v-else-if="access.hint" class="text-xs text-[var(--text-muted)]">{{ access.hint }}</p>
              <p v-if="selectedModel?.source === 'go' || selectedModel?.source === 'free'" class="text-xs leading-relaxed text-[var(--status-warning)]">
                {{ selectedModel.source === 'go' ? GO_WARNING : FREE_WARNING }}
              </p>
            </div>
          </div>
        </AttachmentDropZone>

        <!-- 底部操作栏（显式取消清理草稿，来源失效提供丢弃按钮） -->
        <div
          class="flex items-center justify-end gap-2 border-t border-[var(--border-default)] bg-[var(--bg-canvas)]/55 px-3.5 py-2.5"
        >
          <Button
            v-if="isStale"
            variant="destructiveOutline"
            size="xs"
            data-testid="child-draft-discard"
            @click="handleExplicitCancel"
          >
            <Trash2 :size="13" :stroke-width="1.75" />
            丢弃草稿
          </Button>
          <template v-else>
            <Button
              variant="outline"
              size="xs"
              data-testid="child-popover-cancel"
              :disabled="isPreparing"
              @click="handleExplicitCancel"
            >
              取消
            </Button>
            <Button
              size="xs"
              data-testid="child-popover-submit"
              :disabled="isSubmitDisabled"
              @click="handleSubmit"
            >
              <Loader2 v-if="isPreparing" :size="13" class="animate-spin" />
              <GitBranchPlus v-else :size="13" :stroke-width="1.75" />
              {{ isPreparing ? '正在准备分支…' : '创建并提问' }}
            </Button>
          </template>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
