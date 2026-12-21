<script setup lang="ts">
import Alert from '@/components/ui/Alert.vue';
import { deviceNotice } from './choices';

const props = defineProps<{ harness: string }>();
const notice = deviceNotice(props.harness);
</script>
<template>
  <Alert v-if="notice" variant="warning" role="note">
    <div class="min-w-0 space-y-1.5 [overflow-wrap:anywhere]">
      <p class="font-medium">{{ notice.instruction }}</p>
      <p class="text-[var(--text-secondary)]">{{ notice.description }}</p>
      <p class="font-semibold">{{ notice.warning }}</p>
    </div>
  </Alert>
</template>
