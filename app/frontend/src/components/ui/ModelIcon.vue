<script setup lang="ts">
import { computed } from 'vue';
import { modelIconAsset, modelInitial, resolveModelIcon, type ModelInput } from '@/lib/modelIcon';
import BrandIcon from './BrandIcon.vue';

const props = withDefaults(defineProps<{ model: ModelInput; size?: number }>(), { size: 16 });
const icon = computed(() => resolveModelIcon(props.model));
</script>

<template>
  <span
    v-if="icon === 'default'"
    aria-hidden="true"
    data-model-icon="default"
    :data-initial="modelInitial(model)"
    class="model-icon initial shrink-0"
    :style="{ width: size + 'px', height: size + 'px', fontSize: size * 0.68 + 'px' }"
  />
  <BrandIcon
    v-else
    :data-model-icon="icon"
    class="model-icon"
    :light="modelIconAsset(icon, 'light')"
    :dark="modelIconAsset(icon, 'dark')"
    :size="size"
  />
</template>

<style scoped>
.initial {
  display: inline-grid;
  place-items: center;
  border-radius: 29%;
  background: #737983;
  color: white;
  font-weight: 800;
  line-height: 1;
  letter-spacing: normal;
}
.initial::before {
  content: attr(data-initial);
}
:root.dark .initial {
  background: #b2b7c0;
  color: #222730;
}
</style>
