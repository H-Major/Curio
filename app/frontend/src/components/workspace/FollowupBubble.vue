<script setup lang="ts">
import PathText from './PathText.vue';
import SessionNote from './SessionNote.vue';
import MessageAttachmentStrip from '@/components/attachments/MessageAttachmentStrip.vue';
import { useBranchStore } from '@/stores/branch';
import type { Attachment, Guidance, QueueItem } from '@/types/api';

const props = defineProps<{
  branchId: string;
  item: QueueItem | Guidance;
  runId?: string | null;
  historical?: boolean;
  compact?: boolean;
  flashing?: boolean;
}>();
const store = useBranchStore();
function preview({
  attachment,
  rect,
}: {
  attachment: Attachment;
  rect: DOMRectReadOnly | { top: number; left: number; width: number; height: number };
}) {
  store.openAttachmentPreview({
    branchId: props.branchId,
    attachment,
    anchorRect: rect,
    contextQuery: props.runId ? { run_id: props.runId } : { queue_item_id: props.item.item_id },
    sourceLabel: props.runId ? '引导时添加' : '尚未发送',
    canFocusInTarget: false,
    targetComposerBranchId: props.branchId,
    isHistorical: !!props.historical,
  });
}
</script>
<template>
  <div
    class="ml-auto flex w-fit max-w-[85%] flex-col items-end gap-1 sm:max-w-3/4"
    :data-queue-item="item.item_id"
  >
    <SessionNote v-if="'session_message' in item && item.session_message" :message="item.session_message" />
    <div
      v-else
      class="max-w-full rounded-[22px] bg-[var(--bg-user-bubble)] px-4 py-2.5 text-[var(--text-primary)]"
      :class="{ 'ring-2 ring-[var(--control-outline)]/60': flashing }"
      style="font-size: var(--reading-font-size); line-height: var(--reading-line-height)"
    >
      <div v-if="runId" class="mb-1 text-xs font-medium text-[var(--accent-primary)]">引导</div>
      <div class="whitespace-pre-wrap break-words"><PathText :text="item.question" :spans="item.path_spans" /></div>
    </div>
    <MessageAttachmentStrip
      :attachments="item.question_files.attachments"
      :compact="compact"
      @preview="preview"
    />
    <span
      v-if="item.question_files.focus_attachment_ids.length"
      class="text-xs text-[var(--text-muted)]"
      >已引用 {{ item.question_files.focus_attachment_ids.length }} 份文件</span
    >
    <slot />
  </div>
</template>
