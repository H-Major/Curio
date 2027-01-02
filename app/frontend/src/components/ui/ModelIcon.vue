<script setup lang="ts">
import { computed } from 'vue';
import { modelIconAsset, resolveModelIcon, type ModelInput } from '@/lib/modelIcon';
import BrandIcon from './BrandIcon.vue';

const props = defineProps<{ model: ModelInput; size?: number }>();
const icon = computed(() => resolveModelIcon(props.model));
</script>

<template>
  <BrandIcon
    :data-model-icon="icon"
    class="model-icon"
    :light="modelIconAsset(icon, 'light')"
    :dark="modelIconAsset(icon, 'dark')"
    :size="size"
  />
</template>
