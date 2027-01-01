<script setup lang="ts">
import { computed } from 'vue';
import type { ConnectionLight } from './controller';
import { taskSignal } from './deviceDirectory';
import type { Activity } from './scope';

const props = defineProps<{ state?: ConnectionLight; activity?: Partial<Activity> }>();
const signal = computed<{ label: string; color: string; task?: boolean } | undefined>(() => {
  const a = props.activity;
  if (props.state && props.state !== '已连接')
    return {
      label: props.state,
      color: ['连接中', '正在恢复', '等待中转名额'].includes(props.state) ? 'orange' : 'gray',
    };
  const task = taskSignal(a);
  if (task) return task;
  if (props.state) return { label: '已连接', color: 'green' };
});
</script>
<template>
  <span
    v-if="signal"
    class="device-light"
    role="img"
    :aria-label="signal.label"
    :title="signal.label"
    :data-color="signal.color"
    :data-task="signal.task || undefined"
  />
</template>
<style scoped>
.device-light {
  display: grid;
  place-items: center;
  width: 8px;
  height: 8px;
  flex: none;
  color: var(--text-muted);
}
.device-light::after {
  content: '';
  width: 6px;
  height: 6px;
  background: currentColor;
  border-radius: 50%;
}
.device-light[data-color='orange'] {
  color: var(--status-orange);
}
.device-light[data-color='green'] {
  color: var(--status-success);
}
.device-light[data-color='red'] {
  color: var(--status-danger);
}
.device-light[data-color='blue'] {
  color: #3988f5;
}
.device-light[data-task]::after {
  width: 8px;
  height: 8px;
}
@media (prefers-reduced-motion: no-preference) {
  .device-light[data-task]::after {
    animation: device-breathe 1.9s ease-in-out infinite;
  }
}
@keyframes device-breathe {
  50% {
    opacity: 0.42;
  }
}
</style>
