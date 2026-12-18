<script setup lang="ts">
import type { Compression } from '@/types/api';
defineProps<{ state: Compression }>();
defineEmits<{ cancel: [] }>();
</script>
<template>
  <div
    class="flex w-full flex-wrap items-center gap-2 py-1 text-xs text-[var(--text-secondary)]"
    @click.stop
  >
    <span role="status"
      >{{
        state.phase === 'merge'
          ? '正在合并摘要'
          : state.phase === 'validate'
            ? '正在核算输入长度'
            : '正在压缩上下文'
      }}
      · {{ state.completed_batches }}/{{ state.total_batches }} 批</span
    >
    <div
      role="progressbar"
      aria-label="压缩进度"
      :aria-valuenow="state.progress"
      class="h-1 min-w-14 flex-1 overflow-hidden rounded-full bg-[var(--bg-subtle)]"
    >
      <div
        class="h-full rounded-full bg-[var(--accent-primary)] transition-[width] duration-500 ease-out motion-reduce:transition-none"
        :style="{ width: state.progress + '%' }"
      ></div>
    </div>
    <button type="button" class="cursor-pointer hover:underline" @click="$emit('cancel')">
      取消压缩
    </button>
  </div>
</template>
