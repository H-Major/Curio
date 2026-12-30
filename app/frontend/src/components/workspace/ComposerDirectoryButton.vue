<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed } from 'vue';
import { FolderCode } from 'lucide-vue-next';

const tr = useDisplayText();

const props = defineProps<{ projectTitle: string; path: string; disabled?: boolean }>();
const directoryName = computed(() => props.path.split(/[\\/]/).filter(Boolean).at(-1) ?? '/');
</script>

<template>
  <button
    type="button"
    :title="tr('打开开发工具')"
    :disabled="disabled"
    class="pointer-events-auto flex max-w-full items-center gap-1.5 rounded-md px-2 py-1 text-xs text-[var(--text-secondary)] enabled:hover:bg-[var(--bg-subtle)]"
  >
    <FolderCode :size="15" class="shrink-0" aria-hidden="true" />
    <span class="flex min-w-0 items-center">
      <bdi class="truncate">{{ projectTitle }}</bdi>·<bdi class="truncate text-[var(--text-muted)]">{{ directoryName }}</bdi>
    </span>
  </button>
</template>
