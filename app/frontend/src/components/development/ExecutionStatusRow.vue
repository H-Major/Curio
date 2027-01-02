<script setup lang="ts">
import { computed } from 'vue';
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

const labelClass = computed(() => ['font-medium', toneClass.value]);
</script>

<template>
  <div
    class="flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1.5 curio-reading-size leading-normal"
    :class="rowTextClass"
    data-execution-status-row
  >
    <button
      v-if="expandable"
      type="button"
      class="-ml-1.5 block min-w-0 max-w-full flex-[1_1_10em] cursor-pointer rounded-md px-1.5 text-left transition-colors hover:bg-[var(--bg-subtle)]/60 hover:text-[var(--text-secondary)]"
      :aria-expanded="expanded"
      @click="emit('toggle')"
    >
      <span class="flex min-h-8 flex-wrap items-center gap-x-1.5 gap-y-0.5">
        <span :role="live ? 'status' : undefined" class="inline-flex items-center gap-1.5">
          <span aria-hidden="true" :class="iconBoxClass">
            <span v-if="icon === 'dot'" class="size-1.5 rounded-full bg-current" />
            <component
              :is="iconComponent"
              v-else
              :size="14"
              :stroke-width="1.75"
              class="size-3.5"
            />
          </span>
          <span :class="labelClass">{{ label }}</span>
        </span>
        <ChevronRight
          :size="14"
          :stroke-width="1.75"
          aria-hidden="true"
          class="shrink-0 transition-transform duration-150 motion-reduce:transition-none"
          :class="{ 'rotate-90': expanded }"
        />
        <span
          v-for="(item, idx) in meta"
          :key="idx"
          class="inline-flex items-center gap-1.5 tabular-nums"
          :class="rowTextClass"
        >
          <span aria-hidden="true">·</span>
          <span>{{ item }}</span>
        </span>
      </span>
      <span
        v-if="preview && !expanded"
        data-status-preview
        class="block truncate pb-1 pl-5 text-[var(--text-muted)]"
        :title="preview"
      >
        {{ preview }}
      </span>
    </button>

    <div
      v-else
      class="flex min-w-0 max-w-full flex-[1_1_10em] flex-wrap items-center gap-x-1.5 gap-y-0.5"
      :class="{ 'min-h-8': !compact }"
    >
      <span :role="live ? 'status' : undefined" class="inline-flex items-center gap-1.5">
        <span aria-hidden="true" :class="iconBoxClass">
          <span v-if="icon === 'dot'" class="size-1.5 rounded-full bg-current" />
          <component :is="iconComponent" v-else :size="14" :stroke-width="1.75" class="size-3.5" />
        </span>
        <span :class="labelClass">{{ label }}</span>
      </span>
      <span
        v-for="(item, idx) in meta"
        :key="idx"
        class="inline-flex items-center gap-1.5 tabular-nums"
      >
        <span aria-hidden="true">·</span>
        <span>{{ item }}</span>
      </span>
    </div>

    <div v-if="$slots.trailing" class="max-w-full shrink-0">
      <slot name="trailing" />
    </div>
  </div>
</template>

<style scoped>
.status-tone-danger {
  color: color-mix(in srgb, var(--status-danger) 78%, var(--text-muted));
}

.status-tone-warning {
  color: color-mix(in srgb, var(--status-warning) 78%, var(--text-muted));
}
</style>
