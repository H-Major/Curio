<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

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
  Square,
  Terminal,
  X,
} from 'lucide-vue-next';
import FileDocument from '../development/FileDocument.vue';
import type { DemoFile } from './conversation';
import DemoMaterials from './DemoMaterials.vue';
import DemoGitPanel from './DemoGitPanel.vue';

const tr = useDisplayText();

export type DemoRightTab = 'files' | 'terminal' | 'git' | 'materials';
export type DemoFileKey = 'search' | 'test' | 'readme';

const props = defineProps<{
  mobile: boolean;
  development: boolean;
  workDir?: string;
  files: DemoFile[];
  requestedFile?: { key: DemoFileKey; seq: number };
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

type FileKey = DemoFileKey;
const selectedFile = ref<FileKey>('search');
const openFolders = ref({ src: true, tests: true });
watch(
  () => props.requestedFile,
  (target) => {
    if (!target) return;
    if (target.key === 'search') openFolders.value.src = true;
    if (target.key === 'test') openFolders.value.tests = true;
    selectedFile.value = target.key;
  },
  { immediate: true },
);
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
    get code() {
      return `it('ignores stale response after newer input', async () => {
  const first = runSearch('${tr('笔')}')
  const second = runSearch('${tr('笔记本')}')
  expect(await first).toBeNull()
  expect(await second).toEqual(['${tr('笔记本')}'])
})`;
    },
  },
  readme: {
    path: 'README.md',
    get code() {
      return `# search-ui

${tr('输入防抖与请求竞态演示项目。')}

- [x] ${tr('忽略过期的搜索结果')}
- [ ] ${tr('补充输入防抖测试')}`;
    },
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
// Update untouched examples only. Keep both pending and saved visitor edits.
for (const key of ['test', 'readme'] as const) {
  watch(() => initialFiles[key].code, (next, previous) => {
    if (fileDrafts.value[key] === previous && savedFiles.value[key] === previous) {
      fileDrafts.value[key] = savedFiles.value[key] = next;
    }
  });
}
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
    { text: `${tr('（预览模拟输出）已执行：')}${cmd}`, tone: 'muted' },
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
    label: `${tr('终端')} ${nextIndex}`,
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
      { text: `$ ${cmd}  # ${tr('后台运行中')}`, tone: 'muted' },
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
</script>

<template>
  <aside
    :aria-label="tr('会话右侧栏')"
    class="right-sidebar flex min-h-0 shrink-0 flex-col bg-[var(--bg-sidebar)] text-xs text-[var(--text-primary)]"
    :class="
      mobile
        ? 'absolute inset-0 z-20'
        : development
          ? 'w-[300px]'
          : 'w-[268px]'
    "
  >
    <div
      class="flex shrink-0 items-center gap-1 border-b border-[var(--border-default)] px-2"
      :class="mobile ? 'py-2' : 'h-[var(--workspace-header-height)] pr-[var(--right-toggle-space)]'"
    >
      <div
        role="tablist"
        :aria-label="tr('右侧栏选项卡')"
        class="flex min-w-0 flex-1 gap-0.5 overflow-x-auto"
      >
        <button
          v-for="tab in tabs"
          :key="tab.id"
          :data-tour-tab="tab.id"
          role="tab"
          type="button"
          :aria-selected="active === tab.id"
          class="flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-lg px-2 font-medium whitespace-nowrap text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] aria-selected:bg-[var(--accent-primary-soft)] aria-selected:text-[var(--accent-primary)]"
          @click="active = tab.id"
        >
          <component :is="tab.icon" v-if="mobile || !development" :size="14" aria-hidden="true" />
          {{ tr(tab.label) }}
          <span
            v-if="tab.id === 'files' && anyDirty"
            class="size-1.5 rounded-full bg-[var(--accent-primary)]"
            :aria-label="tr('有未保存编辑')"
          />
        </button>
      </div>
      <button
        v-if="mobile"
        type="button"
        class="grid size-8 shrink-0 cursor-pointer place-items-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
        :aria-label="tr('关闭右侧栏')"
        @click="emit('close')"
      >
        <X :size="16" />
      </button>
    </div>

    <div class="min-h-0 flex-1 overflow-y-auto p-3">
      <template v-if="active === 'git' && development">
        <DemoGitPanel :work-dir="workDir" />
      </template>

      <template v-else-if="active === 'files' && development">
        <p class="mb-2 truncate font-mono text-[11px] text-[var(--text-muted)]">{{ workDir }}</p>
        <ul
          class="mb-2.5 space-y-0.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-canvas)]/55 p-1.5 text-xs"
          :aria-label="tr('示例文件树')"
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
            <span class="ml-auto text-[10px]">{{ tr('已忽略') }}</span>
          </li>
          <li>
            <button
              type="button"
              data-tour-file="readme"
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
          class="flex max-h-72 flex-col overflow-hidden rounded-lg border border-[var(--border-default)] bg-[var(--bg-canvas)]"
          data-markdown-theme-swatch="kanagawa"
        >
          <FileDocument
            :key="selectedFile"
            v-model="fileDrafts[selectedFile]"
            demo
            theme="dark"
            markdown-theme="kanagawa"
            :path="initialFiles[selectedFile].path"
            :dirty="currentDirty"
            @update:model-value="savedNotice = ''"
            @reload="resetCurrentFile"
            @save="saveCurrentFile"
          />
        </div>
        <p class="mt-2 text-[11px] leading-relaxed text-[var(--text-muted)]" role="status">
          {{ tr(savedNotice) || tr('可编辑源码或勾选 README.md 中的任务。保存只在当前预览中生效。') }}
        </p>
      </template>

      <template v-else-if="active === 'terminal' && development">
        <div class="mb-2 flex items-center gap-1.5">
          <select
            v-model="activeTerminalId"
            :aria-label="tr('当前示例终端')"
            class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 text-[11px]"
          >
            <option v-for="job in terminals" :key="job.id" :value="job.id">
              {{ job.running ? '●' : '○' }} {{ tr(job.label) }}
            </option>
          </select>
          <button
            type="button"
            class="inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-md bg-[var(--accent-primary)] px-2 py-1 text-[11px] font-medium text-[var(--accent-primary-foreground)]"
            @click="addTerminal"
          >
            <Plus :size="12" />{{ tr('新终端') }}
          </button>
          <button
            v-if="currentTerminal?.running"
            type="button"
            class="inline-flex shrink-0 cursor-pointer items-center gap-0.5 rounded-md border border-[var(--status-danger)]/50 px-1.5 py-1 text-[11px] text-[var(--status-danger)]"
            @click="stopCurrentTerminal"
          >
            <Square :size="10" />{{ tr('停止') }}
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
            {{ tr(line.text) }}
          </p>
        </div>

        <form class="mt-2 flex gap-1.5" @submit.prevent="runTerminalCommand()">
          <input
            v-model="terminalCommand"
            type="text"
            :aria-label="tr('输入示例终端命令')"
            :placeholder="tr('试试 pnpm test / git status / ls')"
            :disabled="!currentTerminal?.running"
            class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1 font-mono text-[11px] outline-none focus:border-[var(--accent-primary)] disabled:opacity-50"
          />
          <button
            type="submit"
            class="shrink-0 cursor-pointer rounded-md border border-[var(--border-default)] px-2 py-1 text-[11px] hover:bg-[var(--bg-subtle)] disabled:opacity-45"
            :disabled="!currentTerminal?.running || !terminalCommand.trim()"
          >
            {{ tr('运行') }}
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
            :aria-label="tr('后台命令')"
            :placeholder="tr('输入后台命令（如 pnpm build）')"
            class="min-w-0 flex-1 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1 font-mono text-[11px] outline-none focus:border-[var(--accent-primary)]"
          />
          <button
            type="submit"
            class="shrink-0 cursor-pointer rounded-md border border-[var(--border-default)] px-2 py-1 text-[11px] hover:bg-[var(--bg-subtle)] disabled:opacity-45"
            :disabled="!bgCommand.trim()"
          >
            {{ tr('后台运行') }}
          </button>
        </form>
        <p class="mt-2 text-[11px] leading-relaxed text-[var(--text-muted)]">
          {{ tr('预览仅模拟输出。正式工作区使用 xterm.js 真实终端，收起面板或切设备不终止后台任务。') }}
        </p>
      </template>

      <template v-else>
        <DemoMaterials :files="files" />
        <p class="mt-3 text-[11px] leading-relaxed text-[var(--text-muted)]">
          {{ tr('后续修改同名文件时，从旧回答下载的仍是当时的版本。') }}
        </p>
      </template>
    </div>
  </aside>
</template>
