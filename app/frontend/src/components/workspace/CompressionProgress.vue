<script setup lang="ts">
import type { Compression } from '@/types/api';
defineProps<{ state: Compression; readonly?: boolean }>();
defineEmits<{ cancel: [] }>();
</script>
<template>
  <div
    class="flex w-full flex-wrap items-center gap-2 py-1 text-xs text-[var(--text-secondary)]"
    @click.stop
  >
    <span role="status" class="sr-only"
      >{{
        state.phase === 'merge'
          ? '正在整理历史总结'
          : state.phase === 'validate'
            ? '正在计算对话长度'
            : '正在整理较长的历史对话'
      }}
      · 第 {{ state.completed_batches }}/{{ state.total_batches }} 段</span
    >
    <div
      role="progressbar"
      aria-label="整理进度"
      :aria-valuenow="state.progress"
      class="h-1 min-w-14 flex-1 overflow-hidden rounded-full bg-[var(--bg-subtle)]"
    >
      <div
        class="h-full rounded-full bg-[var(--accent-primary)] transition-[width] duration-500 ease-out motion-reduce:transition-none"
        :style="{ width: state.progress + '%' }"
      ></div>
    </div>
    <button :disabled="readonly" type="button" class="enabled:cursor-pointer enabled:hover:underline disabled:opacity-50" @click="$emit('cancel')">
      <span class="inline-block scale-[1.08333]">取消整理</span>
    </button>
  </div>
</template>
