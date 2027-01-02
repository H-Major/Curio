<script setup lang="ts">
import { ref, watch } from 'vue';
import { getApiClient } from '@/api/transport';
import { recoverRead } from '@/lib/readRecovery';
import type { ImageBody } from '@/types/timeline';
import { Image, X, ZoomIn } from 'lucide-vue-next';
const props = defineProps<{ run: string; image: ImageBody }>();
const api = getApiClient();
const thumbnail = ref('');
const full = ref('');
const failed = ref(false);
const dialog = ref<HTMLDialogElement>();
let control: AbortController | undefined;
function close() {
  control?.abort();
  if (dialog.value?.open) dialog.value.close();
  if (full.value && full.value !== thumbnail.value) URL.revokeObjectURL(full.value);
  full.value = '';
}
async function open() {
  close();
  const controller = (control = new AbortController());
  dialog.value?.showModal();
  if (props.image.mime === 'image/gif' && thumbnail.value) {
    full.value = thumbnail.value;
    return;
  }
  try {
    const data = await api.executionMedia!(
      props.run,
      props.image.media_id,
      'original',
      controller.signal,
    );
    if (!controller.signal.aborted) full.value = URL.createObjectURL(data);
  } catch {
    if (!controller.signal.aborted) {
      failed.value = true;
      close();
    }
  }
}
watch(
  [
    () => props.run,
    () => props.image.media_id,
    () => props.image.state,
    () => props.image.has_thumbnail,
    () => props.image.mime,
  ],
  (_, __, cleanup) => {
    const image = props.image;
    failed.value = false;
    const controller = new AbortController();
    const run = props.run;
    const current = () => !controller.signal.aborted;
    const gif = image.mime === 'image/gif';
    if (image.state === 'available' && (gif || image.has_thumbnail) && api.executionMedia) {
      void recoverRead(
        () => api.executionMedia!(run, image.media_id, gif ? 'original' : 'thumb', controller.signal),
        current,
      )
        .then((blob) => {
          if (current()) thumbnail.value = URL.createObjectURL(blob);
        })
        .catch(() => {});
    }
    cleanup(() => {
      close();
      controller.abort();
      if (thumbnail.value) URL.revokeObjectURL(thumbnail.value);
      thumbnail.value = '';
    });
  },
  { immediate: true },
);
</script>

<template>
  <button
    v-if="image.state === 'available' && !failed"
    type="button"
    class="group relative my-1 grid w-fit max-w-full cursor-zoom-in place-items-center overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)]"
    :style="{
      aspectRatio: (image.width || 1) + '/' + (image.height || 1),
      width:
        Math.min(image.width || 240, 360, (240 * (image.width || 1)) / (image.height || 1)) + 'px',
    }"
    aria-label="查看过程图片原图"
    @click="open"
  >
    <img
      v-if="thumbnail"
      :src="thumbnail"
      alt="执行过程预览"
      class="block max-h-60 w-full object-contain"
    />
    <span v-else class="inline-flex items-center gap-1 p-2"><Image :size="15" /> 查看原图</span>
    <ZoomIn
      class="absolute right-2 bottom-2 rounded bg-black/50 p-1 text-white opacity-0 group-hover:opacity-100"
      aria-hidden="true"
    />
  </button>
  <span v-else class="inline-flex items-center gap-1 py-1"
    ><Image :size="14" />{{
      image.state === 'pending'
        ? '正在准备图片'
        : image.state === 'expired'
          ? '过程图片已过期'
          : '图片无法预览'
    }}</span
  >
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="m-auto max-h-[95dvh] max-w-[96vw] rounded-xl bg-[var(--bg-surface)] text-[var(--text-primary)] backdrop:bg-black/65"
      aria-label="过程图片"
      @close="close"
      @click.self="close"
    >
      <button
        type="button"
        aria-label="关闭图片"
        class="absolute right-2 top-2 rounded-full bg-black/70 p-2 text-white"
        @click="close"
      >
        <X :size="18" />
      </button>
      <img
        v-if="full"
        :src="full"
        alt="执行过程原图"
        class="max-h-[94dvh] max-w-[94vw] object-contain"
      />
      <div v-else class="p-14 text-sm" role="status">正在加载原图…</div>
    </dialog>
  </Teleport>
</template>
