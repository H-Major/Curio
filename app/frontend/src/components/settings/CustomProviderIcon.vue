<script setup lang="ts">
import { computed } from 'vue';
import nuaa from '@/assets/icons/providers/nuaa.svg';

const props = defineProps<{ provider: string; baseUrl?: string | null }>();

const icon = computed(() => {
  if (props.provider !== 'custom' || !props.baseUrl) return;
  const url = props.baseUrl.toLowerCase();
  if (url.includes('nuaa') && url.includes('edu')) return nuaa;
});
</script>

<template>
  <img v-if="icon" :src="icon" alt="" class="size-7 shrink-0" />
  <slot v-else />
</template>
