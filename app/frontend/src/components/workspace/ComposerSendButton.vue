<script setup lang="ts">
import { ArrowUp } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';

defineProps<{ busy: boolean; disabled: boolean }>();
</script>

<template>
  <Button
    size="icon"
    class="size-9 rounded-full focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
    data-testid="composer-send-button"
    :disabled="disabled"
    :aria-busy="busy"
    :aria-label="busy ? '提交中' : '发送问题'"
  >
    <PulseDots v-if="busy" />
    <ArrowUp v-else :size="20" :stroke-width="2.5" aria-hidden="true" />
  </Button>
</template>
