<script setup lang="ts">
import { cn } from '@/lib/utils';

interface Props {
  modelValue: number;
  min: number;
  max: number;
  step?: number;
  disabled?: boolean;
  ariaLabel?: string;
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  step: 1,
  disabled: false,
  ariaLabel: '滑块',
  class: '',
});

const emit = defineEmits<{
  'update:modelValue': [value: number];
}>();

function onInput(event: Event) {
  const target = event.target as HTMLInputElement;
  emit('update:modelValue', Number(target.value));
}
</script>

<template>
  <input
    type="range"
    :value="modelValue"
    :min="min"
    :max="max"
    :step="step"
    :disabled="disabled"
    :aria-label="ariaLabel"
    :class="
      cn(
        'h-1.5 w-full cursor-pointer appearance-none rounded-full bg-[var(--bg-subtle)] accent-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50',
        props.class,
      )
    "
    @input="onInput"
  />
</template>
