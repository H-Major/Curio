<script setup lang="ts">
import { ref } from 'vue';
import { cn } from '@/lib/utils';

interface Props {
  modelValue?: string;
  placeholder?: string;
  rows?: number;
  disabled?: boolean;
  readonly?: boolean;
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  modelValue: '',
  placeholder: '',
  rows: 3,
  disabled: false,
  readonly: false,
  class: '',
});

const emit = defineEmits<{
  'update:modelValue': [value: string];
  keydown: [event: KeyboardEvent];
}>();

const elRef = ref<HTMLTextAreaElement | null>(null);

function onInput(event: Event) {
  const target = event.target as HTMLTextAreaElement;
  emit('update:modelValue', target.value);
}

defineExpose({
  focus: () => elRef.value?.focus(),
  el: elRef,
});
</script>

<template>
  <textarea
    ref="elRef"
    :value="modelValue"
    :placeholder="placeholder"
    :rows="rows"
    :disabled="disabled"
    :readonly="readonly"
    :class="
      cn(
        'curio-input flex w-full px-3 py-2 text-sm resize-none',
        props.class,
      )
    "
    @input="onInput"
    @keydown="emit('keydown', $event)"
  />
</template>
