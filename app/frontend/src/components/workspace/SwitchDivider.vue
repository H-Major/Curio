<script setup lang="ts">
import { computed } from 'vue';
import { harnessLabel } from '@/lib/harnessLabel';
import type { BranchSourceInfo } from '@/types/api';

const props = defineProps<{ source: BranchSourceInfo; target?: string | null }>();
const label = computed(
  () =>
    `已从 ${harnessLabel(props.source.parent_harness_id ?? '')} 切换至 ${harnessLabel(props.target ?? '')}`,
);
</script>

<template>
  <div
    role="separator"
    :aria-label="label"
    class="clear-both flex items-center gap-2 text-center text-xs text-[var(--text-secondary)]"
  >
    <span aria-hidden="true" class="h-px flex-1 bg-[var(--border-default)]" />
    <span class="min-w-0 break-words">{{ label }}</span>
    <span aria-hidden="true" class="h-px flex-1 bg-[var(--border-default)]" />
  </div>
</template>
