<script setup lang="ts">
import { PanelRight } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';

defineProps<{ open: boolean }>();
defineEmits<{ toggle: [] }>();
</script>

<template>
  <Button
    variant="ghost"
    size="iconSm"
    class="size-9 rounded-full aria-expanded:bg-[var(--bg-subtle)] aria-expanded:text-[var(--text-primary)]"
    :title="open ? '收起右侧栏' : '展开右侧栏'"
    :aria-label="open ? '收起右侧栏' : '展开右侧栏'"
    :aria-expanded="open"
    @click="$emit('toggle')"
  >
    <PanelRight :size="20" :stroke-width="1.75" aria-hidden="true" />
  </Button>
</template>
