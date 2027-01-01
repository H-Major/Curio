<script setup lang="ts">
import { Check } from 'lucide-vue-next';

defineProps<{ label: string; checked: boolean; disabled: boolean }>();
const emit = defineEmits<{ toggle: [] }>();
</script>

<template>
  <span class="relative grid size-5 shrink-0 place-items-center">
    <input
      type="checkbox"
      :aria-label="label"
      class="peer absolute inset-0 size-full cursor-pointer appearance-none rounded-full border border-[var(--border-strong)] transition-colors checked:border-transparent checked:bg-[var(--control-selected)] hover:border-[var(--text-muted)] checked:hover:bg-[var(--control-selected-hover)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--text-primary)]"
      :checked="checked"
      :disabled="disabled"
      @change="emit('toggle')"
    />
    <Check
      :size="13"
      :stroke-width="2.4"
      aria-hidden="true"
      class="pointer-events-none relative invisible text-[var(--text-primary)] peer-checked:visible"
    />
  </span>
</template>
