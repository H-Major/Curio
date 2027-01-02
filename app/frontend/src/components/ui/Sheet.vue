<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { computed, nextTick, ref, watch } from 'vue';
import { X } from 'lucide-vue-next';
import { useSidebarSwipe } from '@/composables/useSidebarSwipe';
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
  swipeToClose?: boolean;
  openingProgress?: number | null;
  width?: string;
  headerClass?: string;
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
  headerClass: '',
  class: '',
});

const emit = defineEmits<{
  'update:open': [value: boolean];
  close: [];
  'after-leave': [];
}>();

function requestClose() {
  if (props.preventClose) return;
  emit('update:open', false);
  emit('close');
}

const layer = ref<HTMLElement>();
const panel = ref<HTMLElement>();
const moving = ref(false);
const { progress, start, composition, cancel } = useSidebarSwipe(
  () =>
    !!props.swipeToClose &&
    props.open &&
    !props.inline &&
    !props.preventClose &&
    !props.preventEscape,
  () => props.open,
  () => window.innerWidth,
  requestClose,
  layer,
  props.side,
);
watch(() => props.width, cancel, { flush: 'sync' });
const reveal = computed(() => progress.value ?? props.openingProgress);
const revealed = computed(() => props.open || reveal.value != null);
// 预览只显示面板外框，完成打开后才挂载需要读取数据的内容。
const showContent = computed<boolean>((previous) => props.open || (!!previous && moving.value));

// 仅在开合时过渡，切换会话或跨越布局断点时直接使用目标布局。
watch(
  [revealed, () => props.inline],
  async ([, inline], [, wasInline], cleanup) => {
    if (inline !== wasInline) return;
    moving.value = true;
    let current = true;
    cleanup(() => {
      current = false;
      moving.value = false;
    });
    await nextTick();
    const animations = panel.value?.getAnimations?.() ?? [];
    await Promise.allSettled(animations.map((animation) => animation.finished));
    if (current) {
      moving.value = false;
      if (!props.open) emit('after-leave');
    }
  },
);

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
  [layer, () => props.inline, () => props.open],
  ([el, inline, open], _, cleanup) => {
    if (!el || inline || !open) return;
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
  <Teleport :to="machineLayer" :disabled="inline">
    <div
      v-if="revealed || moving"
      ref="layer"
      :inert="!open || undefined"
      :data-motion="moving ? (revealed ? 'enter' : 'leave') : undefined"
      :data-side="side"
      :style="{ '--reveal': reveal ?? undefined }"
      :class="
        inline
          ? 'contents'
          : [
              'fixed inset-0 flex outline-none',
              { swipeable: swipeToClose, dragging: reveal != null },
              overlayClass,
              side === 'right' ? 'justify-end' : 'justify-start',
              showBackdrop ? '' : 'pointer-events-none',
            ]
      "
      :tabindex="inline ? undefined : -1"
      :role="inline || !open ? undefined : 'dialog'"
      :aria-modal="inline || !open ? undefined : true"
      :aria-label="inline ? undefined : title || '侧边抽屉'"
      @touchstart.capture.passive="start"
      @compositionstart.capture="composition"
      @compositionend.capture="composition"
    >
      <div
        v-if="!inline && showBackdrop"
        class="sheet-backdrop fixed inset-0 bg-[var(--overlay-backdrop)]"
        @click="requestClose"
      />
      <aside
        ref="panel"
        :style="{ '--sheet-width': width }"
        :aria-label="title"
        :class="
          cn(
            'pointer-events-auto relative flex h-full max-w-full shrink-0 flex-col border-[var(--border-default)] bg-[var(--bg-surface)] text-[var(--text-primary)]',
            !inline &&
              'z-10 shadow-[var(--shadow-modal)] pt-[var(--caption-inset,var(--workspace-top-inset))] pb-[env(safe-area-inset-bottom)]',
            side === 'right'
              ? 'border-l rounded-l-[var(--radius-xl)]'
              : 'border-r rounded-r-[var(--radius-xl)]',
            'w-[var(--sheet-width)] [--sheet-width:100%] sm:[--sheet-width:420px]',
            props.class,
          )
        "
      >
        <div
          v-if="title || $slots.header"
          :class="cn(
            'flex shrink-0 items-center justify-between gap-1 border-b border-[var(--border-default)] px-2 py-2',
            headerClass,
          )"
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
            class="inline-flex size-7 shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] mobile:size-9"
            :aria-label="closeLabel"
            @click="requestClose"
          >
            <X :size="16" class="mobile:size-5" :stroke-width="1.75" />
          </button>
        </div>

        <div v-if="showContent" class="flex min-h-0 flex-1 flex-col overflow-hidden">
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

<style scoped>
[data-side='right'] {
  --slide: 100%;
}

[data-side='left'] {
  --slide: -100%;
}

.swipeable {
  touch-action: pan-y pinch-zoom;
}

.dragging > aside {
  transform: translateX(calc((1 - var(--reveal)) * var(--slide)));
}

.dragging > .sheet-backdrop {
  opacity: var(--reveal);
}

@media (prefers-reduced-motion: no-preference) {
  [data-side] {
    --duration: 180ms;
  }

  [data-motion='leave'] {
    --duration: 150ms;
  }

  /* 并排时用负边距同步让出空间，面板自身保持原宽。 */
  [data-motion].contents > aside {
    transition: margin-right var(--duration) var(--ease-standard);
  }

  /* 拖动时直接跟手，松手后从当前位置完成关闭或回弹。 */
  [data-side]:not(.contents, .dragging) > aside {
    transition: transform var(--duration) var(--ease-standard);
  }

  [data-side]:not(.dragging) > .sheet-backdrop {
    transition: opacity var(--duration) var(--ease-standard);
  }

  [data-motion='leave'].contents > aside {
    margin-right: calc(-1 * var(--sheet-width));
  }

  [data-motion='leave']:not(.contents) > aside {
    transform: translateX(var(--slide));
  }

  [data-motion='leave'] > .sheet-backdrop {
    opacity: 0;
  }

  @starting-style {
    [data-motion='enter'].contents > aside {
      margin-right: calc(-1 * var(--sheet-width));
    }

    [data-motion='enter']:not(.contents) > aside {
      transform: translateX(var(--slide));
    }

    [data-motion='enter'] > .sheet-backdrop {
      opacity: 0;
    }
  }
}
</style>
