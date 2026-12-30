<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { AlertTriangle, ExternalLink, MessageSquarePlus } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { isMarkdownFile } from '@/components/ui/markdownFile';
import { resolveEffectivePreviewKind } from '@/engine/attachmentRules';
import { readBlobAsText } from '@/lib/attachmentHelpers';
import { computeFloatingCardPosition } from '@/lib/floatingPosition';
import { useBranchStore } from '@/stores';
import AttachmentPreviewHeader from './AttachmentPreviewHeader.vue';
import AttachmentTextPreview from './AttachmentTextPreview.vue';

const emit = defineEmits<{
  'ask-harness': [
    payload: {
      attachmentId: string;
      targetComposerBranchId: string | null;
      targetChildKey?: string;
    },
  ];
}>();

const TEXT_PREVIEW_BYTES = 16 * 1024;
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

const showSource = ref(false);
const markdown = computed(
  () => textSnippet.value !== null && isMarkdownFile(preview.value?.attachment.name ?? ''),
);

const positionStyle = ref<{ left: string; top: string }>();
watch(
  [popoverRef, preview],
  ([el, current], _, onCleanup) => {
    if (!el || !current) return;
    // 按实际排版尺寸避让视口，排除进场缩放对测量的影响。
    const reposition = () => {
      const { left, top } = computeFloatingCardPosition(
        current.anchorRect ?? null,
        { width: el.offsetWidth, height: el.offsetHeight },
        { width: window.innerWidth, height: window.innerHeight },
      );
      positionStyle.value = { left: `${left}px`, top: `${top}px` };
    };
    reposition();
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(reposition) : null;
    observer?.observe(el);
    window.addEventListener('resize', reposition);
    onCleanup(() => {
      observer?.disconnect();
      window.removeEventListener('resize', reposition);
    });
  },
  { flush: 'post' },
);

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
  showSource.value = false;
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
    // PDF 仅在站内只读查看器中展示。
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
    if (
      (kind === 'image' &&
        (!/^image\/(png|jpeg|webp)$/.test(type) || type !== p.attachment.media_type)) ||
      (kind === 'text' && type !== 'text/plain')
    ) {
      degradedToNonPreview.value = true;
      return;
    }

    if (kind === 'text') {
      const snippet = await readBlobAsText(res.blob.slice(0, TEXT_PREVIEW_BYTES));
      if (!current()) return;
      // 按字节限制长单行的排版开销，去掉截断多字节字符产生的替代符。
      textSnippet.value =
        res.blob.size > TEXT_PREVIEW_BYTES ? snippet.replace(/\uFFFD$/, '') + '\n…' : snippet;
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
    showSource: showSource.value,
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
  <Teleport :to="machineLayer">
    <Transition name="curio-popover">
      <div
        v-if="preview"
        ref="popoverRef"
        role="dialog"
        aria-modal="false"
        aria-label="附件预览"
        data-testid="attachment-preview-popover"
        class="fixed z-[70] flex max-h-[min(480px,75dvh)] w-[min(560px,calc(100vw-24px))] flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
        :style="positionStyle"
      >
        <AttachmentPreviewHeader
          v-model:source="showSource"
          :attachment="preview.attachment"
          :source-label="preview.sourceLabel"
          :markdown="markdown"
          @close="branchStore.closeAttachmentPreview()"
        >
          <Button
            v-if="
              effectiveKind !== 'none' &&
              preview.attachment.availability === 'available' &&
              !errorMessage
            "
            variant="ghost"
            size="icon"
            class="size-10 rounded-full"
            data-testid="preview-open-viewer"
            aria-label="打开文件"
            title="打开文件"
            @click="handleOpenViewer"
          >
            <ExternalLink :size="18" :stroke-width="1.75" aria-hidden="true" />
          </Button>
        </AttachmentPreviewHeader>

        <AttachmentTextPreview
          v-if="textSnippet !== null"
          :key="preview.attachment.attachment_id"
          :text="textSnippet"
          :markdown="markdown"
          :source="showSource"
        />
        <div
          v-else
          class="min-h-0 overflow-y-auto overscroll-contain p-4 text-sm leading-relaxed [overflow-wrap:anywhere]"
        >
          <div
            v-if="preview.attachment.availability === 'missing' || errorMessage"
            class="flex items-start gap-2 text-[var(--status-danger)]"
          >
            <AlertTriangle :size="16" class="mt-1 shrink-0" />
            <span>{{ errorMessage || '这个附件的文件已丢失，无法打开或设为星标。' }}</span>
          </div>

          <div v-else-if="loading" aria-busy="true">
            <ContentSkeleton v-if="effectiveKind === 'image'" shape="image" class="h-64" />
            <ContentSkeleton v-else class="py-2" />
          </div>

          <img
            v-else-if="effectiveKind === 'image' && imageUrl"
            :src="imageUrl"
            :alt="preview.attachment.name"
            class="mx-auto max-h-[min(380px,52dvh)] rounded-[var(--radius-sm)] object-contain"
          />

          <p v-else-if="effectiveKind === 'pdf'" class="text-[var(--text-secondary)]">
            点击右上角的打开图标查看 PDF。
          </p>

          <div v-else class="space-y-3 text-[var(--text-secondary)]">
            <p>当前格式暂不支持直接预览。可以先将文件设为星标，再发送问题让 AI 阅读。</p>
            <p v-if="preview.isHistorical" class="text-xs text-[var(--status-warning)]">
              历史版本只读，回到最新对话后才能提问。
            </p>
            <Button
              v-if="preview.attachment.availability === 'available'"
              size="sm"
              class="ml-auto flex"
              data-testid="preview-ask-harness"
              :disabled="Boolean(preview.isHistorical || preview.canFocusInTarget === false)"
              @click="handleAskHarness"
            >
              <MessageSquarePlus :size="14" :stroke-width="1.75" />
              星标并提问
            </Button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
