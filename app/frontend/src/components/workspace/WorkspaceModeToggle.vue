<script setup lang="ts">
import type { Component } from 'vue';

defineProps<{
  icons: [Component, Component];
  rightActive: boolean;
  testIds?: [string, string];
}>();
</script>

<template>
  <button
    type="button"
    class="view-mode-toggle relative isolate inline-flex h-9 shrink-0 cursor-pointer items-center rounded-[var(--radius-md)] px-[3px]"
    :class="{ 'is-right': rightActive }"
  >
    <span
      v-for="(icon, i) in icons"
      :key="i"
      :data-testid="testIds?.[i]"
      aria-hidden="true"
      class="segment grid place-items-center transition-colors"
      :class="{ selected: rightActive === (i === 1) }"
    >
      <component :is="icon" :size="16" :stroke-width="1.75" />
    </span>
  </button>
</template>

<style scoped>
.view-mode-toggle {
  --segment-width: 30px;
}

/* 视觉轨道略低于 36px 的点击区域。 */
.view-mode-toggle::before,
.view-mode-toggle::after {
  content: '';
  position: absolute;
  z-index: -1;
}

.view-mode-toggle::before {
  inset: 2px 0;
  border-radius: var(--radius-md);
  background: var(--bg-subtle);
}

.view-mode-toggle::after {
  inset: 5px auto 5px 3px;
  width: var(--segment-width);
  border-radius: 7px;
  background: color-mix(in srgb, var(--bg-surface) 89%, white);
  box-shadow:
    0 0 0 1px rgb(0 0 0 / 4%),
    0 1px 3px rgb(0 0 0 / 12%);
  transition: transform var(--duration-fast) var(--ease-standard);
}

.view-mode-toggle.is-right::after {
  transform: translateX(100%);
}

.segment {
  width: var(--segment-width);
  color: var(--text-muted);
}

.view-mode-toggle:hover .segment {
  color: var(--text-secondary);
}

.view-mode-toggle .segment.selected {
  color: var(--text-primary);
}

.selected :deep(svg) {
  stroke-width: 2;
}

@media (forced-colors: active) {
  .view-mode-toggle::after {
    outline: 1px solid Highlight;
  }
}
</style>
