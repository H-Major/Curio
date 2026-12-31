<script setup lang="ts">
import {
  ChevronRight,
  Download,
  FileCode,
  Folder,
  FolderOpen,
  RefreshCw,
  Save,
} from 'lucide-vue-next';
import { useDisplayText } from '@/lib/displayText';

defineProps<{ opened: boolean }>();
const tr = useDisplayText();
const files = [
  { name: 'public', folder: true },
  { name: 'src', folder: true, expanded: true, modified: true },
  { name: 'components', folder: true, nested: true },
  { name: 'api.ts', nested: true },
  { name: 'search.ts', nested: true, modified: true },
  { name: 'SearchPage.vue', nested: true },
  { name: 'styles.css', nested: true },
  { name: 'tests', folder: true, expanded: true, modified: true },
  { name: 'search.test.ts', nested: true, modified: true },
  { name: 'index.html' },
  { name: 'package.json' },
  { name: 'README.md' },
  { name: 'vite.config.ts' },
];
</script>

<template>
  <div class="source" :class="{ opened }">
    <div class="tree">
      <div class="toolbar mb-2">{{ tr('项目文件') }}<RefreshCw class="ml-auto" :size="16" /></div>
      <div
        v-for="file in files"
        :key="file.name"
        class="entry"
        :class="{
          nested: file.nested,
          modified: file.modified,
          active: file.name === (opened ? 'search.ts' : 'api.ts'),
        }"
        :data-tour="file.name === 'search.ts' ? 'code' : undefined"
      >
        <ChevronRight :size="12" :class="{ invisible: !file.folder, 'rotate-90': file.expanded }" />
        <component
          :is="file.folder ? (file.expanded ? FolderOpen : Folder) : FileCode"
          :size="15"
        />
        <span class="truncate">{{ file.name }}</span>
        <span v-if="file.modified && !file.folder" class="ml-auto font-mono text-xs">M</span>
      </div>
    </div>
    <div class="editor">
      <div class="toolbar mb-2">
        <span class="mr-auto truncate font-mono">{{
          opened ? 'src/search.ts' : 'src/api.ts'
        }}</span>
        <Download :size="16" /><RefreshCw :size="16" /><Save :size="16" class="opacity-40" />
      </div>
      <pre v-if="opened" key="search"><b>import</b> { search } <b>from</b> <i>'./api'</i>

<b>export async function</b> <em>find</em>(q: <u>string</u>) {
  <b>const</b> first = <b>await</b> <em>search</em>(q)
  <b>const</b> results = [...first.items]
  <b>let</b> cursor = first.next_cursor

  <b>async function</b> <em>loadMore</em>() {
    <b>if</b> (!cursor) <b>return</b>
    <b>const</b> data = <b>await</b> <em>search</em>(q, cursor)
    cursor = data.next_cursor
    results.<em>push</em>(...data.items)
  }

  <b>return</b> { results, loadMore }
}</pre>
      <pre v-else key="api"><b>export type</b> Page = {
  items: <u>string</u>[]
  next_cursor: <u>string</u> | <b>null</b>
}

<b>export async function</b> <em>search</em>(
  q: <u>string</u>,
  cursor?: <u>string</u>
): Promise&lt;Page&gt; {
  <b>const</b> params = <b>new</b> URLSearchParams({ q })
  <b>if</b> (cursor) params.<em>set</em>(<i>'cursor'</i>, cursor)

  <b>const</b> url = <i>'/api/search?'</i> + params
  <b>const</b> response = <b>await</b> <em>fetch</em>(url)
  <b>return</b> response.<em>json</em>()
}</pre>
    </div>
  </div>
</template>

<style scoped>
.source {
  display: flex;
  gap: 12px;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.tree {
  width: 192px;
  flex-shrink: 0;
  padding-right: 8px;
  border-right: 1px solid var(--border-default);
}
.toolbar,
.entry {
  display: flex;
  align-items: center;
  min-height: 34px;
  gap: 6px;
}
.toolbar {
  color: var(--text-secondary);
  gap: 16px;
  font-size: 12px;
}
.entry {
  padding-inline: 4px;
  border-radius: 8px;
}
.entry svg {
  flex-shrink: 0;
}
.nested {
  padding-left: 18px;
}
.active {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}
.modified span {
  color: var(--status-warning);
}
.editor {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
pre {
  flex: 1;
  background: var(--bg-canvas);
  border-radius: 10px;
  padding: 14px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
pre b {
  color: light-dark(#823995, #c5a8ff);
  font-weight: 400;
}
pre em {
  color: light-dark(#2467a2, #91caff);
  font-style: normal;
}
pre i {
  color: light-dark(#945119, #edbe86);
  font-style: normal;
}
pre u {
  color: light-dark(#167265, #81dbc5);
  text-decoration: none;
}
@media (prefers-reduced-motion: no-preference) {
  pre {
    animation: reveal 220ms ease-out;
  }
  .tree {
    transition: margin-left 430ms var(--ease-standard);
  }
}
@keyframes reveal {
  from {
    opacity: 0.4;
    transform: translateY(5px);
  }
}
@container (width < 630px) {
  .tree {
    width: 162px;
    font-size: 13px;
  }
  pre {
    padding: 10px;
    font-size: 13px;
  }
}
@container (width < 520px) {
  .editor {
    flex: 1 0 100%;
  }
  .opened .tree {
    margin-left: -174px;
  }
}
</style>
