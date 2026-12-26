<script setup lang="ts">
import { computed } from 'vue';
import { CodeXml, Eye } from 'lucide-vue-next';
import Button from './Button.vue';

const props = defineProps<{ preview: boolean; compact?: boolean }>();
const label = computed(() => (props.preview ? '查看源码' : '查看 Markdown 预览'));
</script>

<template>
  <Button
    variant="ghost"
    size="iconSm"
    :class="compact ? 'rounded-full' : 'size-9 rounded-full'"
    :title="label"
    :aria-label="label"
  >
    <component
      :is="preview ? CodeXml : Eye"
      :size="compact ? 15 : 19"
      :stroke-width="1.75"
      aria-hidden="true"
    />
  </Button>
</template>
