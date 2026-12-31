<script setup lang="ts">
import { computed } from 'vue';
import { Star, X } from 'lucide-vue-next';
import { truncateFilenameMiddle } from '@/engine/attachmentRules';
import type { ClientUploadItem } from '@/lib/attachmentHelpers';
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


// 上文带入的星标文件只显示标签，不重复列出本轮新增附件。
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
</script>

<template>
  <div
    v-if="uploads.length > 0 || inheritedFocusItems.length > 0"
    data-testid="draft-attachments-bar"
    class="space-y-1.5"
  >
    <!-- 本轮新增附件卡片列表 -->
    <div v-if="uploads.length > 0" class="grid grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] gap-2">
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

    <!-- 上文带入的星标文件（不占 10 份新增配额） -->
    <div v-if="inheritedFocusItems.length > 0" class="flex flex-wrap items-center gap-1">
      <span class="inline-flex items-center gap-1 text-[10px] font-medium text-[var(--accent-primary)]">
        <Star :size="11" :stroke-width="2" class="fill-current" />
        星标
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
          :aria-label="`取消 ${mat.name} 的星标`"
          @click="emit('toggle-focus', mat.attachment_id)"
        >
          <X :size="11" :stroke-width="2.2" />
        </button>
      </span>
    </div>
  </div>
</template>
