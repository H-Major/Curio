<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { onBeforeUnmount, onMounted, watch, ref } from 'vue';
import { X } from 'lucide-vue-next';
import { cn } from '@/lib/utils';

interface Props {
  open: boolean;
  title?: string;
  description?: string;
  preventClose?: boolean;
  maxWidthClass?: string;
  bodyClass?: string;
  anchor?: { x: number; y: number };
  class?: string;
}

const props = withDefaults(defineProps<Props>(), {
  title: '',
  description: '',
  preventClose: false,
  maxWidthClass: 'max-w-lg',
  bodyClass: '',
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
// 传送到 body 的二次确认框接管下层的焦点，关闭后还给原控件。
watch(
  layer,
  (current, _, cleanup) => {
    if (!current) return;
    const layers = [
      ...document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]'),
    ];
    const previous = layers[layers.indexOf(current) - 1];
    if (!previous || previous.contains(current)) return;
    const trigger = document.activeElement;
    previous.inert = true;
    current.focus({ preventScroll: true });
    cleanup(() => {
      previous.inert = false;
      if (trigger instanceof HTMLElement && previous.contains(trigger)) {
        trigger.focus({ preventScroll: true });
      }
    });
  },
  { flush: 'post' },
);

function handleKeydown(event: KeyboardEvent) {
  if (!props.open || event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
  const layers = document.querySelectorAll('[role="dialog"][aria-modal="true"]');
  if (layers[layers.length - 1] !== layer.value) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    requestClose();
  }
}

watch(
  () => props.open,
  (isOpen) => {
    if (typeof document === 'undefined') return;
    if (isOpen) {
      document.body.style.overflow = 'hidden';
    } else {
      document.body.style.overflow = '';
    }
  },
);

onMounted(() => {
  window.addEventListener('keydown', handleKeydown);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown);
  if (typeof document !== 'undefined') {
    document.body.style.overflow = '';
  }
});
</script>

<template>
  <Teleport :to="machineLayer">
    <Transition name="curio-modal">
      <div
        v-if="open"
        ref="layer"
        tabindex="-1"
        class="fixed inset-0 z-[80] flex items-center justify-center p-4"
        role="dialog"
        aria-modal="true"
        :aria-label="title || '对话框'"
      >
        <div
          class="fixed inset-0 bg-[var(--overlay-backdrop)]"
          @click="requestClose"
        />
        <div
          :style="anchor && { '--anchor-x': anchor.x + 'px', '--anchor-y': anchor.y + 'px' }"
          :class="
            cn(
              'curio-modal-panel relative z-10 flex max-h-[90vh] w-full flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-[var(--shadow-modal)]',
              anchor && 'curio-modal-anchored',
              maxWidthClass,
              props.class,
            )
          "
        >
          <div
            v-if="title || $slots.header"
            class="flex items-start justify-between gap-3 border-b border-[var(--border-default)] px-5 py-4"
          >
            <slot name="header">
              <div class="min-w-0">
                <h2 class="text-base font-semibold text-[var(--text-primary)]">{{ title }}</h2>
                <p v-if="description" class="mt-0.5 text-xs text-[var(--text-secondary)]">
                  {{ description }}
                </p>
              </div>
            </slot>
            <button
              v-if="!preventClose"
              type="button"
              class="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
              aria-label="关闭弹窗"
              @click="requestClose"
            >
              <X :size="16" :stroke-width="1.75" />
            </button>
          </div>

          <div :class="cn('flex-1 overflow-y-auto px-5 py-4', bodyClass)">
            <slot />
          </div>

          <div
            v-if="$slots.footer"
            class="flex items-center justify-end gap-2 border-t border-[var(--border-default)] bg-[var(--bg-canvas)]/50 px-5 py-3"
          >
            <slot name="footer" />
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
