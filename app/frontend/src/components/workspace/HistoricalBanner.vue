<script setup lang="ts">
import { History, Undo2 } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';

defineProps<{
  versionIndex: number;
}>();

const emit = defineEmits<{
  'return-current': [];
}>();
</script>

<template>
  <section
    role="status"
    aria-label="历史只读版本提示"
    class="shrink-0 border-b border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)] px-4 py-2"
  >
    <div
      class="mx-auto flex w-full flex-wrap items-center justify-between gap-2 text-sm"
      style="max-width: var(--reading-max-width)"
    >
      <div class="flex items-center gap-2 text-[var(--text-primary)]">
        <History :size="17" :stroke-width="1.75" class="shrink-0 text-[var(--status-warning)]" />
        <span class="font-medium">历史版本（v{{ versionIndex }}），仅供查看</span>
        <span class="hidden text-[var(--text-secondary)] sm:inline">
          · 可浏览原文、已有高亮与版本详情，不能续问、重试、重新生成或新建分支
        </span>
      </div>
      <Button variant="outline" size="xs" class="text-sm" @click="emit('return-current')">
        <Undo2 :size="15" :stroke-width="1.75" />
        返回当前路径
      </Button>
    </div>
  </section>
</template>
