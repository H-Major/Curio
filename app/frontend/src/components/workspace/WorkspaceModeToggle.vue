<script setup lang="ts">
import type { Component } from 'vue';
import Button from '@/components/ui/Button.vue';

defineProps<{ icon: Component }>();
</script>

<template>
  <Button variant="ghost" size="workspaceIcon" class="view-mode-toggle">
    <component :is="icon" :size="20" :stroke-width="1.75" aria-hidden="true" />
  </Button>
</template>
