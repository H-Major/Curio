<script setup lang="ts">
import { computed } from 'vue';
import { modelIconAsset, resolveModelIcon, type ModelInput } from '@/lib/modelIcon';

const props = withDefaults(defineProps<{ model: ModelInput; size?: number }>(), { size: 16 });
const icon = computed(() => resolveModelIcon(props.model));
</script>

<template>
  <span
    :data-model-icon="icon"
    class="model-icon inline-block shrink-0"
    aria-hidden="true"
    :style="{
      width: size + 'px',
      height: size + 'px',
      '--icon-light': 'url(' + modelIconAsset(icon, 'light') + ')',
      '--icon-dark': 'url(' + modelIconAsset(icon, 'dark') + ')',
    }"
  />
</template>

<style scoped>
.model-icon {
  background: var(--icon-light) center / contain no-repeat;
}
:root.dark .model-icon {
  background-image: var(--icon-dark);
}
</style>
