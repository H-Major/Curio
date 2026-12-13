<script setup lang="ts">
import { ref } from 'vue';
import { cn } from '@/lib/utils';

interface Props {
  text: string;
  position?: 'top' | 'bottom' | 'right';
  disabled?: boolean;
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  position: 'top',
  disabled: false,
  class: '',
});

const visible = ref(false);
</script>

<template>
  <span
    :class="cn('relative inline-flex max-w-full', props.class)"
    @mouseenter="visible = true"
    @mouseleave="visible = false"
    @focusin="visible = true"
    @focusout="visible = false"
  >
    <slot />
    <span
      v-if="visible && !disabled && text"
      role="tooltip"
      :class="
        cn(
          'pointer-events-none absolute z-50 max-w-[280px] rounded-[var(--radius-sm)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-xs leading-snug text-[var(--text-primary)] shadow-[var(--shadow-popover)] whitespace-normal break-words',
          position === 'top' && 'bottom-full left-1/2 mb-1.5 -translate-x-1/2',
          position === 'bottom' && 'top-full left-1/2 mt-1.5 -translate-x-1/2',
          position === 'right' && 'left-full top-1/2 ml-2 -translate-y-1/2',
        )
      "
    >
      {{ text }}
    </span>
  </span>
</template>
