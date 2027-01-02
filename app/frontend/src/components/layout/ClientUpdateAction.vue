<script setup lang="ts">
import { inject, useId } from 'vue';
import { Download, LoaderCircle } from 'lucide-vue-next';
import { updatesKey } from '@/composables/useClientUpdates';
const updates = inject(updatesKey, null);
const installMaskId = useId();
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
      <svg
        v-else-if="updates.state.value?.phase === 'ready'"
        width="19"
        height="19"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <mask :id="installMaskId">
          <rect width="24" height="24" fill="white" />
          <path
            d="M6.7 11.4 12 6.1l5.3 5.3M12 6.8v11"
            fill="none"
            stroke="black"
            stroke-width="3"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
        </mask>
        <circle cx="12" cy="12" r="11" fill="currentColor" :mask="`url(#${installMaskId})`" />
      </svg>
      <Download v-else :size="19" />
    </button>
  </template>
</template>
