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
    class="view-mode-toggle inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-full bg-[var(--bg-subtle)] p-0.5 transition-colors hover:bg-[var(--border-default)]"
  >
    <span
      v-for="(icon, i) in icons"
      :key="i"
      :data-testid="testIds?.[i]"
      aria-hidden="true"
      class="inline-flex size-8 items-center justify-center rounded-full transition-colors"
      :class="
        rightActive === (i === 1)
          ? 'bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)] shadow-sm'
          : 'text-[var(--text-secondary)]'
      "
    >
      <component :is="icon" :size="16" :stroke-width="1.75" />
    </span>
  </button>
</template>
