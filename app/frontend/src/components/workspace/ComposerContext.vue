<script setup lang="ts">
import { Monitor } from 'lucide-vue-next';

defineProps<{ deviceName?: string }>();
</script>

<template>
  <div
    class="flex min-w-0 flex-wrap-reverse items-center gap-x-2 gap-y-1 px-[var(--composer-radius)] text-xs text-[var(--text-secondary)]"
  >
    <slot />
    <span
      v-if="deviceName"
      class="ml-auto flex min-w-0 max-w-full items-center gap-1"
      :title="deviceName"
    >
      <Monitor :size="14" class="shrink-0" aria-hidden="true" />
      <bdi class="truncate">{{ deviceName }}</bdi>
    </span>
  </div>
</template>
