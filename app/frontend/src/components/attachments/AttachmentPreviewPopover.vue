<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  AlertTriangle,
  ExternalLink,
  MessageSquarePlus,
  X,
} from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { formatFileSize, resolveEffectivePreviewKind } from '@/engine/attachmentRules';
import { readBlobAsText } from '@/lib/attachmentHelpers';
import { computeFloatingCardPosition } from '@/lib/floatingPosition';
import { useBranchStore } from '@/stores';
import AttachmentTypeIcon from './AttachmentTypeIcon.vue';

const emit = defineEmits<{
  'ask-harness': [
    payload: {
      attachmentId: string;
      targetComposerBranchId: string | null;
      targetChildKey?: string;
    },
  ];
}>();

const branchStore = useBranchStore();
const popoverRef = ref<HTMLElement | null>(null);
const loading = ref(false);
const errorMessage = ref<string | null>(null);
const textSnippet = ref<string | null>(null);
const imageUrl = ref<string | null>(null);
const degradedToNonPreview = ref(false);
let abortCtrl: AbortController | null = null;
let outsideReady = false;
let outsideTimer: ReturnType<typeof setTimeout> | null = null;

const preview = computed(() => branchStore.activeAttachmentPreview);

const effectiveKind = computed(() => {
  const p = preview.value;
  if (!p) return 'none';
  if (p.attachment.availability === 'missing' || degradedToNonPreview.value) return 'none';
  return resolveEffectivePreviewKind(p.attachment.preview_kind, p.attachment.media_type, {
    pdfSupported: typeof navigator !== 'undefined' ? navigator.pdfViewerEnabled : undefined,
  });
});

const positionStyle = computed(() => {
  const p = preview.value;
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
  const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
  const pos = computeFloatingCardPosition(
    p?.anchorRect ?? null,
    { width: 320, height: effectiveKind.value === 'none' ? 190 : 270 },
    { width: vw, height: vh },
    { gap: 10, margin: 12 },
  );
  return {
    left: `${pos.left}px`,
    top: `${pos.top}px`,
  };
});

function cleanupContent() {
  if (abortCtrl) {
    abortCtrl.abort();
    abortCtrl = null;
  }
  if (imageUrl.value) {
    branchStore.revokeObjectUrl(imageUrl.value);
    imageUrl.value = null;
  }
  textSnippet.value = null;
  errorMessage.value = null;
  degradedToNonPreview.value = false;
  loading.value = false;
}

async function loadLightweightPreview() {
  cleanupContent();
  const p = preview.value;
  if (!p) return;
  if (p.attachment.availability === 'missing') {
    errorMessage.value = '这个附件的文件已丢失，无法打开或预览。';
    return;
  }

  const kind = resolveEffectivePreviewKind(p.attachment.preview_kind, p.attachment.media_type, {
    pdfSupported: typeof navigator !== 'undefined' ? navigator.pdfViewerEnabled : undefined,
  });
  if (kind === 'none' || kind === 'pdf') {
    // PDF 不在微型浮层里内嵌，点击「打开」进入隔离只读查看器
    return;
  }

  loading.value = true;
  const controller = new AbortController();
  abortCtrl = controller;
  const current = () => !controller.signal.aborted && preview.value === p;
  try {
    const res = await branchStore.fetchAttachmentBlob(
      p.branchId,
      p.attachment.attachment_id,
      p.contextQuery,
      controller.signal,
    );
    if (!current()) return;
    const type = res.contentType.split(';')[0].trim().toLowerCase();
    if ((kind === 'image' && (!/^image\/(png|jpeg|webp)$/.test(type) ||
        type !== p.attachment.media_type)) || (kind === 'text' && type !== 'text/plain')) {
      degradedToNonPreview.value = true;
      return;
    }

    if (kind === 'text') {
      const fullText = await readBlobAsText(res.blob);
      if (!current()) return;
      const lines = fullText.replace(/\r\n?/g, '\n').split('\n');
      textSnippet.value = lines.slice(0, 10).join('\n') + (lines.length > 10 ? '\n…' : '');
    } else if (kind === 'image') {
      const url = URL.createObjectURL(res.blob);
      imageUrl.value = branchStore.trackObjectUrl(url);
    }
  } catch (err) {
    if (!current()) return;
    const msg = err instanceof Error ? err.message : '加载预览失败';
    if (msg.includes('不支持站内直接预览') || msg.includes('PREVIEW_UNAVAILABLE')) {
      degradedToNonPreview.value = true;
    } else {
      errorMessage.value = msg;
    }
  } finally {
    if (current()) loading.value = false;
  }
}

watch(
  () => preview.value,
  (val) => {
    if (outsideTimer) {
      clearTimeout(outsideTimer);
      outsideTimer = null;
    }
    if (!val) {
      outsideReady = false;
      cleanupContent();
      return;
    }
    outsideReady = false;
    outsideTimer = setTimeout(() => {
      outsideReady = true;
    }, 0);
    void loadLightweightPreview();
  },
  { immediate: true },
);

function handleOpenViewer() {
  const p = preview.value;
  if (!p || p.attachment.availability === 'missing') return;
  branchStore.openAttachmentViewer({
    branchId: p.branchId,
    attachment: p.attachment,
    contextQuery: p.contextQuery,
    citation: p.citation ?? null,
    canFocusInTarget: p.canFocusInTarget,
    targetComposerBranchId: p.targetComposerBranchId,
    targetChildKey: p.targetChildKey,
    isHistorical: p.isHistorical,
  });
}

function handleAskHarness() {
  const p = preview.value;
  if (!p || p.isHistorical || p.attachment.availability === 'missing') return;
  const payload = {
    attachmentId: p.attachment.attachment_id,
    targetComposerBranchId: p.targetComposerBranchId ?? p.branchId,
    targetChildKey: p.targetChildKey,
  };
  branchStore.closeAttachmentPreview();
  emit('ask-harness', payload);
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && preview.value && !branchStore.activeAttachmentViewer) {
    event.preventDefault();
    branchStore.closeAttachmentPreview();
  }
}

function onPointerDownOutside(event: MouseEvent) {
  if (!preview.value || !outsideReady) return;
  const target = event.target as Node | null;
  if (target && popoverRef.value?.contains(target)) return;
  branchStore.closeAttachmentPreview();
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown);
  document.addEventListener('mousedown', onPointerDownOutside, true);
});

onBeforeUnmount(() => {
  if (outsideTimer) clearTimeout(outsideTimer);
  cleanupContent();
  window.removeEventListener('keydown', onKeydown);
  document.removeEventListener('mousedown', onPointerDownOutside, true);
});
</script>

<template>
  <Teleport to="body">
    <Transition name="curio-popover">
      <div
        v-if="preview"
        ref="popoverRef"
        role="dialog"
        aria-modal="false"
        aria-label="附件预览"
        data-testid="attachment-preview-popover"
        class="fixed z-[70] w-[min(320px,calc(100vw-24px))] overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)]"
        :style="positionStyle"
      >
        <!-- 顶部元信息 -->
        <div class="flex items-start justify-between gap-2 border-b border-[var(--border-default)] bg-[var(--bg-canvas)]/60 px-3 py-2.5">
          <div class="flex min-w-0 items-start gap-2">
            <AttachmentTypeIcon :extension="preview.attachment.extension" :size="16" class="mt-0.5" />
            <div class="min-w-0">
              <p class="break-all text-xs font-semibold text-[var(--text-primary)]">
                {{ preview.attachment.name }}
              </p>
              <p class="mt-0.5 text-[11px] text-[var(--text-muted)]">
                .{{ preview.attachment.extension || 'file' }} · {{ formatFileSize(preview.attachment.size_bytes) }}
                <span v-if="preview.sourceLabel"> · {{ preview.sourceLabel }}</span>
              </p>
            </div>
          </div>
          <button
            type="button"
            data-testid="preview-popover-close"
            class="inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            aria-label="关闭附件预览"
            @click="branchStore.closeAttachmentPreview()"
          >
            <X :size="14" :stroke-width="1.75" />
          </button>
        </div>

        <!-- 预览主体 -->
        <div class="p-3 space-y-2.5">
          <div
            v-if="preview.attachment.availability === 'missing' || errorMessage"
            class="flex items-start gap-2 rounded-[var(--radius-md)] border border-[var(--status-danger)]/40 bg-[var(--status-danger-soft)] px-2.5 py-2 text-xs text-[var(--status-danger)]"
          >
            <AlertTriangle :size="14" class="mt-0.5 shrink-0" />
            <span>{{ errorMessage || '这个附件的文件已丢失，无法打开或设为重点参考。' }}</span>
          </div>

          <div v-else-if="loading" aria-busy="true">
            <ContentSkeleton
              v-if="effectiveKind === 'image' || effectiveKind === 'pdf'"
              shape="image"
              class="h-36"
            />
            <ContentSkeleton v-else class="py-3" />
          </div>

          <template v-else-if="effectiveKind === 'image' && imageUrl">
            <div class="overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] p-1">
              <img
                :src="imageUrl"
                :alt="preview.attachment.name"
                class="mx-auto max-h-40 w-auto rounded-[var(--radius-sm)] object-contain"
              />
            </div>
          </template>

          <template v-else-if="effectiveKind === 'text' && textSnippet !== null">
            <pre
              class="max-h-36 overflow-auto rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-subtle)]/70 p-2 font-mono text-[11px] leading-relaxed text-[var(--text-primary)] whitespace-pre-wrap break-words"
              v-text="textSnippet"
            />
          </template>

          <template v-else-if="effectiveKind === 'pdf'">
            <p class="rounded-[var(--radius-md)] bg-[var(--bg-subtle)]/65 px-2.5 py-2 text-xs leading-relaxed text-[var(--text-secondary)]">
              PDF 文件可在站内预览窗口中打开查看。
            </p>
          </template>

          <!-- 非原生安全预览格式：清晰说明 + 「设为重点去提问」入口（不自动发问） -->
          <template v-else>
            <p class="rounded-[var(--radius-md)] bg-[var(--bg-subtle)]/65 px-2.5 py-2 text-xs leading-relaxed text-[var(--text-secondary)]">
              当前格式（.{{ preview.attachment.extension || '未知' }}）暂不支持直接预览。你可以先将它设为重点参考，发送问题后让 Harness 读取内容。
            </p>
            <p
              v-if="preview.isHistorical"
              class="text-[11px] text-[var(--status-warning)]"
            >
              历史版本只读，回到最新对话后才能提问。
            </p>
          </template>

          <!-- 底部操作按钮 -->
          <div class="flex items-center justify-end gap-2 pt-0.5">
            <Button
              v-if="effectiveKind !== 'none' && preview.attachment.availability === 'available' && !errorMessage"
              size="xs"
              data-testid="preview-open-viewer"
              @click="handleOpenViewer"
            >
              <ExternalLink :size="12" :stroke-width="1.8" />
              打开
            </Button>

            <Button
              v-if="effectiveKind === 'none' && preview.attachment.availability === 'available'"
              size="xs"
              data-testid="preview-ask-harness"
              :disabled="Boolean(preview.isHistorical || preview.canFocusInTarget === false)"
              @click="handleAskHarness"
            >
              <MessageSquarePlus :size="12" :stroke-width="1.8" />
              设为重点去提问
            </Button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
