<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { Settings } from 'lucide-vue-next';

const tr = useDisplayText();

defineProps<{ mobile: boolean }>();
const emit = defineEmits<{ 'open-settings': [] }>();
</script>

<template>
  <button
    type="button"
    class="sidebar-settings flex flex-1 cursor-pointer items-center gap-2 rounded-full font-medium text-[var(--sidebar-node-text)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] active:bg-[var(--accent-primary-soft)]"
    :class="mobile ? 'h-11 pr-1.5 pl-3.5 text-base' : 'h-9 px-[var(--row-pad,6px)] text-sm'"
    @click="emit('open-settings')"
  >
    <Settings :size="18" :stroke-width="1.7" aria-hidden="true" class="shrink-0" />
    <span :class="{ 'sr-only': mobile }">{{ tr('设置') }}</span>
  </button>
</template>
