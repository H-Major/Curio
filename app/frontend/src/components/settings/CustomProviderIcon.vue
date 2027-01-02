<script setup lang="ts">
import { computed } from 'vue';
import nuaa from '@/assets/icons/providers/nuaa.svg';
import BrandIcon from '@/components/ui/BrandIcon.vue';

const props = defineProps<{ provider: string; baseUrl?: string | null; compact?: boolean }>();

const icon = computed(() => {
  if (props.provider !== 'custom' || !props.baseUrl) return;
  const url = props.baseUrl.toLowerCase();
  if (url.includes('nuaa') && url.includes('edu')) return nuaa;
});
</script>

<template>
  <BrandIcon v-if="icon" :light="icon" :dark="icon" :size="compact ? undefined : 28" />
  <slot v-else />
</template>
