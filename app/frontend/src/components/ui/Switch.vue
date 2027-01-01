<script setup lang="ts">
import { cn } from '@/lib/utils';

interface Props {
  modelValue: boolean;
  disabled?: boolean;
  ariaLabel?: string;
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  disabled: false,
  ariaLabel: '切换开关',
  class: '',
});

const emit = defineEmits<{
  'update:modelValue': [value: boolean];
}>();

function toggle() {
  if (props.disabled) return;
  emit('update:modelValue', !props.modelValue);
}
</script>

<template>
  <button
    type="button"
    role="switch"
    :aria-checked="modelValue"
    :aria-label="ariaLabel"
    :disabled="disabled"
    :class="
      cn(
        'relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border border-transparent transition-colors duration-150 ease-[var(--ease-standard)] disabled:cursor-not-allowed disabled:opacity-45',
        modelValue ? 'bg-[var(--control-primary)] ring-1 ring-inset ring-[var(--control-outline)]' : 'bg-[var(--border-default)]',
        props.class,
      )
    "
    @click="toggle"
  >
    <span
      :class="
        cn(
          'pointer-events-none block h-4 w-4 rounded-full shadow-xs transition-[transform,background-color] duration-150 ease-[var(--ease-standard)]',
          modelValue
            ? 'translate-x-4 bg-[var(--switch-thumb)]'
            : 'translate-x-0.5 bg-[var(--switch-thumb)]',
        )
      "
    />
  </button>
</template>
