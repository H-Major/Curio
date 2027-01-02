<script setup lang="ts">
import { computed, watch } from 'vue';
import {
  AlertTriangle,
  Check,
  ChevronRight,
  CircleSlash,
  Clock,
  FileText,
  Globe,
  Loader2,
  SquareTerminal,
  XCircle,
} from 'lucide-vue-next';
import type {
  ExecutionStatusIcon,
  ExecutionStatusMotion,
  ExecutionStatusTone,
} from '@/engine/executionStatus';

const props = withDefaults(
  defineProps<{
    icon: ExecutionStatusIcon;
    label: string;
    tone?: ExecutionStatusTone;
    motion?: ExecutionStatusMotion;
    live?: boolean;
    meta?: string[];
    expandable?: boolean;
    compact?: boolean;
    expanded?: boolean;
    preview?: string | null;
  }>(),
  {
    tone: 'muted',
    motion: 'none',
    live: false,
    meta: () => [],
    expandable: false,
    expanded: false,
    preview: null,
  },
);

const emit = defineEmits<{
  toggle: [];
}>();

const iconComponent = computed(() => {
  switch (props.icon) {
    case 'spinner':
      return Loader2;
    case 'clock':
      return Clock;
    case 'globe':
      return Globe;
    case 'file':
      return FileText;
    case 'check':
      return Check;
    case 'error':
      return XCircle;
    case 'cancelled':
      return CircleSlash;
    case 'interrupted':
      return AlertTriangle;
    case 'terminal':
      return SquareTerminal;
    default:
      return null;
  }
});

const rowTextClass = computed(() =>
  props.tone === 'secondary' ? 'text-[var(--text-secondary)]' : 'text-[var(--text-muted)]',
);

const toneClass = computed(() => {
  if (props.tone === 'danger') return 'status-tone-danger';
  if (props.tone === 'warning') return 'status-tone-warning';
  return '';
});

const iconBoxClass = computed(() => [
  'grid size-3.5 shrink-0 place-items-center',
  toneClass.value,
  {
    'curio-status-pulse': props.motion === 'pulse',
    'motion-safe:animate-spin': props.motion === 'spin',
  },
]);

// 计时跨位时，新增字符接入当前一轮，已有字符按位置复用。
let waveStart = 0;
watch(
  () => props.motion,
  (motion) => {
    if (motion === 'wave') waveStart = performance.now();
  },
  { immediate: true },
);

const vWavePhase = {
  beforeMount(el: HTMLElement) {
    el.style.setProperty('--elapsed', `${performance.now() - waveStart}ms`);
  },
};

const wave = computed(() => {
  if (props.motion !== 'wave') return null;
  let index = 1; // 圆点占第 0 位，空格只留宽度。
  function letters(text: string) {
    return Array.from(text, (char) => ({ char, index: char === ' ' ? null : index++ }));
  }
  const label = letters(props.label);
  const arrow = props.expandable ? index++ : null;
  const meta = props.meta.map((item) => ({ separator: index++, letters: letters(item) }));
  // 较长的状态行压缩间隔，为每轮末尾保留停顿。
  return { label, arrow, meta, stagger: Math.min(98, 1650 / (index - 1)) };
});
</script>

<template>
  <div
    class="flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 curio-reading-size leading-normal"
    :class="rowTextClass"
    data-execution-status-row
  >
    <component
      :is="expandable ? 'button' : 'div'"
      class="block min-w-0 max-w-full flex-[1_1_10em]"
      :class="
        expandable &&
        '-ml-1.5 cursor-pointer rounded-md px-1.5 text-left transition-colors hover:bg-[var(--bg-subtle)]/60 hover:text-[var(--text-secondary)]'
      "
      :type="expandable ? 'button' : undefined"
      :aria-expanded="expandable ? expanded : undefined"
      @click="expandable && emit('toggle')"
    >
      <span
        class="flex flex-wrap items-center gap-x-1.5 gap-y-0.5"
        :class="{ 'min-h-8': expandable || !compact }"
        :style="wave && { '--stagger': wave.stagger + 'ms' }"
      >
        <span :role="live ? 'status' : undefined" class="inline-flex items-center gap-1.5">
          <span aria-hidden="true" :class="iconBoxClass">
            <span
              v-if="icon === 'dot'"
              class="rounded-full bg-current"
              :class="wave ? 'size-[9px] wave-part' : 'size-1.5'"
            />
            <component
              :is="iconComponent"
              v-else
              :size="14"
              :stroke-width="1.75"
              class="size-3.5"
            />
          </span>
          <span :class="['font-medium', toneClass]">
            <template v-if="wave">
              <span
                v-for="(part, i) in wave.label"
                :key="i"
                class="wave-part"
                :style="{ '--index': part.index ?? undefined }"
                >{{ part.char }}</span
              >
            </template>
            <template v-else>{{ label }}</template>
          </span>
        </span>
        <span
          v-if="expandable"
          aria-hidden="true"
          class="shrink-0"
          :class="{ 'wave-part': wave }"
          :style="wave && { '--index': wave.arrow ?? undefined }"
        >
          <ChevronRight
            :size="14"
            :stroke-width="1.75"
            class="transition-transform duration-150 motion-reduce:transition-none"
            :class="{ 'rotate-90': expanded }"
          />
        </span>
        <span
          v-for="(item, idx) in meta"
          :key="idx"
          class="inline-flex items-center gap-1.5 tabular-nums"
          :class="expandable && rowTextClass"
        >
          <template v-if="wave">
            <span
              v-wave-phase
              aria-hidden="true"
              class="wave-part"
              :style="{ '--index': wave.meta[idx].separator }"
              >·</span
            >
            <span class="whitespace-pre">
              <span
                v-for="(part, i) in wave.meta[idx].letters"
                :key="part.index === null ? `space-${i}` : i"
                v-wave-phase
                :class="{ 'wave-part': part.index !== null }"
                :style="{ '--index': part.index ?? undefined }"
                >{{ part.char }}</span
              >
            </span>
          </template>
          <template v-else>
            <span aria-hidden="true">·</span>
            <span>{{ item }}</span>
          </template>
        </span>
      </span>
      <span
        v-if="expandable && preview && !expanded"
        data-status-preview
        class="block truncate pb-1 pl-5 text-[var(--text-muted)]"
        :title="preview"
      >
        {{ preview }}
      </span>
    </component>

    <div v-if="$slots.trailing" class="max-w-full shrink-0">
      <slot name="trailing" />
    </div>
  </div>
</template>

<style scoped>
@media (prefers-reduced-motion: no-preference) {
  .wave-part {
    display: inline-block;
    animation: thinking-hop 2.5s ease-in-out infinite;
    animation-delay: calc(var(--index, 0) * var(--stagger) - var(--elapsed, 0ms));
  }
}

@keyframes thinking-hop {
  0%,
  19%,
  100% {
    transform: translateY(0);
  }
  9.5% {
    transform: translateY(-0.21em);
  }
}

.status-tone-danger {
  color: color-mix(in srgb, var(--status-danger) 78%, var(--text-muted));
}

.status-tone-warning {
  color: color-mix(in srgb, var(--status-warning) 78%, var(--text-muted));
}
</style>
