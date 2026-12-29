<script setup lang="ts">
import { inject } from 'vue';
import { Download, PackageOpen, LoaderCircle } from 'lucide-vue-next';
import { updatesKey } from '@/composables/useClientUpdates';
const updates = inject(updatesKey, null);
</script>
<template>
  <template v-if="updates?.label.value">
    <div
      v-if="updates.downloading.value"
      class="flex w-24 shrink-0 items-center gap-2 px-1 text-xs tabular-nums text-[var(--text-secondary)]"
      role="progressbar"
      aria-label="正在下载更新"
      :aria-valuenow="updates.percent.value"
      aria-valuemin="0"
      aria-valuemax="100"
    >
      <div class="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--border-default)]">
        <div
          class="h-full rounded-full bg-[var(--accent-primary)] transition-[width]"
          :style="{ width: updates.percent.value + '%' }"
        />
      </div>
      {{ updates.percent.value }}%
    </div>
    <button
      v-else
      type="button"
      :aria-label="updates.label.value + ' v' + updates.target.value?.version"
      :title="updates.label.value + ' v' + updates.target.value?.version"
      :disabled="!!updates.pending.value"
      class="grid size-10 shrink-0 cursor-pointer place-items-center rounded-[var(--radius-md)] text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)]"
      @click="updates.primary"
    >
      <LoaderCircle v-if="updates.pending.value === '/prepare'" :size="18" class="animate-spin" />
      <PackageOpen v-else-if="updates.state.value?.phase === 'ready'" :size="19" />
      <Download v-else :size="19" />
    </button>
  </template>
</template>
