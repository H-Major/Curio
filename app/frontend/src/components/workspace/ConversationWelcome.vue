<script setup lang="ts">
import { Sparkles } from 'lucide-vue-next';
defineProps<{ title?: string }>();
</script>
<template>
  <div
    class="flex flex-col items-center justify-center rounded-[var(--radius-xl)] border border-dashed border-[var(--border-default)] bg-[var(--bg-surface)]/60 px-6 py-12 text-center"
  >
    <div
      class="mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
    >
      <Sparkles :size="20" :stroke-width="1.75" />
    </div>
    <h2 class="text-base font-semibold text-[var(--text-primary)]">
      {{ !title || title === '新建会话' ? '想聊点什么？' : `开始探索「${title}」` }}
    </h2>
  </div>
</template>
