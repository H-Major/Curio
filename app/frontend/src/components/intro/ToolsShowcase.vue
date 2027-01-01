<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import {
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  History,
  Square,
  Crosshair,
  Download,
  FileCode2,
  Files,
  FolderOpen,
  FolderTree,
  GitBranch,
  Maximize2,
  PanelRight,
  Plus,
  RefreshCw,
  Check,
  Terminal,
} from 'lucide-vue-next';
import { diffLines } from '@/engine/gitPanel';
import { useDisplayText } from '@/lib/displayText';
import AttachmentGlyph from '../attachments/AttachmentGlyph.vue';
import { initialScene } from './previewTour';
import { pagination } from './conversation';
import DemoWorkspace from './DemoWorkspace.vue';
import DemoSource from './DemoSource.vue';
import DemoPointer from './DemoPointer.vue';
import { useIntroEnglish } from './language';
import { playSteps, useTourPointer } from './tour';

const props = defineProps<{ playing: boolean }>();
const tr = useDisplayText();
const tabs = {
  files: { icon: FolderTree, label: '文件系统' },
  terminal: { icon: Terminal, label: '终端' },
  git: { icon: GitBranch, label: 'Git' },
  materials: { icon: Files, label: '资料' },
};
const attachments = [
  { name: '搜索接口说明.pdf', category: 'pdf', size: '128 KB' },
  { name: '分页交互稿.png', category: 'image', size: '2.4 MB' },
  { name: '搜索测试用例.xlsx', category: 'sheet', size: '36 KB' },
] as const;
const chat = computed(() => ({
  ...initialScene(),
  asked: true,
  sent: true,
  replied: true,
  read: true,
  done: true,
  acknowledgment: tr('好的，我来确认一下。'),
  result: tr(pagination.frontend.result),
}));
const commits = [
  { hash: 'a4231d8', title: '添加加载更多按钮', author: 'Mia' },
  { hash: 'b7695a2', title: '提取搜索请求方法', author: 'Alex' },
  { hash: '5e2c9f4', title: '调整移动端结果列表间距', author: 'Mia' },
  { hash: '84bbdf3', title: '补充搜索框清空测试', author: 'Alex' },
];
const changes = diffLines(`@@ -3,13 +3,14 @@
 export async function find(q: string) {
   const first = await search(q)
   const results = [...first.items]
-  let page = 2
+  let cursor = first.next_cursor

   async function loadMore() {
-    const data = await search(q, page)
-    page += 1
+    if (!cursor) return
+    const data = await search(q, cursor)
+    cursor = data.next_cursor
     results.push(...data.items)
   }

   return { results, loadMore }
 }`);
const stage = ref<HTMLElement>();
const { pointer, click } = useTourPointer(stage);
const tab = ref<keyof typeof tabs>('files');
const opened = ref(false);
const command = ref('');
const passed = ref(false);
const diff = ref(false);
const referenced = ref(false);

function* play() {
  yield 1150;
  yield* click('code');
  opened.value = true;
  pointer.target = '';
  yield 2400;
  yield* click('terminal');
  tab.value = 'terminal';
  yield 500;
  for (const letter of 'pnpm vitest run search --reporter=verbose') {
    command.value += letter;
    yield 52;
  }
  yield 500;
  passed.value = true;
  yield 2500;
  yield* click('git');
  tab.value = 'git';
  yield 1750;
  yield* click('change');
  diff.value = true;
  pointer.target = '';
  yield 3000;
  yield* click('materials');
  tab.value = 'materials';
  pointer.target = '';
  yield 1200;
  yield* click('reference');
  referenced.value = true;
  yield 400;
  pointer.target = '';
  yield 2200;
  yield* click('files');
  pointer.target = '';
  tab.value = 'files';
}

watch(
  [() => props.playing, useIntroEnglish()],
  ([playing], _, cleanup) => {
    pointer.target = '';
    pointer.pressing = false;
    tab.value = 'files';
    opened.value = !playing;
    command.value = '';
    passed.value = false;
    diff.value = false;
    referenced.value = false;
    if (playing) cleanup(playSteps(play()));
  },
  { immediate: true },
);
</script>

<template>
  <div ref="stage" class="stage">
    <div class="computer">
      <DemoWorkspace :scene="chat" paging>
        <template #tools>
          <aside class="sidebar" :class="{ compact: tab === 'materials' }">
            <div class="row tabs">
              <span
                v-for="(item, id) in tabs"
                :key="id"
                class="row"
                :class="{ selected: tab === id }"
                :data-tour="id"
              >
                <component :is="item.icon" :size="16" />{{ tr(item.label) }}
              </span>
              <Maximize2 class="ml-auto" :size="16" /><PanelRight class="mx-2" :size="18" />
            </div>
            <div :key="tab" class="content">
              <div v-if="tab !== 'materials'" class="row muted mb-2 text-xs">
                <FolderOpen :size="15" />/Users/mia/Projects/search-ui
              </div>
              <DemoSource v-if="tab === 'files'" :opened="opened" />
              <template v-else-if="tab === 'terminal'">
                <div class="row mb-2 text-sm">
                  <span class="row select"
                    ><span class="success">●</span>{{ tr('终端') }} 1
                    <ChevronDown class="ml-auto" :size="15"
                  /></span>
                  <RefreshCw :size="15" /><span class="row"
                    ><Plus :size="16" />{{ tr('新终端') }}</span
                  >
                  <span class="row stop"><Square :size="12" />{{ tr('停止') }}</span>
                </div>
                <div class="terminal grow font-mono">
                  <span class="prompt">~/search-ui</span> <span class="success">❯ </span>git status
                  --short
                  <div class="pl-2"><span class="modified">M</span> src/search.ts</div>
                  <div class="pl-2 mb-4"><span class="modified">M</span> tests/search.test.ts</div>
                  <span class="prompt">~/search-ui</span> <span class="success">❯ </span>{{ command
                  }}<span v-if="!passed" class="cursor" />
                  <div v-if="passed" class="mt-4">
                    <div class="mb-3">
                      <span class="run">RUN</span>
                      <span class="text-slate-400">v3.2.7</span> /Users/mia/Projects/search-ui
                    </div>
                    <div>
                      <span class="success">✓</span> tests/search.test.ts
                      <span class="text-slate-400">(3 tests) 18ms</span>
                    </div>
                    <div class="pl-4"><span class="success">✓</span> loads the first page</div>
                    <div class="pl-4"><span class="success">✓</span> uses the next cursor</div>
                    <div class="pl-4"><span class="success">✓</span> stops at the last page</div>
                    <div class="mt-4">
                      Test Files &nbsp;<span class="success">1 passed</span> (1)
                    </div>
                    <div>Tests &nbsp; &nbsp; &nbsp; <span class="success">3 passed</span> (3)</div>
                    <div class="text-slate-400">Duration &nbsp; &nbsp;412ms</div>
                    <div class="mt-4">
                      <span class="prompt">~/search-ui</span> <span class="success">❯ </span
                      ><span class="cursor" />
                    </div>
                  </div>
                </div>
              </template>
              <template v-else-if="tab === 'git'">
                <div v-if="!diff">
                  <div class="row pb-3">
                    <ChevronRight :size="15" />{{ tr('工作树') }} <span class="muted">1</span>
                    <span class="row select">main <ChevronDown class="ml-auto" :size="15" /></span>
                    <RefreshCw :size="16" />
                  </div>
                  <div class="row my-2">
                    <ChevronDown :size="15" />{{ tr('更改') }} <span class="muted">2</span>
                  </div>
                  <div
                    v-for="folder in ['src', 'tests']"
                    :key="folder"
                    class="row px-2"
                    :data-tour="folder === 'src' ? 'change' : undefined"
                  >
                    <FileCode2 :size="16" />{{ folder === 'src' ? 'search.ts' : 'search.test.ts' }}
                    <span class="muted text-xs">{{ folder }}</span>
                    <span class="ml-auto modified">M</span>
                  </div>
                  <div class="row mt-4 mb-2 border-t border-[var(--border-default)] pt-3">
                    <ChevronDown :size="15" /><History :size="16" />{{ tr('提交历史') }}
                  </div>
                  <div v-for="item in commits" :key="item.hash" class="commit">
                    {{ tr(item.title) }}
                    <div class="row muted text-xs">
                      <code class="text-[var(--accent-primary)]">{{ item.hash }}</code
                      >{{ item.author }}
                    </div>
                  </div>
                </div>
                <template v-else>
                  <div class="row mb-4">
                    <ArrowLeft :size="17" />
                    <div>
                      <span class="muted text-xs">{{
                        tr('未暂存 · 修改')
                      }}</span><br />src/search.ts
                    </div>
                    <RefreshCw class="ml-auto" :size="15" />
                  </div>
                  <div class="patch font-mono">
                    <div
                      v-for="(line, index) in changes"
                      :key="index"
                      class="flex"
                      :class="line.kind"
                    >
                      <span class="muted w-[4ch] shrink-0 text-right">{{ line.before }}</span>
                      <span class="muted mr-3 w-[4ch] shrink-0 text-right">{{ line.after }}</span>
                      <span class="whitespace-pre-wrap">{{ line.text }}</span>
                    </div>
                  </div>
                </template>
              </template>
              <template v-else>
                <div class="row muted mb-2 text-xs">
                  <span>{{ tr('AI 生成') }} (1)</span
                  ><span class="ml-auto">5 {{ tr('份可用') }}</span>
                </div>
                <div class="file-card">
                  <AttachmentGlyph category="text" badge />
                  <span>{{ tr('分页测试报告.md') }}<small>4 KB</small></span>
                  <Download class="ml-auto" :size="15" /><Crosshair :size="15" /><Plus :size="15" />
                </div>
                <div class="row muted mt-3 text-xs">{{ tr('本次添加') }} (3)</div>
                <div
                  v-for="(item, index) in attachments"
                  :key="item.name"
                  class="file-card"
                  :class="{ referenced: !index && referenced }"
                >
                  <AttachmentGlyph :category="item.category" badge />
                  <span
                    >{{ tr(item.name) }}<small>{{ item.size }}</small></span
                  >
                  <Crosshair class="ml-auto" :size="15" /><component
                    :is="!index && referenced ? Check : Plus"
                    :data-tour="!index ? 'reference' : undefined"
                    :size="15"
                  />
                </div>
                <div class="row muted mt-3 text-xs">{{ tr('上文带入') }} (1)</div>
                <div class="file-card">
                  <AttachmentGlyph category="text" badge />
                  <span>{{ tr('搜索页需求.md') }}<small>8 KB</small></span>
                  <Crosshair class="ml-auto" :size="15" /><Plus :size="15" />
                </div>
              </template>
            </div>
          </aside>
        </template>
      </DemoWorkspace>
    </div>
    <DemoPointer :pointer="pointer" />
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  height: clamp(460px, 100svh - 115px, 632px);
  overflow: hidden;
  mask-image:
    linear-gradient(to right, transparent, black 24%), linear-gradient(black 83%, transparent);
  mask-composite: intersect;
}
.computer {
  display: flex;
  position: absolute;
  top: 18px;
  right: 4%;
  width: 1480px;
  height: 690px;
  overflow: hidden;
  background: var(--bg-canvas);
  border: 1px solid var(--brand-screen-border);
  border-radius: 20px;
  box-shadow: var(--brand-screen-shadow);
}
.computer :deep(.pane) {
  opacity: 0.64;
  max-width: 550px;
  margin-left: auto;
  padding: 20px 12px;
}
.sidebar {
  display: flex;
  flex-direction: column;
  width: min(76cqi, 750px);
  flex-shrink: 0;
  background: var(--bg-sidebar);
  font-size: 14px;
  container-type: inline-size;
}
.compact {
  width: min(70cqi, 420px);
}
.row {
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: 32px;
}
.tabs {
  padding: 10px 12px 4px;
  gap: 4px;
}
.tabs span {
  padding: 0 10px;
  gap: 6px;
  border-radius: 8px;
  color: var(--text-secondary);
}
.tabs .selected,
.hunk {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}
.content {
  padding: 0 14px 14px;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.select {
  flex: 1;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
}
.muted,
small {
  color: var(--text-muted);
}
small {
  display: block;
}
.modified {
  color: var(--status-warning);
}
.terminal {
  background: var(--terminal-background);
  color: var(--terminal-foreground);
  border-radius: 10px;
  padding: 16px;
  line-height: 1.65;
}
.prompt {
  color: var(--terminal-cursor);
}
.run {
  color: #10141c;
  background: #99c5ff;
  padding: 1px 6px;
  border-radius: 3px;
}
.cursor {
  display: inline-block;
  width: 8px;
  height: 1em;
  vertical-align: middle;
  background: currentColor;
}
.success {
  color: #63ce9d;
}
.commit {
  position: relative;
  padding-left: 1rem;
  margin-left: 0.75rem;
  border-left: 1px solid var(--border-default);
  font-size: 13px;
  padding-block: 6px;
}
.commit::before {
  content: '';
  position: absolute;
  left: -4.5px;
  top: 12px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent-primary);
}
.patch {
  line-height: 1.8;
  padding-block: 8px;
  border: 1px solid var(--border-default);
  border-radius: 10px;
  background: var(--bg-canvas);
}
.add {
  background: var(--status-success-soft);
  color: var(--status-success);
}
.remove {
  background: var(--status-danger-soft);
  color: var(--status-danger);
}
.file-card {
  margin-block: 3px;
  font-size: 13px;
}
.referenced {
  border-color: var(--accent-primary);
}
.referenced > :last-child {
  color: var(--accent-primary);
}
@media (prefers-reduced-motion: no-preference) {
  .sidebar {
    transition: width 450ms var(--ease-standard);
  }
  .content,
  .patch {
    animation: open 260ms ease-out;
  }
}
@keyframes open {
  from {
    opacity: 0.2;
    transform: translateY(6px);
  }
}
@container (width < 850px) {
  .stage {
    mask-image:
      linear-gradient(to right, transparent, black 12%), linear-gradient(black 85%, transparent);
  }
  .sidebar {
    width: 85cqi;
  }
  .compact {
    width: min(74cqi, 420px);
  }
}
@container (width < 650px) {
  .stage {
    mask-image: linear-gradient(black 86%, transparent);
  }
  .sidebar {
    width: 94cqi;
  }
  .compact {
    width: min(94cqi, 420px);
  }
}
@container (width < 500px) {
  .tabs {
    gap: 1px;
    padding-inline: 6px;
    font-size: 12px;
  }
  .tabs span {
    padding: 0 6px;
    white-space: nowrap;
  }
  .tabs > svg:first-of-type {
    display: none;
  }
  .tabs > svg:last-child {
    margin-left: auto;
  }
  .patch {
    font-size: 12px;
  }
  .content {
    padding-inline: 10px;
  }
  .terminal {
    padding: 10px;
    font-size: 12px;
  }
}
@container (width < 398px) {
  .tabs span svg,
  .stop {
    display: none;
  }
  .tabs span {
    padding-inline: 7px;
  }
  .patch {
    font-size: 11px;
  }
  .patch > div > span:last-child {
    overflow-wrap: anywhere;
  }
}
</style>
