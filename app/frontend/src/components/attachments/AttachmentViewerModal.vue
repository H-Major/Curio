<script setup lang="ts">
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  AlertTriangle,
  Info,
  MessageSquarePlus,
  Star,
  X,
} from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { formatFileSize, resolveEffectivePreviewKind } from '@/engine/attachmentRules';
import { hasPdfMagicHeader, readBlobAsText } from '@/lib/attachmentHelpers';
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

const loading = ref(false);
const errorMessage = ref<string | null>(null);
const degradedPreview = ref(false);
const textLines = ref<string[]>([]);
const objectUrl = ref<string | null>(null);
const locateNotice = ref<string | null>(null);
const highlightedLineRange = ref<{ start: number; end: number } | null>(null);
const textContainerRef = ref<HTMLElement | null>(null);
let abortCtrl: AbortController | null = null;

const viewer = computed(() => branchStore.activeAttachmentViewer);

const effectiveKind = computed(() => {
  const v = viewer.value;
  if (!v) return 'none';
  if (v.attachment.availability === 'missing' || degradedPreview.value) return 'none';
  return resolveEffectivePreviewKind(v.attachment.preview_kind, v.attachment.media_type, {
    pdfSupported: typeof navigator !== 'undefined' ? navigator.pdfViewerEnabled : undefined,
  });
});

const citationSummary = computed<string | null>(() => {
  const c = viewer.value?.citation;
  if (!c) return null;
  const parts: string[] = [];
  if (c.page) parts.push(`第 ${c.page} 页`);
  if (c.sheet) parts.push(`工作表「${c.sheet}」`);
  if (c.lineStart && c.lineEnd && c.lineEnd !== c.lineStart) {
    parts.push(`第 ${c.lineStart}–${c.lineEnd} 行`);
  } else if (c.lineStart) {
    parts.push(`第 ${c.lineStart} 行`);
  }
  if (c.chapter) parts.push(`章节「${c.chapter}」`);
  return parts.length > 0 ? parts.join(' · ') : null;
});

const pdfViewerSrc = computed<string | null>(() => {
  if (!objectUrl.value || effectiveKind.value !== 'pdf') return null;
  const page = viewer.value?.citation?.page;
  return page ? `${objectUrl.value}#page=${page}` : objectUrl.value;
});

function cleanupContent() {
  if (abortCtrl) {
    abortCtrl.abort();
    abortCtrl = null;
  }
  if (objectUrl.value) {
    branchStore.revokeObjectUrl(objectUrl.value);
    objectUrl.value = null;
  }
  textLines.value = [];
  errorMessage.value = null;
  degradedPreview.value = false;
  locateNotice.value = null;
  highlightedLineRange.value = null;
  loading.value = false;
}

async function loadViewerContent() {
  cleanupContent();
  const v = viewer.value;
  if (!v) return;
  if (v.attachment.availability === 'missing') {
    errorMessage.value = '这个附件的文件已丢失，无法打开查看。';
    return;
  }

  const kind = resolveEffectivePreviewKind(v.attachment.preview_kind, v.attachment.media_type, {
    pdfSupported: typeof navigator !== 'undefined' ? navigator.pdfViewerEnabled : undefined,
  });
  if (kind === 'none') {
    degradedPreview.value = true;
    return;
  }

  loading.value = true;
  const controller = new AbortController();
  abortCtrl = controller;
  const current = () => !controller.signal.aborted && viewer.value === v;
  try {
    const res = await branchStore.fetchAttachmentBlob(
      v.branchId,
      v.attachment.attachment_id,
      v.contextQuery,
      controller.signal,
    );
    if (!current()) return;
    const type = res.contentType.split(';')[0].trim().toLowerCase();
    if ((kind === 'image' && (!/^image\/(png|jpeg|webp)$/.test(type) ||
        type !== v.attachment.media_type)) || (kind === 'text' && type !== 'text/plain')) {
      degradedPreview.value = true;
      return;
    }

    if (kind === 'text') {
      const fullText = await readBlobAsText(res.blob);
      if (!current()) return;
      const lines = fullText.replace(/\r\n?/g, '\n').split('\n');
      textLines.value = lines;

      // 解析文本/源码引用定位坐标（绝不猜测位置）
      const c = v.citation;
      if (c) {
        if (c.lineStart && c.lineStart <= lines.length) {
          const end = Math.min(lines.length, c.lineEnd ?? c.lineStart);
          highlightedLineRange.value = { start: c.lineStart, end };
        } else if (c.chapter) {
          const needle = c.chapter.toLowerCase();
          const idx = lines.findIndex((line) => line.toLowerCase().includes(needle));
          if (idx >= 0) {
            highlightedLineRange.value = { start: idx + 1, end: idx + 1 };
          } else {
            locateNotice.value = '已打开文件，但未能精确定位到引用处。';
          }
        } else if (c.page || c.sheet || c.lineStart) {
          locateNotice.value = '已打开文件，但未能精确定位到引用处。';
        }
      }

      if (highlightedLineRange.value) {
        void nextTick(() => {
          const lineEl = textContainerRef.value?.querySelector(
            `[data-line-number="${highlightedLineRange.value?.start}"]`,
          );
          if (lineEl && typeof lineEl.scrollIntoView === 'function') {
            lineEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
          }
        });
      }
    } else if (kind === 'image' || kind === 'pdf') {
      if (kind === 'pdf') {
        const valid = type === 'application/pdf' && await hasPdfMagicHeader(res.blob);
        if (!current()) return;
        if (!valid) {
          degradedPreview.value = true;
          return;
        }
        const safePdfBlob = new Blob([res.blob], { type: 'application/pdf' });
        const url = URL.createObjectURL(safePdfBlob);
        objectUrl.value = branchStore.trackObjectUrl(url);
      } else {
        const url = URL.createObjectURL(res.blob);
        objectUrl.value = branchStore.trackObjectUrl(url);
      }
      if (v.citation) {
        if (kind === 'image' && (v.citation.page || v.citation.lineStart || v.citation.sheet || v.citation.chapter)) {
          locateNotice.value = '已打开图片（图片暂不支持定位到具体位置）。';
        } else if (kind === 'pdf' && !v.citation.page && (v.citation.chapter || v.citation.lineStart || v.citation.sheet)) {
          locateNotice.value = '已打开 PDF，暂不支持直接定位到该章节或行号。';
        }
      }
    }
  } catch (err) {
    if (!current()) return;
    const msg = err instanceof Error ? err.message : '加载文件失败';
    if (msg.includes('不支持站内直接预览') || msg.includes('PREVIEW_UNAVAILABLE')) {
      degradedPreview.value = true;
    } else {
      errorMessage.value = msg;
    }
  } finally {
    if (current()) loading.value = false;
  }
}

watch(
  () => viewer.value,
  (val) => {
    if (!val) {
      cleanupContent();
      return;
    }
    void loadViewerContent();
  },
  { immediate: true },
);

function handleClose() {
  branchStore.closeAttachmentViewer();
}

function handleAskOrFocus() {
  const v = viewer.value;
  if (!v || v.isHistorical || v.attachment.availability === 'missing') return;
  const payload = {
    attachmentId: v.attachment.attachment_id,
    targetComposerBranchId: v.targetComposerBranchId ?? v.branchId,
    targetChildKey: v.targetChildKey,
  };
  branchStore.closeAttachmentViewer();
  emit('ask-harness', payload);
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && viewer.value) {
    event.preventDefault();
    handleClose();
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown);
});

onBeforeUnmount(() => {
  cleanupContent();
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <Teleport to="body">
    <Transition name="curio-modal">
      <div
        v-if="viewer"
        role="dialog"
        aria-modal="true"
        aria-label="附件预览"
        data-testid="attachment-viewer-modal"
        class="fixed inset-0 z-[75] flex items-center justify-center p-4"
      >
        <div
          class="fixed inset-0 bg-[var(--overlay-backdrop)]"
          @click="handleClose"
        />

        <div
          class="curio-modal-panel relative z-10 flex h-[min(84vh,780px)] w-full max-w-4xl flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)]"
        >
        <!-- 顶部元信息与控制栏 -->
        <header class="flex items-center justify-between gap-3 border-b border-[var(--border-default)] bg-[var(--bg-canvas)]/70 px-4 py-3">
          <div class="flex min-w-0 items-center gap-2.5">
            <AttachmentTypeIcon :extension="viewer.attachment.extension" :size="18" />
            <div class="min-w-0">
              <h2 class="truncate text-sm font-semibold text-[var(--text-primary)]">
                {{ viewer.attachment.name }}
              </h2>
              <p class="mt-0.5 text-[11px] text-[var(--text-muted)]">
                只读查看 · {{ formatFileSize(viewer.attachment.size_bytes) }}
                <span v-if="citationSummary" class="ml-1.5 font-medium text-[var(--accent-primary)]">
                  · 引用：{{ citationSummary }}
                </span>
              </p>
            </div>
          </div>

          <div class="flex shrink-0 items-center gap-2">
            <Button
              v-if="!viewer.isHistorical && viewer.attachment.availability === 'available' && viewer.canFocusInTarget !== false"
              variant="outline"
              size="xs"
              data-testid="viewer-focus-button"
              @click="handleAskOrFocus"
            >
              <Star :size="12" :stroke-width="1.8" />
              设为重点参考
            </Button>
            <button
              type="button"
              data-testid="viewer-close-button"
              class="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
              aria-label="关闭附件预览"
              @click="handleClose"
            >
              <X :size="16" :stroke-width="1.75" />
            </button>
          </div>
        </header>

        <!-- 无法精确定位时的轻提示（绝不猜测位置） -->
        <div
          v-if="locateNotice"
          data-testid="viewer-locate-notice"
          class="flex items-center gap-2 border-b border-[var(--border-default)] bg-[var(--bg-subtle)]/70 px-4 py-1.5 text-xs text-[var(--text-secondary)]"
        >
          <Info :size="13" :stroke-width="1.75" class="shrink-0 text-[var(--accent-primary)]" />
          <span>{{ locateNotice }}</span>
        </div>

        <!-- 主体只读展示区 -->
        <div class="min-h-0 flex-1 overflow-auto bg-[var(--bg-canvas)]/45 p-4">
          <div
            v-if="errorMessage"
            class="mx-auto mt-10 flex max-w-md items-start gap-2.5 rounded-[var(--radius-lg)] border border-[var(--status-danger)]/40 bg-[var(--status-danger-soft)] p-4 text-xs text-[var(--status-danger)]"
          >
            <AlertTriangle :size="16" class="mt-0.5 shrink-0" />
            <span>{{ errorMessage }}</span>
          </div>

          <div v-else-if="loading" aria-busy="true" class="h-full">
            <ContentSkeleton
              v-if="effectiveKind === 'image' || effectiveKind === 'pdf'"
              shape="image"
              class="h-full"
            />
            <ContentSkeleton v-else class="py-3" />
          </div>

          <!-- 1. 图片原件只读展示 -->
          <div
            v-else-if="effectiveKind === 'image' && objectUrl"
            class="flex min-h-full items-center justify-center"
          >
            <img
              :src="objectUrl"
              :alt="viewer.attachment.name"
              class="max-h-[70vh] max-w-full rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] object-contain shadow-[var(--shadow-bubble)]"
            />
          </div>

          <!-- 2. 文本/源码纯 textContent 按行只读展示（支持行号高亮与定位） -->
          <div
            v-else-if="effectiveKind === 'text'"
            ref="textContainerRef"
            data-testid="viewer-text-content"
            class="overflow-x-auto rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)] py-2 font-mono text-xs leading-6"
          >
            <div
              v-for="(line, idx) in textLines"
              :key="idx"
              :data-line-number="idx + 1"
              :data-highlighted="
                String(
                  Boolean(
                    highlightedLineRange &&
                      idx + 1 >= highlightedLineRange.start &&
                      idx + 1 <= highlightedLineRange.end,
                  ),
                )
              "
              class="flex px-3 transition-colors duration-200 motion-reduce:transition-none"
              :class="
                highlightedLineRange &&
                idx + 1 >= highlightedLineRange.start &&
                idx + 1 <= highlightedLineRange.end
                  ? 'bg-[var(--anchor-tint-hover)] ring-1 ring-inset ring-[var(--accent-primary)]/35'
                  : ''
              "
            >
              <span class="mr-4 w-9 shrink-0 select-none text-right tabular-nums text-[var(--text-muted)]">
                {{ idx + 1 }}
              </span>
              <span class="min-w-0 flex-1 whitespace-pre-wrap break-all text-[var(--text-primary)]" v-text="line || ' '" />
            </div>
          </div>

          <!-- 3. PDF 受控只读查看（已校验 MIME 与 %PDF- 魔数并以严格 application/pdf Blob 承载；移除 sandbox="" 避免浏览器内置 PDF 插件被阻止） -->
          <div
            v-else-if="effectiveKind === 'pdf' && pdfViewerSrc"
            class="flex h-full flex-col overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)]"
          >
            <iframe
              :src="pdfViewerSrc"
              :title="viewer.attachment.name"
              data-testid="viewer-pdf-iframe"
              referrerpolicy="no-referrer"
              class="h-full w-full border-0"
            />
          </div>

          <!-- 4. 不可原生安全预览降级态 -->
          <div
            v-else
            class="mx-auto mt-12 max-w-md space-y-3 rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-6 text-center"
          >
            <p class="text-sm font-semibold text-[var(--text-primary)]">
              当前格式暂不支持直接预览
            </p>
            <p class="text-xs leading-relaxed text-[var(--text-secondary)]">
              为了安全，这里不会调用外部程序打开文件。你可以把它设为重点参考，发送问题后让 Harness 帮你读取并解答。
            </p>
            <div class="pt-1">
              <Button
                size="sm"
                data-testid="viewer-ask-harness-fallback"
                :disabled="Boolean(viewer.isHistorical || viewer.canFocusInTarget === false)"
                @click="handleAskOrFocus"
              >
                <MessageSquarePlus :size="14" :stroke-width="1.75" />
                设为重点去提问
              </Button>
            </div>
          </div>
        </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
