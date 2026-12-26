<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { cn } from '@/lib/utils';

interface Props {
  align?: 'left' | 'right';
  side?: 'bottom' | 'top';
  disabled?: boolean;
  class?: string;
  wrapperClass?: string;
}

const props = withDefaults(defineProps<Props>(), {
  align: 'left',
  side: 'bottom',
  disabled: false,
  class: '',
  wrapperClass: '',
});

const open = ref(false);
const rootRef = ref<HTMLElement | null>(null);
const emit = defineEmits<{ opening: [] }>();

function toggle() {
  if (props.disabled) return;
  if (!open.value) emit('opening');
  open.value = !open.value;
}

function close() {
  open.value = false;
}

watch(
  () => props.disabled,
  (disabled) => {
    if (disabled) {
      open.value = false;
    }
  },
);

function onClickOutside(event: MouseEvent) {
  if (!open.value) return;
  if (rootRef.value && !rootRef.value.contains(event.target as Node)) {
    open.value = false;
  }
}

function onKeydown(event: KeyboardEvent) {
  if (open.value && event.key === 'Escape') {
    event.stopPropagation();
    open.value = false;
  }
}

onMounted(() => {
  document.addEventListener('mousedown', onClickOutside);
  document.addEventListener('keydown', onKeydown);
});

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onClickOutside);
  document.removeEventListener('keydown', onKeydown);
});

defineExpose({ open, close, toggle });
</script>

<template>
  <div ref="rootRef" :class="cn('relative inline-block', props.wrapperClass)">
    <div class="w-full min-w-0" @click="toggle">
      <slot name="trigger" :open="open" />
    </div>
    <Transition name="curio-popover">
      <div
        v-if="open"
        role="menu"
        :class="
          cn(
            'absolute z-50 min-w-[168px] rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 text-sm text-[var(--text-primary)] shadow-[var(--shadow-popover)]',
            align === 'right' ? 'right-0' : 'left-0',
            side === 'top' ? 'bottom-full mb-1.5' : 'top-full mt-1.5',
            props.class,
          )
        "
      >
        <slot :close="close" />
      </div>
    </Transition>
  </div>
</template>
