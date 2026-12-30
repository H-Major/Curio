<script setup lang="ts">
import { Info } from 'lucide-vue-next';
import Button from './Button.vue';
import Tooltip from './Tooltip.vue';

defineProps<{ label: string; text: string }>();
</script>

<template>
  <Tooltip
    :text="text"
    show-on-click
    class="shrink-0"
    content-class="z-[79] max-w-[min(320px,calc(100vw-16px))] leading-relaxed whitespace-pre-line [overflow-wrap:anywhere]"
  >
    <Button
      variant="ghost"
      size="iconSm"
      class="rounded-full"
      :aria-label="label"
      :aria-description="text"
    >
      <Info :size="15" aria-hidden="true" />
    </Button>
  </Tooltip>
</template>
