<script setup lang="ts">
import { computed } from 'vue';
import type { ConnectionLight } from './controller';
import { taskSignal } from './deviceDirectory';
import type { Activity } from './scope';

const props = defineProps<{
  state?: ConnectionLight;
  activity?: Partial<Activity>;
  taskLabel?: string;
  hideGenerating?: boolean;
}>();
const task = computed(() =>
  !props.state || props.state === '已连接'
    ? taskSignal(props.activity, props.hideGenerating)
    : undefined,
);
const connectionColor = computed(() => {
  if (task.value || !props.state) return undefined;
  if (props.state === '已连接') return 'green';
  return ['连接中', '正在恢复', '等待中转名额'].includes(props.state) ? 'orange' : 'gray';
});
const label = computed(() => (task.value ? props.taskLabel || task.value.label : props.state));
</script>

<template>
  <span
    v-if="label"
    class="device-light shrink-0 rounded-full"
    :class="{
      'connection-light': connectionColor,
      'size-[7px]': task && task.kind !== 'running',
      'bg-[var(--status-warning)]': task?.kind === 'approval',
      'bg-[var(--status-danger)]': task?.kind === 'danger',
      'bg-[#3988f5]': task?.kind === 'unread',
      'sidebar-spinner size-3 text-[var(--text-muted)] motion-safe:animate-spin':
        task?.kind === 'running',
    }"
    role="img"
    :aria-label="label"
    :title="label"
    :data-color="connectionColor"
    :data-status-indicator="task?.kind"
  />
</template>

<style scoped>
.connection-light {
  display: grid;
  place-items: center;
  width: 8px;
  height: 8px;
  color: var(--text-muted);
}
.connection-light::after {
  content: '';
  width: 6px;
  height: 6px;
  background: currentColor;
  border-radius: 50%;
}
.connection-light[data-color='orange'] {
  color: var(--status-orange);
}
.connection-light[data-color='green'] {
  color: var(--status-success);
}
.sidebar-spinner {
  background: conic-gradient(color-mix(in srgb, currentColor 25%, transparent), currentColor);
  mask-image: radial-gradient(closest-side, transparent 65%, black 80% 90%, transparent);
}
</style>
