<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
import { computed } from 'vue';
import { CodeXml, Eye } from 'lucide-vue-next';
import Button from './Button.vue';

const tr = useDisplayText();

const props = defineProps<{ preview: boolean; compact?: boolean; labeled?: boolean }>();
const label = computed(() => (props.preview ? '查看源码' : '查看 Markdown 预览'));
</script>

<template>
  <Button
    variant="ghost"
    :size="labeled ? 'xs' : 'iconSm'"
    :class="
      labeled
        ? 'h-6.5 gap-1 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-[11px] font-medium text-[var(--text-secondary)] hover:border-[var(--border-hover)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]'
        : compact
          ? 'rounded-full'
          : 'size-9 rounded-full'
    "
    :title="tr(label)"
    :aria-label="tr(label)"
  >
    <component
      :is="preview ? CodeXml : Eye"
      :size="labeled ? 12 : compact ? 15 : 19"
      :stroke-width="1.8"
      aria-hidden="true"
    />
    <span v-if="labeled">{{ preview ? tr('源码') : tr('预览') }}</span>
  </Button>
</template>
