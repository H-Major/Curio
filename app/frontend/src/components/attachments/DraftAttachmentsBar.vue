<script setup lang="ts">
import { computed } from 'vue';
import { Info, Star, X } from 'lucide-vue-next';
import { truncateFilenameMiddle } from '@/engine/attachmentRules';
import type { ClientUploadItem } from '@/lib/attachmentHelpers';
import { useSettingsStore } from '@/stores';
import type { Attachment, MaterialRecord } from '@/types/api';
import AttachmentChip from './AttachmentChip.vue';

const props = withDefaults(
  defineProps<{
    uploads: readonly ClientUploadItem[];
    focusAttachmentIds: readonly string[];
    inheritedMaterials?: readonly MaterialRecord[];
    disabled?: boolean;
    compact?: boolean;
  }>(),
  {
    inheritedMaterials: () => [],
    disabled: false,
    compact: false,
  },
);

const emit = defineEmits<{
  'preview-attachment': [
    payload: {
      attachment: Attachment;
      rect: { top: number; left: number; width: number; height: number };
      isDraftOwn: boolean;
    },
  ];
  'remove-upload': [uploadId: string];
  'retry-upload': [uploadId: string];
  'reselect-upload': [payload: { uploadId: string; file: File }];
  'toggle-focus': [attachmentId: string];
}>();

const settingsStore = useSettingsStore();

// 在重点列表中筛选出「非本轮新增、来自路径继承」的点名重点文件，以紧凑标签展示
const draftReadyIds = computed(
  () =>
    new Set(
      props.uploads
        .map((u) => u.attachment?.attachment_id)
        .filter((id): id is string => Boolean(id)),
    ),
);

const inheritedFocusItems = computed(() => {
  const byId = new Map(props.inheritedMaterials.map((m) => [m.attachment_id, m]));
  return props.focusAttachmentIds
    .filter((id) => !draftReadyIds.value.has(id))
    .map((id) => byId.get(id))
    .filter((item): item is MaterialRecord => Boolean(item));
});

const modelCapabilityHint = computed<string | null>(() => {
  if (props.uploads.length === 0 && props.focusAttachmentIds.length === 0) return null;
  const filesCap = settingsStore.filesCapability;
  const modelFiles = settingsStore.selectedModelFilesCapability;
  if (!filesCap || !modelFiles) return null;
  const hasImage = props.uploads.some((u) =>
    ['png', 'jpg', 'jpeg', 'webp'].includes((u.attachment?.extension ?? '').toLowerCase()),
  );
  if (hasImage && !modelFiles.vision) {
    return filesCap.ocr_ready
      ? '当前模型未启用视觉输入，图片将交由受限工具按需 OCR 处理。'
      : '当前模型未启用视觉输入且 OCR 未就绪，图片可能无法读取。';
  }
  if (!filesCap.reader_ready) {
    return '文档读取器暂未就绪，非原生文档可能无法被模型读取。';
  }
  return null;
});
</script>

<template>
  <div
    v-if="uploads.length > 0 || inheritedFocusItems.length > 0"
    data-testid="draft-attachments-bar"
    class="space-y-1.5"
  >
    <!-- 本轮新增附件卡片列表 -->
    <div v-if="uploads.length > 0" class="flex flex-wrap items-center gap-1.5">
      <AttachmentChip
        v-for="item in uploads"
        :key="item.uploadId"
        mode="draft"
        :name="item.name"
        :size-bytes="item.sizeBytes"
        :extension="item.attachment?.extension"
        :state="item.state"
        :progress="item.progress"
        :just-completed="item.justCompleted"
        :has-local-file="item.hasLocalFile"
        :attachment="item.attachment"
        :error="item.error"
        :focused="
          Boolean(item.attachment && focusAttachmentIds.includes(item.attachment.attachment_id))
        "
        :disabled="disabled"
        :compact="compact"
        @preview="
          item.attachment &&
            emit('preview-attachment', {
              attachment: item.attachment,
              rect: $event,
              isDraftOwn: true,
            })
        "
        @remove="emit('remove-upload', item.uploadId)"
        @retry="emit('retry-upload', item.uploadId)"
        @reselect="emit('reselect-upload', { uploadId: item.uploadId, file: $event })"
        @toggle-focus="
          item.attachment && emit('toggle-focus', item.attachment.attachment_id)
        "
      />
    </div>

    <!-- 点名的路径继承重点文件芯片（不占 10 份新增配额） -->
    <div v-if="inheritedFocusItems.length > 0" class="flex flex-wrap items-center gap-1">
      <span class="inline-flex items-center gap-1 text-[10px] font-medium text-[var(--accent-primary)]">
        <Star :size="11" :stroke-width="2" class="fill-current" />
        本轮重点：
      </span>
      <span
        v-for="mat in inheritedFocusItems"
        :key="mat.attachment_id"
        data-testid="focus-material-chip"
        class="inline-flex max-w-[200px] items-center gap-1 rounded-full border border-[var(--accent-primary)]/40 bg-[var(--accent-primary-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]"
      >
        <button
          type="button"
          class="min-w-0 truncate hover:underline focus-visible:outline-none"
          :title="mat.name"
          @click="
            emit('preview-attachment', {
              attachment: mat,
              rect: { top: 240, left: 260, width: 160, height: 28 },
              isDraftOwn: false,
            })
          "
        >
          {{ truncateFilenameMiddle(mat.name, 20) }}
        </button>
        <button
          v-if="!disabled"
          type="button"
          class="inline-flex h-3.5 w-3.5 shrink-0 cursor-pointer items-center justify-center rounded-full hover:bg-[var(--accent-primary)]/20 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[var(--accent-primary)]"
          :aria-label="`取消重点资料 ${mat.name}`"
          @click="emit('toggle-focus', mat.attachment_id)"
        >
          <X :size="10" :stroke-width="2.2" />
        </button>
      </span>
    </div>

    <!-- 模型文件能力轻提示（随切换模型动态更新） -->
    <p
      v-if="modelCapabilityHint"
      data-testid="model-files-hint"
      class="flex items-center gap-1 text-[11px] text-[var(--text-muted)]"
    >
      <Info :size="12" :stroke-width="1.75" class="shrink-0" />
      <span>{{ modelCapabilityHint }}</span>
    </p>
  </div>
</template>
