<script setup lang="ts">
import type { ConnectionLight } from './controller';

defineProps<{ state: ConnectionLight }>();
const colors: Record<ConnectionLight, string> = {
  已连接: 'success',
  连接中: 'warning',
  正在恢复: 'warning',
  等待中转名额: 'warning',
  连接失败: 'danger',
  版本不兼容: 'danger',
  离线: 'muted',
  未连接: 'muted',
};
</script>

<template>
  <span
    role="img"
    :aria-label="state"
    :title="state"
    class="size-[6px] shrink-0 rounded-full"
    :style="{
      backgroundColor:
        colors[state] === 'muted' ? 'var(--text-muted)' : `var(--status-${colors[state]})`,
    }"
  />
</template>
