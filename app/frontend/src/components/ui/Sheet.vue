<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { X } from 'lucide-vue-next';
import { cn } from '@/lib/utils';

interface Props {
  open: boolean;
  side?: 'left' | 'right';
  title?: string;
  description?: string;
  preventClose?: boolean;
  showBackdrop?: boolean;
  widthClass?: string;
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  side: 'right',
  title: '',
  description: '',
  preventClose: false,
  showBackdrop: true,
  widthClass: 'w-full sm:w-[420px]',
  class: '',
});

const emit = defineEmits<{
  'update:open': [value: boolean];
  close: [];
}>();

function requestClose() {
  if (props.preventClose) return;
  emit('update:open', false);
  emit('close');
}

const layer = ref<HTMLElement>();
function handleKeydown(event: KeyboardEvent) {
  if (!props.open || event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  const layers = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
  if (layers[layers.length - 1] !== layer.value) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    requestClose();
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown);
});
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      ref="layer"
      class="fixed inset-0 z-40 flex"
      :class="[side === 'right' ? 'justify-end' : 'justify-start', showBackdrop ? '' : 'pointer-events-none']"
      role="dialog"
      aria-modal="true"
      :aria-label="title || '侧边抽屉'"
    >
      <div
        v-if="showBackdrop"
        class="fixed inset-0 bg-[var(--overlay-backdrop)] transition-opacity duration-150"
        @click="requestClose"
      />
      <aside
        :class="
          cn(
            'pointer-events-auto relative z-10 flex h-full max-w-full flex-col border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)]',
            side === 'right' ? 'border-l rounded-l-[var(--radius-xl)]' : 'border-r rounded-r-[var(--radius-xl)]',
            widthClass,
            props.class,
          )
        "
      >
        <div
          v-if="title || $slots.header"
          class="flex items-start justify-between gap-2 border-b border-[var(--border-default)] px-4 py-3.5"
        >
          <slot name="header">
            <div class="min-w-0">
              <h2 class="text-sm font-semibold text-[var(--text-primary)]">{{ title }}</h2>
              <p v-if="description" class="mt-0.5 text-xs text-[var(--text-secondary)]">
                {{ description }}
              </p>
            </div>
          </slot>
          <button
            v-if="!preventClose"
            type="button"
            class="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            aria-label="关闭抽屉"
            @click="requestClose"
          >
            <X :size="16" :stroke-width="1.75" />
          </button>
        </div>

        <div class="flex-1 overflow-y-auto px-4 py-3.5">
          <slot />
        </div>

        <div
          v-if="$slots.footer"
          class="border-t border-[var(--border-default)] bg-[var(--bg-canvas)]/50 px-4 py-3"
        >
          <slot name="footer" />
        </div>
      </aside>
    </div>
  </Teleport>
</template>
