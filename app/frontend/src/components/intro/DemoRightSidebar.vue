<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  ChevronDown,
  ChevronRight,
  FileCode2,
  FileText,
  Files,
  Folder,
  FolderOpen,
  FolderTree,
  GitBranch,
  Plus,
  RefreshCw,
  Save,
  Square,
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

type FileKey = 'search' | 'test' | 'readme';
const selectedFile = ref<FileKey>('search');
const openFolders = ref({ src: true, tests: true });
const initialFiles: Record<FileKey, { path: string; code: string }> = {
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
  const first = runSearch('笔')
  const second = runSearch('笔记本')
  expect(await first).toBeNull()
  expect(await second).toEqual(['笔记本'])
})`,
  },
  readme: {
    path: 'README.md',
    code: `# search-ui

输入防抖与请求竞态演示项目。
可在下方编辑器直接修改并按 Ctrl/⌘ + S 保存（仅预览内存）。`,
  },
};
const savedFiles = ref<Record<FileKey, string>>({
  search: initialFiles.search.code,
  test: initialFiles.test.code,
  readme: initialFiles.readme.code,
});
const fileDrafts = ref<Record<FileKey, string>>({
  search: initialFiles.search.code,
  test: initialFiles.test.code,
  readme: initialFiles.readme.code,
});
const savedNotice = ref('');
const dirtyMap = computed(() => ({
  search: fileDrafts.value.search !== savedFiles.value.search,
  test: fileDrafts.value.test !== savedFiles.value.test,
  readme: fileDrafts.value.readme !== savedFiles.value.readme,
}));
const currentDirty = computed(() => dirtyMap.value[selectedFile.value]);
const anyDirty = computed(() => Object.values(dirtyMap.value).some(Boolean));

function saveCurrentFile() {
  if (!currentDirty.value) return;
  savedFiles.value[selectedFile.value] = fileDrafts.value[selectedFile.value];
  savedNotice.value = '已保存（预览）';
}
function resetCurrentFile() {
  fileDrafts.value[selectedFile.value] = savedFiles.value[selectedFile.value];
  savedNotice.value = '';
}
watch(selectedFile, () => {
  savedNotice.value = '';
});

interface DemoTerminalJob {
  id: string;
  label: string;
  running: boolean;
  lines: { text: string; tone?: 'muted' | 'success' | 'danger' }[];
}
const terminals = ref<DemoTerminalJob[]>([
  {
    id: 't1',
    label: '终端 1',
    running: true,
    lines: [
      { text: '$ pnpm test search', tone: 'muted' },
      { text: '✓ tests/search.test.ts (2 tests) 14ms', tone: 'success' },
      { text: 'Test Files  1 passed (1)', tone: 'muted' },
      { text: 'Tests       2 passed (2)', tone: 'muted' },
    ],
  },
  {
    id: 'bg1',
    label: 'pnpm dev',
    running: true,
    lines: [
      { text: '$ pnpm dev  # 后台运行中', tone: 'muted' },
      { text: 'VITE ready in 210 ms', tone: 'success' },
      { text: 'Local: http://localhost:5173/', tone: 'muted' },
    ],
  },
]);
const activeTerminalId = ref('t1');
const currentTerminal = computed(
  () => terminals.value.find((job) => job.id === activeTerminalId.value) ?? terminals.value[0],
);
const terminalCommand = ref('');
const bgCommand = ref('');
const quickKeys = ['Ctrl+C', 'Tab', 'Esc', '↑', '↓', 'Enter'] as const;

function simulatedOutput(cmd: string): DemoTerminalJob['lines'] {
  if (cmd === 'clear') return [];
  if (cmd.startsWith('pnpm test')) {
    return [
      { text: '$ ' + cmd, tone: 'muted' },
      { text: '✓ tests/search.test.ts (3 tests) 18ms', tone: 'success' },
      { text: 'Tests       3 passed (3)', tone: 'muted' },
    ];
  }
  if (cmd.startsWith('git status')) {
    return [
      { text: '$ ' + cmd, tone: 'muted' },
      { text: 'On branch feat/search-debounce', tone: 'muted' },
      { text: 'modified:   src/search.ts', tone: 'danger' },
      { text: 'new file:   tests/search.test.ts', tone: 'success' },
    ];
  }
  if (cmd === 'ls') {
    return [
      { text: '$ ls', tone: 'muted' },
      { text: 'README.md  dist/  src/  tests/' },
    ];
  }
  return [
    { text: '$ ' + cmd, tone: 'muted' },
    { text: `（预览模拟输出）已执行：${cmd}`, tone: 'muted' },
  ];
}

function runTerminalCommand(raw = terminalCommand.value) {
  const cmd = raw.trim();
  if (!cmd || !currentTerminal.value?.running) return;
  if (cmd === 'clear') {
    currentTerminal.value.lines = [];
  } else {
    currentTerminal.value.lines.push(...simulatedOutput(cmd));
  }
  terminalCommand.value = '';
}
function pressQuickKey(key: (typeof quickKeys)[number]) {
  const job = currentTerminal.value;
  if (!job?.running) return;
  if (key === 'Ctrl+C') {
    job.lines.push({ text: '^C', tone: 'danger' });
  } else if (key === 'Tab') {
    terminalCommand.value = terminalCommand.value.trim() ? terminalCommand.value : 'pnpm test search';
  } else if (key === '↑') {
    terminalCommand.value = 'pnpm test search';
  } else if (key === '↓') {
    terminalCommand.value = '';
  } else if (key === 'Enter') {
    runTerminalCommand(terminalCommand.value || 'git status');
  } else if (key === 'Esc') {
    terminalCommand.value = '';
  }
}
function addTerminal() {
  const nextIndex = terminals.value.length + 1;
  const id = `t${nextIndex}`;
  terminals.value.push({
    id,
    label: `终端 ${nextIndex}`,
    running: true,
    lines: [{ text: '$ # 新交互终端已就绪（预览模拟）', tone: 'muted' }],
  });
  activeTerminalId.value = id;
}
function launchBackground() {
  const cmd = bgCommand.value.trim();
  if (!cmd) return;
  const id = `bg-${Date.now()}`;
  terminals.value.push({
    id,
    label: cmd,
    running: true,
    lines: [
      { text: `$ ${cmd}  # 后台运行中`, tone: 'muted' },
      { text: '（预览模拟）收起侧栏或切设备不会终止任务。', tone: 'success' },
    ],
  });
  activeTerminalId.value = id;
  bgCommand.value = '';
}
function stopCurrentTerminal() {
  const job = currentTerminal.value;
  if (!job?.running) return;
  job.running = false;
  job.lines.push({ text: '[已退出 · 130]', tone: 'muted' });
}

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
        : development
          ? 'w-[300px] bg-[var(--bg-sidebar)]/65'
          : 'w-[268px] bg-[var(--bg-sidebar)]/65'
    "
  >
    <div class="flex shrink-0 items-center gap-1 border-b border-[var(--border-default)] px-2 py-2">
      <div
        role="tablist"
        aria-label="右侧栏选项卡"
        class="flex min-w-0 flex-1 gap-0.5 overflow-x-auto"
      >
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
          <span
            v-if="tab.id === 'files' && anyDirty"
            class="size-1.5 rounded-full bg-[var(--accent-primary)]"
            aria-label="有未保存编辑"
          />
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
            <span
              class="rounded bg-[var(--accent-primary-soft)] px-1.5 py-0.5 text-[11px] text-[var(--accent-primary)]"
            >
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
          <li
            class="flex items-center justify-between rounded-md px-2 py-1.5 text-[var(--text-secondary)]"
          >
            <span class="truncate font-mono text-[11px]">tests/search.test.ts</span>
            <span class="shrink-0 font-mono text-[11px] text-[var(--status-success)]">+6</span>
          </li>
        </ul>
        <div
          class="overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] font-mono text-[11px]"
        >
          <div class="border-b border-[var(--border-default)] px-2.5 py-1.5 text-[var(--text-secondary)]">
            src/search.ts
          </div>
          <div class="space-y-0.5 py-1.5">
            <div
              v-for="(line, i) in diffLines"
              :key="i"
              class="flex gap-2 px-2 py-0.5 whitespace-pre-wrap break-all"
              :class="{
                'bg-[var(--status-success-soft)] text-[var(--status-success)]': line.kind === 'add',
                'bg-[var(--status-danger-soft)] text-[var(--status-danger)]': line.kind === 'del',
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
        <ul
          class="mb-2.5 space-y-0.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-canvas)]/55 p-1.5 text-xs"
          aria-label="示例文件树"
        >
          <li>
            <button
              type="button"
              class="flex w-full cursor-pointer items-center gap-1 rounded px-1.5 py-1 text-left text-[var(--status-warning)] hover:bg-[var(--bg-subtle)]"
              :aria-expanded="openFolders.src"
              @click="openFolders.src = !openFolders.src"
            >
              <component :is="openFolders.src ? ChevronDown : ChevronRight" :size="12" />
              <component :is="openFolders.src ? FolderOpen : Folder" :size="13" />
              <span>src</span>
            </button>
            <button
              v-if="openFolders.src"
              type="button"
              class="flex w-full cursor-pointer items-center gap-1.5 rounded px-1.5 py-1 pl-6 text-left hover:bg-[var(--bg-subtle)]"
              :class="selectedFile === 'search' ? 'bg-[var(--accent-primary-soft)] font-medium' : ''"
              @click="selectedFile = 'search'"
            >
              <FileCode2 :size="13" class="shrink-0 text-[var(--status-warning)]" />
              <span class="min-w-0 flex-1 truncate text-[var(--status-warning)]">search.ts</span>
              <span class="font-mono text-[10px] font-semibold text-[var(--status-warning)]">M</span>
            </button>
          </li>
          <li>
            <button
              type="button"
              class="flex w-full cursor-pointer items-center gap-1 rounded px-1.5 py-1 text-left text-[var(--status-success)] hover:bg-[var(--bg-subtle)]"
              :aria-expanded="openFolders.tests"
              @click="openFolders.tests = !openFolders.tests"
            >
              <component :is="openFolders.tests ? ChevronDown : ChevronRight" :size="12" />
              <component :is="openFolders.tests ? FolderOpen : Folder" :size="13" />
              <span>tests</span>
            </button>
            <button
              v-if="openFolders.tests"
              type="button"
              class="flex w-full cursor-pointer items-center gap-1.5 rounded px-1.5 py-1 pl-6 text-left hover:bg-[var(--bg-subtle)]"
              :class="selectedFile === 'test' ? 'bg-[var(--accent-primary-soft)] font-medium' : ''"
              @click="selectedFile = 'test'"
            >
              <FileCode2 :size="13" class="shrink-0 text-[var(--status-success)]" />
              <span class="min-w-0 flex-1 truncate text-[var(--status-success)]">search.test.ts</span>
              <span class="font-mono text-[10px] font-semibold text-[var(--status-success)]">A</span>
            </button>
          </li>
          <li class="flex items-center gap-1.5 rounded px-1.5 py-1 pl-5 text-[var(--text-muted)]">
            <Folder :size="13" class="shrink-0" />
            <span class="truncate">dist</span>
            <span class="ml-auto text-[10px]">已忽略</span>
          </li>
          <li>
            <button
              type="button"
              class="flex w-full cursor-pointer items-center gap-1.5 rounded px-1.5 py-1 pl-5 text-left hover:bg-[var(--bg-subtle)]"
              :class="
                selectedFile === 'readme'
                  ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
                  : 'text-[var(--text-secondary)]'
              "
              @click="selectedFile = 'readme'"
            >
              <FileText :size="13" class="shrink-0" />
              <span class="truncate">README.md</span>
            </button>
          </li>
        </ul>

        <div
          class="overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-canvas)]"
        >
          <div class="flex items-center gap-1.5 border-b border-[var(--border-default)] px-2.5 py-1.5">
            <span class="min-w-0 flex-1 truncate font-mono text-[11px] text-[var(--text-primary)]">
              {{ currentDirty ? '● ' : '' }}{{ initialFiles[selectedFile].path }}
            </span>
            <button
              v-if="currentDirty"
              type="button"
              class="grid size-6 cursor-pointer place-items-center rounded text-[var(--text-muted)] hover:bg-[var(--bg-subtle)]"
              title="还原示例内容"
              aria-label="还原示例内容"
              @click="resetCurrentFile"
            >
              <RefreshCw :size="12" />
            </button>
            <button
              type="button"
              class="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-md bg-[var(--accent-primary)] px-2 py-1 text-[11px] font-medium text-[var(--accent-primary-foreground)] disabled:cursor-default disabled:opacity-45"
              :disabled="!currentDirty"
              @click="saveCurrentFile"
            >
              <Save :size="11" />保存
            </button>
          </div>
          <textarea
            v-model="fileDrafts[selectedFile]"
            :aria-label="`编辑 ${initialFiles[selectedFile].path}`"
            spellcheck="false"
            :wrap="mobile ? 'soft' : 'off'"
            rows="9"
            class="block w-full resize-y bg-[var(--bg-canvas)] p-2.5 font-mono text-[11px] leading-relaxed text-[var(--text-primary)] outline-none focus:ring-1 focus:ring-[var(--accent-primary)] focus:ring-inset"
            @input="savedNotice = ''"
            @keydown.ctrl.s.prevent="saveCurrentFile"
            @keydown.meta.s.prevent="saveCurrentFile"
          />
        </div>
        <p class="mt-2 text-[11px] leading-relaxed text-[var(--text-muted)]" role="status">
          {{ savedNotice || '可直接编辑并按 Ctrl/⌘ + S 保存，仅在当前预览内存生效。' }}
        </p>
      </template>

      <template v-else-if="active === 'terminal' && development">
        <div class="mb-2 flex items-center gap-1.5">
          <select
            v-model="activeTerminalId"
            aria-label="当前示例终端"
            class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-[11px]"
          >
            <option v-for="job in terminals" :key="job.id" :value="job.id">
              {{ job.running ? '●' : '○' }} {{ job.label }}
            </option>
          </select>
          <button
            type="button"
            class="inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-md bg-[var(--accent-primary)] px-2 py-1 text-[11px] font-medium text-[var(--accent-primary-foreground)]"
            @click="addTerminal"
          >
            <Plus :size="12" />新终端
          </button>
          <button
            v-if="currentTerminal?.running"
            type="button"
            class="inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-md border border-[var(--status-danger)]/50 px-1.5 py-1 text-[11px] text-[var(--status-danger)]"
            @click="stopCurrentTerminal"
          >
            <Square :size="10" />停止
          </button>
        </div>
        <p class="mb-1.5 truncate font-mono text-[11px] text-[var(--text-muted)]">{{ workDir }}</p>
        <div
          class="min-h-32 max-h-48 overflow-y-auto rounded-lg bg-[var(--terminal-background)] p-2.5 font-mono text-[11px] leading-relaxed text-[var(--terminal-foreground)]"
          aria-live="polite"
        >
          <p
            v-for="(line, i) in currentTerminal?.lines"
            :key="i"
            class="whitespace-pre-wrap break-all"
            :class="{
              'text-[var(--text-muted)]': line.tone === 'muted',
              'text-[var(--status-success)]': line.tone === 'success',
              'text-[var(--status-danger)]': line.tone === 'danger',
            }"
          >
            {{ line.text }}
          </p>
        </div>

        <form class="mt-2 flex gap-1.5" @submit.prevent="runTerminalCommand()">
          <input
            v-model="terminalCommand"
            type="text"
            aria-label="输入示例终端命令"
            placeholder="试试 pnpm test / git status / ls"
            :disabled="!currentTerminal?.running"
            class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1 font-mono text-[11px] outline-none focus:border-[var(--accent-primary)] disabled:opacity-50"
          />
          <button
            type="submit"
            class="shrink-0 cursor-pointer rounded-md border border-[var(--border-default)] px-2 py-1 text-[11px] hover:bg-[var(--bg-subtle)] disabled:opacity-45"
            :disabled="!currentTerminal?.running || !terminalCommand.trim()"
          >
            运行
          </button>
        </form>

        <div class="mt-2 flex flex-wrap gap-1">
          <button
            v-for="key in quickKeys"
            :key="key"
            type="button"
            class="cursor-pointer rounded border border-[var(--border-default)] bg-[var(--bg-surface)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
            @click="pressQuickKey(key)"
          >
            {{ key }}
          </button>
        </div>

        <form class="mt-2.5 flex gap-1.5 border-t border-[var(--border-default)] pt-2.5" @submit.prevent="launchBackground">
          <input
            v-model="bgCommand"
            type="text"
            aria-label="后台命令"
            placeholder="输入后台命令（如 pnpm build）"
            class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1 font-mono text-[11px] outline-none focus:border-[var(--accent-primary)]"
          />
          <button
            type="submit"
            class="shrink-0 cursor-pointer rounded-md border border-[var(--border-default)] px-2 py-1 text-[11px] hover:bg-[var(--bg-subtle)] disabled:opacity-45"
            :disabled="!bgCommand.trim()"
          >
            后台运行
          </button>
        </form>
        <p class="mt-2 text-[11px] leading-relaxed text-[var(--text-muted)]">
          预览仅模拟输出。正式工作区使用 xterm.js 真实终端，收起面板或切设备不终止后台任务。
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
