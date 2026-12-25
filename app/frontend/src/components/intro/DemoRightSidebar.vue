<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  FileCode2,
  FileText,
  Files,
  FolderTree,
  GitBranch,
  Terminal,
  X,
} from 'lucide-vue-next';
import type { DemoFile } from './conversation';

export type DemoRightTab = 'files' | 'terminal' | 'git' | 'materials';

const props = defineProps<{
  mobile: boolean;
  development: boolean;
  workDir?: string;
  files: DemoFile[];
}>();
const emit = defineEmits<{ close: [] }>();
const active = defineModel<DemoRightTab>('active', { required: true });

const allTabs = [
  { id: 'files', label: '文件系统', icon: FolderTree },
  { id: 'terminal', label: '终端', icon: Terminal },
  { id: 'git', label: 'Git', icon: GitBranch },
  { id: 'materials', label: '资料', icon: Files },
] as const;

const tabs = computed(() => (props.development ? allTabs : [allTabs[3]]));

watch(
  () => props.development,
  (dev) => {
    if (!dev && active.value !== 'materials') active.value = 'materials';
  },
  { immediate: true },
);

const selectedFile = ref<'search' | 'test'>('search');
const demoFiles = {
  search: {
    path: 'src/search.ts',
    code: `let seq = 0
let controller: AbortController | null = null

export async function runSearch(query: string) {
  controller?.abort()
  if (!query.trim()) return []
  const current = ++seq
  controller = new AbortController()
  const res = await fetch('/api/search?q=' + query, {
    signal: controller.signal,
  })
  return current === seq ? res.json() : null
}`,
  },
  test: {
    path: 'tests/search.test.ts',
    code: `it('ignores stale response after newer input', async () => {
  const first = runSearch('好')
  const second = runSearch('好奇树')
  expect(await first).toBeNull()
  expect(await second).toEqual(['好奇树'])
})`,
  },
};

const diffLines = [
  { kind: 'ctx', num: '1', text: ' let timer: ReturnType<typeof setTimeout>' },
  { kind: 'add', num: '2', text: '+let seq = 0' },
  { kind: 'add', num: '3', text: '+let controller: AbortController | null = null' },
  { kind: 'ctx', num: '4', text: ' export async function runSearch(query: string) {' },
  { kind: 'del', num: '5', text: '-  const res = await fetch(`/api/search?q=${query}`)' },
  { kind: 'add', num: '5', text: '+  controller?.abort()' },
  { kind: 'add', num: '6', text: '+  const current = ++seq' },
  { kind: 'add', num: '7', text: '+  controller = new AbortController()' },
];
</script>

<template>
  <aside
    aria-label="会话右侧栏"
    class="right-sidebar flex min-h-0 shrink-0 flex-col bg-[var(--bg-sidebar)] text-xs text-[var(--text-primary)]"
    :class="
      mobile
        ? 'absolute inset-0 z-20'
        : 'w-[268px] border-l border-[var(--border-default)] bg-[var(--bg-sidebar)]/65'
    "
  >
    <div class="flex shrink-0 items-center gap-1 border-b border-[var(--border-default)] px-2 py-2">
      <div role="tablist" aria-label="右侧栏选项卡" class="flex min-w-0 flex-1 gap-0.5 overflow-x-auto">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          role="tab"
          type="button"
          :aria-selected="active === tab.id"
          class="flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-lg px-2 font-medium whitespace-nowrap text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] aria-selected:bg-[var(--accent-primary-soft)] aria-selected:text-[var(--accent-primary)]"
          @click="active = tab.id"
        >
          <component :is="tab.icon" :size="14" aria-hidden="true" />
          {{ tab.label }}
        </button>
      </div>
      <button
        type="button"
        class="grid size-8 shrink-0 cursor-pointer place-items-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
        aria-label="关闭右侧栏"
        @click="emit('close')"
      >
        <X :size="16" />
      </button>
    </div>

    <div class="min-h-0 flex-1 overflow-y-auto p-3">
      <template v-if="active === 'git' && development">
        <div class="mb-3 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-2.5">
          <div class="flex items-center justify-between gap-2">
            <span class="font-medium text-[var(--text-primary)]">feat/search-debounce</span>
            <span class="rounded bg-[var(--accent-primary-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-primary)]">
              当前工作树
            </span>
          </div>
          <p class="mt-1 truncate text-[11px] text-[var(--text-muted)]">{{ workDir }}</p>
        </div>
        <p class="mb-1.5 font-medium text-[var(--text-secondary)]">已修改（2）</p>
        <ul class="mb-3 space-y-1">
          <li class="flex items-center justify-between rounded-md bg-[var(--bg-subtle)] px-2 py-1.5">
            <span class="truncate font-mono text-[11px]">src/search.ts</span>
            <span class="shrink-0 font-mono text-[11px] text-[var(--status-success)]">+5 -1</span>
          </li>
          <li class="flex items-center justify-between rounded-md px-2 py-1.5 text-[var(--text-secondary)]">
            <span class="truncate font-mono text-[11px]">tests/search.test.ts</span>
            <span class="shrink-0 font-mono text-[11px] text-[var(--status-success)]">+6</span>
          </li>
        </ul>
        <div class="overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] font-mono text-[11px]">
          <div class="border-b border-[var(--border-default)] px-2.5 py-1.5 text-[var(--text-secondary)]">
            src/search.ts
          </div>
          <div class="space-y-0.5 py-1.5">
            <div
              v-for="(line, i) in diffLines"
              :key="i"
              class="flex gap-2 px-2 py-0.5 whitespace-pre-wrap break-all"
              :class="{
                'bg-emerald-500/12 text-emerald-300': line.kind === 'add',
                'bg-rose-500/12 text-rose-300': line.kind === 'del',
                'text-[var(--text-secondary)]': line.kind === 'ctx',
              }"
            >
              <span class="w-4 shrink-0 text-right text-[var(--text-muted)] select-none">{{
                line.num
              }}</span>
              <span>{{ line.text }}</span>
            </div>
          </div>
        </div>
      </template>

      <template v-else-if="active === 'files' && development">
        <p class="mb-2 truncate font-mono text-[11px] text-[var(--text-muted)]">{{ workDir }}</p>
        <div class="mb-3 flex gap-1.5">
          <button
            type="button"
            class="flex cursor-pointer items-center gap-1 rounded-md border px-2 py-1 text-[11px]"
            :class="
              selectedFile === 'search'
                ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--text-primary)]'
                : 'border-[var(--border-default)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]'
            "
            @click="selectedFile = 'search'"
          >
            <FileCode2 :size="13" />src/search.ts
          </button>
          <button
            type="button"
            class="flex cursor-pointer items-center gap-1 rounded-md border px-2 py-1 text-[11px]"
            :class="
              selectedFile === 'test'
                ? 'border-[var(--accent-primary)] bg-[var(--accent-primary-soft)] text-[var(--text-primary)]'
                : 'border-[var(--border-default)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]'
            "
            @click="selectedFile = 'test'"
          >
            <FileCode2 :size="13" />search.test.ts
          </button>
        </div>
        <div class="overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)]">
          <div class="border-b border-[var(--border-default)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--text-secondary)]">
            {{ demoFiles[selectedFile].path }}
          </div>
          <pre class="overflow-x-auto p-2.5 font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-words text-[var(--text-primary)]"><code>{{ demoFiles[selectedFile].code }}</code></pre>
        </div>
      </template>

      <template v-else-if="active === 'terminal' && development">
        <div class="rounded-lg border border-[var(--border-default)] bg-black/45 p-2.5 font-mono text-[11px] leading-relaxed text-zinc-200">
          <p class="text-zinc-400">{{ workDir }} $ pnpm test search</p>
          <p class="mt-2 text-emerald-400">✓ tests/search.test.ts (2 tests) 14ms</p>
          <p class="mt-1 text-zinc-400">Test Files  1 passed (1)</p>
          <p class="text-zinc-400">Tests       2 passed (2)</p>
        </div>
        <p class="mt-3 text-[11px] leading-relaxed text-[var(--text-muted)]">
          工作区支持交互终端与托管后台命令，电脑和手机均可随时查看输出。
        </p>
      </template>

      <template v-else>
        <p class="mb-2 font-medium text-[var(--text-secondary)]">回答生成的文件</p>
        <ul v-if="files.length" class="space-y-2">
          <li
            v-for="file in files"
            :key="file.name + file.version"
            class="flex items-center gap-2.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-2.5"
          >
            <FileText :size="16" class="shrink-0 text-[var(--accent-primary)]" aria-hidden="true" />
            <div class="min-w-0 flex-1">
              <p class="truncate font-medium text-[var(--text-primary)]">{{ file.name }}</p>
              <p class="mt-0.5 text-[11px] text-[var(--text-muted)]">
                {{ file.source }} · {{ file.version }} · {{ file.size }}
              </p>
            </div>
          </li>
        </ul>
        <p
          v-else
          class="rounded-lg border border-dashed border-[var(--border-default)] px-3 py-8 text-center text-[var(--text-muted)]"
        >
          发送后，上传的附件和回答生成的文件会按版本保存在这里。
        </p>
        <p class="mt-3 text-[11px] leading-relaxed text-[var(--text-muted)]">
          后续修改同名文件时，从旧回答下载的仍是当时的版本。
        </p>
      </template>
    </div>
  </aside>
</template>
