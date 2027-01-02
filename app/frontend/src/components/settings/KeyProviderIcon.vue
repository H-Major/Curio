<script setup lang="ts">
import { computed } from 'vue';
import BrandIcon from '@/components/ui/BrandIcon.vue';
import { keyProviderBrand, keyProviderIconAsset } from '@/lib/keyProviderIcon';
import CustomProviderIcon from './CustomProviderIcon.vue';

const iconSize = 24;
const props = defineProps<{ provider: string; baseUrl?: string }>();
const brand = computed(() => keyProviderBrand(props.provider));
</script>

<template>
  <CustomProviderIcon :provider="provider" :base-url="baseUrl" :size="iconSize">
    <BrandIcon
      :size="iconSize"
      :light="keyProviderIconAsset(brand, 'light')"
      :dark="keyProviderIconAsset(brand, 'dark')"
    />
  </CustomProviderIcon>
</template>
