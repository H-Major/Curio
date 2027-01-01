<script setup lang="ts">
import { ArrowUp } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import PulseDots from '@/components/ui/PulseDots.vue';

defineProps<{ busy: boolean; disabled: boolean; queued?: boolean }>();
</script>

<template>
  <Button
    variant="accent"
    size="icon"
    class="size-9 rounded-full"
    data-testid="composer-send-button"
    :disabled="disabled"
    :aria-busy="busy"
    :aria-label="busy ? '提交中' : queued ? '排队发送' : '发送问题'"
  >
    <PulseDots v-if="busy" class="[&>span]:size-[5px]" />
    <ArrowUp v-else :size="21" :stroke-width="2.5" aria-hidden="true" />
  </Button>
</template>
