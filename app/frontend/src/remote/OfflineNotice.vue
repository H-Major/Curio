<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';

defineProps<{ name: string }>();
const visible = ref(false);
const timer = window.setTimeout(() => {
  visible.value = true;
}, 10_000);
onBeforeUnmount(() => window.clearTimeout(timer));
</script>

<template>
  <div
    v-if="visible"
    role="status"
    class="pointer-events-none absolute inset-x-0 bottom-24 z-30 text-center text-sm"
  >
    <span class="rounded-lg bg-[var(--bg-sidebar)] px-3 py-2"
      >{{ name }} 当前离线，上线后将自动重连</span
    >
  </div>
</template>
