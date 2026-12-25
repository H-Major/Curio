<script setup lang="ts">
import { Download, LoaderCircle } from 'lucide-vue-next';
import { shallowRef, watch } from 'vue';
import { useBranchStore } from '@/stores';
import { pushToast } from '@/lib/toast';
import type { Attachment, AttachmentContextQuery } from '@/types/api';

const props = defineProps<{
  file: Attachment;
  branchId: string;
  query: AttachmentContextQuery;
  compact?: boolean;
}>();
const branch = useBranchStore();
const pending = shallowRef<AbortController>();
watch(
  () => [props.file.attachment_id, props.branchId, JSON.stringify(props.query)],
  (_, __, cleanup) => {
    cleanup(() => pending.value?.abort());
  },
  { immediate: true },
);
async function download() {
  if (pending.value) return;
  const request = new AbortController();
  pending.value = request;
  try {
    const { blob } = await branch.fetchAttachmentBlob(
      props.branchId,
      props.file.attachment_id,
      props.query,
      request.signal,
      true,
    );
    if (request.signal.aborted) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = props.file.name;
    a.click();
    const revoke = URL.revokeObjectURL?.bind(URL);
    if (revoke) setTimeout(() => revoke(a.href), 30000);
  } catch {
    if (!request.signal.aborted)
      pushToast('文件下载失败，请确认文件仍可用后重试。', { variant: 'warning' });
  } finally {
    pending.value = undefined;
  }
}
</script>

<template>
  <button
    type="button"
    :data-download-id="file.attachment_id"
    :aria-label="`下载 ${file.name}`"
    :disabled="!!pending || file.availability !== 'available'"
    class="inline-flex min-h-7 min-w-6 cursor-pointer items-center justify-center gap-1 rounded-md text-xs text-[var(--accent-primary)] hover:bg-[var(--bg-subtle)] disabled:cursor-default disabled:opacity-50"
    @click="download"
  >
    <LoaderCircle v-if="pending" class="animate-spin" :size="15" />
    <Download v-else :size="15" />
    <span v-if="!compact">下载</span>
  </button>
</template>
