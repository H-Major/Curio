<script setup lang="ts">
defineProps<{ shape?: 'conversation' | 'image' | 'line' }>();
</script>

<template>
  <span
    aria-hidden="true"
    class="skeleton pointer-events-none"
    :class="shape === 'conversation' ? 'flex flex-col' : 'block'"
  >
    <span v-if="shape === 'image'" class="block h-full rounded-xl" />
    <span v-else-if="shape === 'line'" class="block h-2.5 rounded-full" />
    <template v-else>
      <span v-if="shape === 'conversation'" class="mb-7 ml-auto block h-10 w-2/5 rounded-3xl" />
      <span class="block h-2.5 w-5/6 rounded-full" />
      <span class="mt-3 block h-2.5 w-full rounded-full" />
      <span class="mt-3 block h-2.5 w-3/5 rounded-full" />
      <span v-if="shape === 'conversation'" class="mt-auto block h-14 shrink-0 rounded-full" />
    </template>
  </span>
</template>

<style scoped>
.skeleton > span {
  background: color-mix(in srgb, var(--text-muted) 12%, var(--bg-subtle));
}

@media (prefers-reduced-motion: no-preference) {
  .skeleton {
    animation:
      appear 160ms ease-out,
      breathe 2s ease-in-out 160ms infinite;
  }
}

@keyframes appear {
  from {
    opacity: 0;
  }
}

@keyframes breathe {
  50% {
    opacity: 0.6;
  }
}
</style>
