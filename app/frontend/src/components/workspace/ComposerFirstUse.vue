<script setup lang="ts">
import { harnessLabel } from '@/lib/harnessLabel';

defineProps<{ harnessId: string; connection?: string | null; modelLabel: string; effort: string | null }>();
</script>

<template>
  <span class="first-use col-span-full truncate px-2 pt-1 text-xs text-[var(--text-secondary)]">
    {{ [harnessLabel(harnessId), connection, modelLabel, effort ?? '默认思考强度'].filter(Boolean).join(' · ') }}
  </span>
</template>
