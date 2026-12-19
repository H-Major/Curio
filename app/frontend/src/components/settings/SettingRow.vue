<script setup lang="ts">
defineProps<{ label: string; description?: string; wide?: boolean }>();
</script>

<template>
  <div class="setting-row flex items-center justify-between gap-4 py-4" :class="{ wide }">
    <div class="min-w-0 space-y-1">
      <h3 class="text-sm font-medium">{{ label }}</h3>
      <slot name="value" />
      <p v-if="description" class="text-xs leading-relaxed text-[var(--text-secondary)]">
        {{ description }}
      </p>
    </div>
    <div class="max-w-full shrink-0 space-y-2.5">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.wide > :last-child {
  width: 420px;
}
@container (width < 580px) {
  .setting-row {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }
  .wide > :last-child {
    width: 100%;
  }
}
</style>
