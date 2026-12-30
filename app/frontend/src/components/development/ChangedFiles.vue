<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, ref } from 'vue';
import { ChevronRight, FileCode2 } from 'lucide-vue-next';
import { useRightSidebar } from '@/composables/useRightSidebar';
import type { TraceFileSummary } from '@/types/api';

const tr = useDisplayText();

const props = defineProps<{ files?: TraceFileSummary[] }>();
const previewRows = 3;
const expanded = ref(false);
const sidebar = useRightSidebar();
const visibleFiles = computed(() =>
  (expanded.value ? props.files : props.files?.slice(0, previewRows))?.map(file => {
    const location = sidebar?.worktrees.locate(file.path);
    const label = location?.tree
      ? location.tree.path.split(/[\\/]/).at(-1) + ' · ' + location.path
      : file.path;
    return { ...file, label, canOpen: !!location };
  }),
);
const totals = computed(() => {
  let additions = 0;
  let deletions = 0;
  for (const file of props.files ?? []) {
    additions += file.additions;
    deletions += file.deletions;
  }
  return { additions, deletions };
});
</script>

<template>
  <div v-if="files?.length" class="clear-both mt-2 text-xs" data-testid="changed-files">
    <component
      :is="files.length > previewRows ? 'button' : 'div'"
      :type="files.length > previewRows ? 'button' : undefined"
      :aria-expanded="files.length > previewRows ? expanded : undefined"
      class="group inline-flex max-w-full items-center gap-1.5 rounded-md py-1 text-left text-[var(--text-secondary)]"
      :class="{ 'cursor-pointer hover:text-[var(--text-primary)]': files.length > previewRows }"
      @click="files.length > previewRows && (expanded = !expanded)"
    >
      <FileCode2 :size="15" :stroke-width="1.75" aria-hidden="true" class="shrink-0" />
      <span>{{ tr('改动文件（') }}{{ files.length }}{{ tr('）') }}</span>
      <span v-if="totals.additions > 0" class="font-mono text-[11px] text-[var(--status-success)]">+{{ totals.additions }}</span>
      <span v-if="totals.deletions > 0" class="font-mono text-[11px] text-[var(--status-danger)]">-{{ totals.deletions }}</span>
      <ChevronRight
        v-if="files.length > previewRows"
        :size="14"
        :stroke-width="1.75"
        aria-hidden="true"
        class="shrink-0 text-[var(--text-muted)] transition-transform duration-150 group-hover:text-[var(--text-secondary)] motion-reduce:transition-none"
        :class="{ 'rotate-90': expanded }"
      />
    </component>
    <ul class="mt-1 space-y-1">
      <li v-for="file in visibleFiles" :key="file.path">
        <button
          type="button"
          class="inline-flex max-w-full items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-left font-mono text-[11px] transition-colors motion-reduce:transition-none"
          :class="file.canOpen
            ? 'cursor-pointer hover:border-[var(--accent-primary)]/50 hover:text-[var(--accent-primary)]'
            : 'text-[var(--text-secondary)]'"
          :disabled="!file.canOpen"
          :title="file.path"
          @click="sidebar?.openFile(file.path)"
        >
          <span class="min-w-0 truncate">{{ file.label }}</span>
          <span v-if="file.additions > 0" class="shrink-0 text-[var(--status-success)]">+{{ file.additions }}</span>
          <span v-if="file.deletions > 0" class="shrink-0 text-[var(--status-danger)]">-{{ file.deletions }}</span>
        </button>
      </li>
    </ul>
  </div>
</template>
