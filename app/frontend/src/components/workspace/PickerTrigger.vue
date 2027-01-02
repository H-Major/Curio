<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { ChevronDown } from 'lucide-vue-next';

const tr = useDisplayText();

defineOptions({ inheritAttrs: false });
defineProps<{ field?: string; open: boolean; value: string }>();
</script>

<template>
  <span v-if="field" class="mb-1.5 block text-xs font-medium text-[var(--text-secondary)]">
    {{ tr(field) }}
  </span>
  <button
    v-bind="$attrs"
    type="button"
    :aria-expanded="open"
    aria-haspopup="menu"
    class="flex items-center justify-between gap-2 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-50"
    :class="
      field &&
      'h-11 w-full min-w-0 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 text-sm hover:bg-[var(--bg-subtle)]'
    "
  >
    <span class="flex min-w-0 items-center gap-1.5">
      <slot />
      <span class="truncate">{{ value }}</span>
    </span>
    <ChevronDown
      :size="13"
      :stroke-width="1.75"
      class="shrink-0 text-[var(--text-muted)] transition-transform duration-150"
      :class="open && 'rotate-180'"
    />
  </button>
</template>
