<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { PanelRight } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';

const tr = useDisplayText();

defineProps<{ open: boolean }>();
defineEmits<{ toggle: [] }>();
</script>

<template>
  <Button
    variant="ghost"
    size="workspaceIcon"
    class="aria-expanded:bg-[var(--bg-subtle)] aria-expanded:text-[var(--text-primary)]"
    :title="open ? tr('收起右侧栏') : tr('展开右侧栏')"
    :aria-label="open ? tr('收起右侧栏') : tr('展开右侧栏')"
    data-right-sidebar-trigger
    :aria-expanded="open"
    @click="$emit('toggle')"
  >
    <PanelRight :size="20" :stroke-width="1.75" aria-hidden="true" />
  </Button>
</template>
