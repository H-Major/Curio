<script setup lang="ts">
import { ref, watch } from 'vue';
import { X } from 'lucide-vue-next';
import { cn } from '@/lib/utils';

interface Props {
  open: boolean;
  inline?: boolean;
  overlayClass?: string;
  closeLabel?: string;
  preventEscape?: boolean;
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
  overlayClass: 'z-40',
  closeLabel: '关闭抽屉',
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
  if (props.preventEscape || event.defaultPrevented || event.isComposing || event.keyCode === 229)
    return;
  const layers = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
  if (layers[layers.length - 1] !== layer.value) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    requestClose();
  }
}

watch(
  [layer, () => props.inline],
  ([el, inline], _, cleanup) => {
    if (!el || inline) return;
    const trigger = document.activeElement;
    const previous = [
      ...document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]'),
    ]
      .filter((item) => item !== el)
      .at(-1);
    if (previous) previous.inert = true;
    el.focus({ preventScroll: true });
    window.addEventListener('keydown', handleKeydown);
    cleanup(() => {
      window.removeEventListener('keydown', handleKeydown);
      if (previous) previous.inert = false;
      if (trigger instanceof HTMLElement && trigger.isConnected)
        trigger.focus({ preventScroll: true });
    });
  },
  { flush: 'post' },
);
</script>

<template>
  <Teleport to="body" :disabled="inline">
    <div
      v-if="open"
      ref="layer"
      :class="
        inline
          ? 'contents'
          : [
              'fixed inset-0 flex outline-none',
              overlayClass,
              side === 'right' ? 'justify-end' : 'justify-start',
              showBackdrop ? '' : 'pointer-events-none',
            ]
      "
      :tabindex="inline ? undefined : -1"
      :role="inline ? undefined : 'dialog'"
      :aria-modal="inline ? undefined : true"
      :aria-label="inline ? undefined : title || '侧边抽屉'"
    >
      <div
        v-if="!inline && showBackdrop"
        class="fixed inset-0 bg-[var(--overlay-backdrop)] transition-opacity duration-150"
        @click="requestClose"
      />
      <aside
        :aria-label="title"
        :class="
          cn(
            'pointer-events-auto relative flex h-full max-w-full shrink-0 flex-col border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)]',
            !inline &&
              'z-10 shadow-[var(--shadow-modal)] pt-[var(--workspace-top-inset)] pb-[env(safe-area-inset-bottom)]',
            side === 'right'
              ? 'border-l rounded-l-[var(--radius-xl)]'
              : 'border-r rounded-r-[var(--radius-xl)]',
            widthClass,
            props.class,
          )
        "
      >
        <div
          v-if="title || $slots.header"
          class="flex shrink-0 items-center justify-between gap-1 border-b border-[var(--border-default)] px-2 py-2"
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
            :aria-label="closeLabel"
            @click="requestClose"
          >
            <X :size="16" :stroke-width="1.75" />
          </button>
        </div>

        <div class="flex min-h-0 flex-1 flex-col overflow-hidden">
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
