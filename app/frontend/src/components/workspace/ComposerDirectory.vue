<script setup lang="ts">
import { FolderCode } from 'lucide-vue-next';
import { useRightSidebar } from '@/composables/useRightSidebar';

defineProps<{ disabled?: boolean }>();
const sidebar = useRightSidebar();
</script>

<template>
  <button
    v-if="sidebar?.project.value?.development"
    type="button"
    title="打开开发工具"
    :disabled="disabled"
    class="pointer-events-auto flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-xs text-[var(--text-secondary)] enabled:hover:bg-[var(--bg-subtle)]"
    @click="sidebar.show('files')"
  >
    <FolderCode :size="15" class="shrink-0" />
    <span dir="rtl" class="truncate text-left">
      <bdi dir="ltr">{{ sidebar.project.value.development.path }}</bdi>
    </span>
  </button>
</template>
