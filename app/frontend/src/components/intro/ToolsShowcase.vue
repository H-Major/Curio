<script setup lang="ts">
import { ref, watch } from 'vue';
import {
  ArrowLeft,
  ChevronDown,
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
  Star,
  Terminal,
} from 'lucide-vue-next';
import { diffLines } from '@/engine/gitPanel';
import { useDisplayText } from '@/lib/displayText';
import AttachmentGlyph from '../attachments/AttachmentGlyph.vue';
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
const changes = diffLines(`@@ -8,5 +8,6 @@
 async function loadMore() {
-  const data = await search(q, page)
-  page += 1
+  if (!cursor) return
+  const data = await search(q, cursor)
+  cursor = data.next_cursor
   results.push(...data.items)
 }`);
const stage = ref<HTMLElement>();
const { pointer, click } = useTourPointer(stage);
const tab = ref<keyof typeof tabs>('files');
const opened = ref(false);
const command = ref('');
const passed = ref(false);
const diff = ref(false);
const starred = ref(false);

function* play() {
  yield 750;
  yield* click('code');
  opened.value = true;
  yield 1800;
  yield* click('terminal');
  tab.value = 'terminal';
  yield 500;
  for (const letter of 'pnpm vitest run search') {
    command.value += letter;
    yield 52;
  }
  yield 500;
  passed.value = true;
  yield 1750;
  yield* click('git');
  tab.value = 'git';
  yield 800;
  yield* click('change');
  diff.value = true;
  yield 2300;
  yield* click('materials');
  tab.value = 'materials';
  yield 900;
  yield* click('star');
  starred.value = true;
  yield 400;
  pointer.target = '';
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
    starred.value = false;
    if (playing) cleanup(playSteps(play()));
  },
  { immediate: true },
);
</script>

<template>
  <div ref="stage" class="stage">
    <div class="computer">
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
        <template v-if="tab === 'files'">
          <div class="tree box">
            <div class="row">
              <ChevronDown :size="14" /><FolderOpen :size="17" />search-ui
              <RefreshCw class="ml-auto" :size="14" />
            </div>
            <div class="row pl-4"><ChevronDown :size="14" /><FolderOpen :size="17" />src</div>
            <div class="row pl-12"><FileCode2 :size="16" />api.ts</div>
            <div data-tour="code" class="row pl-12" :class="{ selected: opened }">
              <FileCode2 :size="16" />search.ts
              <span class="ml-auto text-[var(--status-warning)]">M</span>
            </div>
            <div v-if="!opened" class="row pl-4">
              <ChevronDown :size="14" /><FolderOpen :size="17" />tests
            </div>
            <div v-if="!opened" class="row pl-12"><FileCode2 :size="16" />search.test.ts</div>
          </div>
          <div v-if="opened" class="box code mt-2 font-mono">
            <div class="row mb-2 text-[var(--text-muted)]">
              <FileCode2 :size="16" />src/search.ts
            </div>
            <div><b>async function</b> <em>loadMore</em>() {</div>
            <div>&nbsp; <b>if</b> (!cursor) <b>return</b></div>
            <div>&nbsp; <b>const</b> data = <b>await</b> <em>search</em>(q, cursor)</div>
            <div>&nbsp; cursor = data.next_cursor</div>
            <div>&nbsp; results.<em>push</em>(...data.items)</div>
            <div>}</div>
          </div>
        </template>
        <template v-else-if="tab === 'terminal'">
          <div class="row mb-3">
            <span class="success">●</span>{{ tr('终端') }} 1 <ChevronDown :size="15" />
            <RefreshCw class="ml-auto" :size="15" /><Plus :size="16" />{{ tr('新终端') }}
          </div>
          <div class="box grow font-mono leading-7">
            <span class="prompt">~/search-ui</span> <span class="success">❯ </span>{{ command
            }}<span v-if="!passed" class="cursor" />
            <div v-if="passed" class="mt-4">
              <div>
                <span class="success">✓</span> tests/search.test.ts
                <span class="muted">(3 tests) 18ms</span>
              </div>
              <div class="mt-5">Test Files &nbsp;<span class="success">1 passed</span> (1)</div>
              <div>Tests &nbsp; &nbsp; &nbsp; <span class="success">3 passed</span> (3)</div>
              <div class="muted">Duration &nbsp; &nbsp;412ms</div>
              <div class="mt-5">
                <span class="prompt">~/search-ui</span> <span class="success">❯ </span
                ><span class="cursor" />
              </div>
            </div>
          </div>
        </template>
        <template v-else-if="tab === 'git'">
          <div v-if="!diff" class="space-y-4">
            <div class="row">
              <GitBranch :size="16" />main <ChevronDown :size="15" /><RefreshCw
                :size="15"
                class="ml-auto"
              />
            </div>
            <div class="box">
              <div class="row muted"><ChevronDown :size="14" />{{ tr('更改') }} (2)</div>
              <div class="row" data-tour="change">
                <FileCode2 :size="16" />src/search.ts
                <span class="ml-auto text-[var(--status-warning)]">M</span>
              </div>
              <div class="row">
                <FileCode2 :size="16" />tests/search.test.ts
                <span class="ml-auto text-[var(--status-warning)]">M</span>
              </div>
            </div>
          </div>
          <template v-else>
            <div class="row mb-4">
              <ArrowLeft :size="17" />
              <div>
                <span class="muted text-xs">{{ tr('未暂存 · 修改') }}</span><br />src/search.ts
              </div>
              <RefreshCw class="ml-auto" :size="15" />
            </div>
            <div class="box patch font-mono">
              <div v-for="(line, index) in changes" :key="index" class="flex" :class="line.kind">
                <span class="muted w-[4ch] shrink-0 text-right">{{ line.before }}</span>
                <span class="muted mr-3 w-[4ch] shrink-0 text-right">{{ line.after }}</span>
                <span class="whitespace-pre-wrap">{{ line.text }}</span>
              </div>
            </div>
          </template>
        </template>
        <template v-else>
          <div class="row muted mb-2 text-xs">
            <span>{{ tr('AI 生成') }} (1)</span><span class="ml-auto">4 {{ tr('份可用') }}</span>
          </div>
          <div class="row file">
            <AttachmentGlyph category="text" badge />
            <span>{{ tr('分页测试报告.md') }}<small>4 KB</small></span>
            <Download class="ml-auto" :size="15" /><Crosshair :size="15" /><Star :size="15" />
          </div>
          <div class="row muted mt-3 text-xs">{{ tr('本次添加') }} (3)</div>
          <div
            v-for="(item, index) in attachments"
            :key="item.name"
            class="row file"
            :class="{ starred: !index && starred }"
          >
            <AttachmentGlyph :category="item.category" badge />
            <span
              >{{ tr(item.name) }}<small>{{ item.size }}</small></span
            >
            <Crosshair class="ml-auto" :size="15" /><Star
              :data-tour="!index ? 'star' : undefined"
              :size="15"
            />
          </div>
        </template>
      </div>
    </div>
    <DemoPointer :pointer="pointer" />
  </div>
</template>

<style scoped>
.stage {
  position: relative;
  width: min(560px, 91%);
  margin: auto;
  padding-block: 10px;
}
.computer {
  display: flex;
  flex-direction: column;
  height: 435px;
  border-radius: 20px;
  background: var(--bg-sidebar);
  border: 1px solid var(--brand-screen-border);
  box-shadow: var(--brand-screen-shadow);
  font-size: 14px;
}
.row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 32px;
}
.tabs {
  padding: 12px;
  gap: 4px;
}
.tabs span {
  padding: 0 10px;
  gap: 6px;
  color: var(--text-secondary);
}
.tabs .selected,
.selected,
.hunk {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}
.tabs span,
.tree .row {
  border-radius: 8px;
}
.content {
  padding: 0 14px 14px;
  flex: 1;
  display: flex;
  flex-direction: column;
}
.box,
.file {
  padding: 12px;
  border: 1px solid var(--border-default);
  border-radius: 12px;
  background: var(--bg-canvas);
}
.tree {
  padding: 6px 10px;
}
.tree .row {
  padding-right: 8px;
}
.code {
  line-height: 1.65;
  padding-top: 6px;
}
.code b {
  color: light-dark(#8b3d9d, #caabff);
  font-weight: 400;
}
.code em,
.prompt {
  color: var(--accent-primary);
  font-style: normal;
}
.muted,
small {
  color: var(--text-muted);
}
small {
  display: block;
}
.cursor {
  display: inline-block;
  width: 8px;
  height: 1em;
  vertical-align: middle;
  background: currentColor;
}
.success,
.add {
  color: var(--status-success);
}
.patch {
  line-height: 2.1;
  padding-inline: 0;
}
.add {
  background: var(--status-success-soft);
}
.remove {
  background: var(--status-danger-soft);
  color: var(--status-danger);
}
.file {
  padding: 8px 12px;
  gap: 14px;
  margin-block: 3px;
}
.starred {
  border-color: var(--accent-primary);
}
.starred > :last-child {
  color: var(--accent-primary);
  fill: currentColor;
}
@media (prefers-reduced-motion: no-preference) {
  .content,
  .code,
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
@container (width < 570px) {
  .tabs span {
    padding: 0 6px;
  }
  .tabs > svg:first-of-type {
    display: none;
  }
  .tabs > svg:last-child {
    margin-left: auto;
  }
  .computer {
    font-size: 13px;
  }
  .patch {
    font-size: 12px;
  }
}
@container (width < 480px) {
  .tabs {
    padding-inline: 10px;
    gap: 2px;
  }
  .tabs span {
    flex: 1;
    justify-content: center;
    white-space: nowrap;
  }
  .tabs span svg {
    display: none;
  }
  .content {
    padding-inline: 9px;
  }
  .patch {
    font-size: 11px;
  }
}
@container (width < 405px) {
  .computer {
    zoom: 0.9;
  }
  .code {
    font-size: 12px;
  }
}
@container (width < 350px) {
  .computer {
    zoom: 0.8;
  }
}
</style>
