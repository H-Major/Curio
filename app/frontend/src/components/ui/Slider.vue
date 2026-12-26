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
        'curio-slider h-1.5 w-full cursor-pointer appearance-none rounded-full bg-[var(--bg-subtle)] accent-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-50',
        props.class,
      )
    "
    @input="onInput"
  />
</template>

<style scoped>
.curio-slider::-webkit-slider-thumb {
  appearance: none;
  width: 16px;
  height: 16px;
  border-radius: 999px;
  background: var(--accent-primary);
  border: 2px solid var(--bg-canvas);
  box-shadow: var(--shadow-bubble);
  cursor: pointer;
  transition: transform var(--duration-fast) var(--ease-standard);
}

.curio-slider:hover:not(:disabled)::-webkit-slider-thumb {
  transform: scale(1.08);
}

.curio-slider:active:not(:disabled)::-webkit-slider-thumb {
  transform: scale(0.96);
}

.curio-slider::-moz-range-thumb {
  width: 16px;
  height: 16px;
  border-radius: 999px;
  background: var(--accent-primary);
  border: 2px solid var(--bg-canvas);
  box-shadow: var(--shadow-bubble);
  cursor: pointer;
  transition: transform var(--duration-fast) var(--ease-standard);
}

.curio-slider:hover:not(:disabled)::-moz-range-thumb {
  transform: scale(1.08);
}

.curio-slider:active:not(:disabled)::-moz-range-thumb {
  transform: scale(0.96);
}
</style>
