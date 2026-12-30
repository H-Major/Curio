<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { GitBranchPlus } from 'lucide-vue-next';
import type { ViewportRect } from '@/lib/floatingPosition';

const props = defineProps<{ rect: ViewportRect }>();
const emit = defineEmits<{ create: []; close: [restoreFocus?: boolean] }>();
const menu = ref<HTMLElement>();

function outside(event: Event) {
  if (!menu.value?.contains(event.target as Node)) emit('close');
}

function dismiss() {
  emit('close');
}

onMounted(() => {
  const el = menu.value!;
  const { left, top } = props.rect;
  el.style.left = Math.max(6, Math.min(left, innerWidth - el.offsetWidth - 6)) + 'px';
  el.style.top = Math.max(6, Math.min(top, innerHeight - el.offsetHeight - 6)) + 'px';
  el.querySelector('button')?.focus({ preventScroll: true });
  document.addEventListener('pointerdown', outside, true);
  document.addEventListener('focusin', outside, true);
  document.addEventListener('scroll', outside, true);
  window.addEventListener('resize', dismiss);
  window.addEventListener('blur', dismiss);
});
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', outside, true);
  document.removeEventListener('focusin', outside, true);
  document.removeEventListener('scroll', outside, true);
  window.removeEventListener('resize', dismiss);
  window.removeEventListener('blur', dismiss);
});
</script>

<template>
  <Teleport :to="machineLayer">
    <Transition name="curio-popover" appear>
      <div
        ref="menu"
        role="menu"
        aria-label="回答操作"
        class="fixed z-[75] w-36 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-1 text-xs text-[var(--text-primary)] shadow-[var(--shadow-popover)]"
        @keydown.esc.prevent.stop="emit('close', true)"
        @contextmenu.prevent
      >
        <button
          role="menuitem"
          type="button"
          class="flex w-full cursor-pointer items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-2 transition-colors hover:bg-[var(--bg-subtle)] focus-visible:bg-[var(--accent-primary-soft)] focus-visible:outline-none"
          @click="emit('create')"
        >
          <GitBranchPlus :size="15" :stroke-width="1.75" class="text-[var(--accent-primary)]" />
          新建分支
        </button>
      </div>
    </Transition>
  </Teleport>
</template>
