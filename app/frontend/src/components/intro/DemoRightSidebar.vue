<script setup lang="ts">
import { FileCode2, FolderOpen, X } from 'lucide-vue-next';
import { useDisplayText } from '@/lib/displayText';
import { fileOpenMs } from './previewTour';
defineProps<{ testFile: boolean }>();
const tr = useDisplayText();
const tabs = { files: '文件系统', terminal: '终端', git: 'Git' };
</script>

<template>
  <aside
    class="tools w-[340px] shrink-0 bg-[var(--bg-sidebar)] p-3 text-sm"
    :style="{ '--open-duration': fileOpenMs + 'ms' }"
  >
    <div class="mb-4 flex items-center gap-1">
      <span
        v-for="(label, key) in tabs"
        :key="key"
        :data-tour="key"
        class="rounded-lg px-3 py-2"
        :class="key === 'files' && 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'"
      >
        {{ tr(label) }}
      </span>
      <X data-tour="close" class="ml-auto" :size="16" />
    </div>
    <div class="mb-3 rounded-xl border border-[var(--border-default)] p-2 font-mono">
      <div class="row"><FolderOpen :size="16" />src</div>
      <div class="row pl-5" :class="{ selected: !testFile }">
        <FileCode2 :size="15" />search.ts<span class="ml-auto text-[var(--status-warning)]">M</span>
      </div>
      <div class="row"><FolderOpen :size="16" />tests</div>
      <div class="row pl-5" :class="{ selected: testFile }" data-tour="test">
        <FileCode2 :size="15" />search.test.ts
      </div>
    </div>
    <div class="rounded-xl bg-[var(--bg-canvas)] p-3 font-mono text-[13px] leading-6">
      <template v-if="testFile">
        <div class="mb-2 text-[var(--text-muted)]">tests/search.test.ts</div>
        it(<span>'uses q'</span>, async () => {<br />
        &nbsp; await search(<span>'curio'</span>)<br />
        &nbsp; expect(fetch).toHaveBeenCalledWith(<br />
        &nbsp;&nbsp;&nbsp; <span>'/api/search?q=curio'</span><br />
        &nbsp; )<br />})
      </template>
      <template v-else>
        <div class="mb-2 text-[var(--text-muted)]">src/search.ts</div>
        async function search(query) {<br />
        &nbsp; if (!query) return []<br />
        <div class="selected">&nbsp; const params = { q: query }</div>
        &nbsp; const url = <span>'/api/search?'</span><br />
        &nbsp;&nbsp;&nbsp; + new URLSearchParams(params)<br />
        &nbsp; return fetch(url)<br />}
      </template>
    </div>
  </aside>
</template>

<style scoped>
.tools {
  overflow: hidden;
}
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
}
.selected {
  background: var(--accent-primary-soft);
  border-radius: 6px;
}
.font-mono span {
  color: var(--status-success);
}
@media (prefers-reduced-motion: no-preference) {
  .tools {
    animation: open-tools var(--open-duration) ease-in-out;
  }
}
@keyframes open-tools {
  from {
    transform: translateX(100%);
  }
}
</style>
