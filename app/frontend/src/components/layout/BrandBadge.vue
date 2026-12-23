<script setup lang="ts">
defineProps<{ prominent?: boolean }>();
</script>

<template>
  <span
    data-testid="brand-name"
    class="brand-name block min-w-0 truncate font-semibold tracking-tight text-[var(--text-primary)]"
    :class="prominent ? 'text-2xl sm:text-[28px]' : 'text-xl'"
  >
    Curio
  </span>
</template>
