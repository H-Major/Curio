<script setup lang="ts">
import Button from '@/components/ui/Button.vue';
import { harnessLabel } from '@/lib/harnessLabel';

defineProps<{ harnessId: string; modelLabel: string; effort: string | null; disabled: boolean }>();
defineEmits<{ confirm: [] }>();
</script>

<template>
  <div
    class="first-use col-span-full flex flex-wrap items-center gap-2 px-2 pt-1 text-xs text-[var(--text-secondary)]"
  >
    <span>
      首次使用请确认：{{ harnessLabel(harnessId) }} · {{ modelLabel }} ·
      {{ effort ?? '默认思考强度' }}，可在提问选项中改选
    </span>
    <Button size="xs" :disabled="disabled" @click="$emit('confirm')">确认使用</Button>
  </div>
</template>
