<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { cn } from '@/lib/utils';

const props = defineProps<{ x: number; y: number; class?: string }>();
const emit = defineEmits<{ close: [] }>();
const menu = ref<HTMLElement>();
const trigger = document.activeElement;
function outside(event: Event) {
  if (!menu.value?.contains(event.target as Node)) emit('close');
}
function escape(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.stopImmediatePropagation();
    emit('close');
    if (trigger instanceof HTMLElement && trigger.isConnected)
      trigger.focus({ preventScroll: true });
  }
}
onMounted(() => {
  document.addEventListener('pointerdown', outside, true);
  document.addEventListener('keydown', escape, true);
  const el = menu.value!;
  el.style.left = Math.max(6, Math.min(props.x, innerWidth - el.offsetWidth - 6)) + 'px';
  el.style.top = Math.max(6, Math.min(props.y, innerHeight - el.offsetHeight - 6)) + 'px';
  el.querySelector('button')?.focus({ preventScroll: true });
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside, true);
  document.removeEventListener('keydown', escape, true);
});
</script>
<template>
  <Transition name="curio-popover" appear>
    <div
      ref="menu"
      :class="cn('text-xs', props.class)"
      role="menu"
      class="fixed z-[75] max-h-[90vh] w-48 overflow-auto rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 text-[var(--text-primary)] shadow-[var(--shadow-popover)] [&_button]:flex [&_button]:w-full [&_button]:cursor-pointer [&_button]:items-center [&_button]:gap-2 [&_button]:rounded-[var(--radius-sm)] [&_button]:px-2.5 [&_button]:py-2 [&_button]:transition-colors [&_button:hover]:bg-[var(--bg-subtle)] [&_button:disabled]:cursor-not-allowed [&_button:disabled]:opacity-40"
      @mousedown.stop
      @click.stop="emit('close')"
    >
      <slot />
    </div>
  </Transition>
</template>
