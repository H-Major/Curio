<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';

import { computed, ref, watch } from 'vue';
import {
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsLeft,
  Copy,
  CornerUpLeft,
  Ellipsis,
  FileCode2,
  Files,
  Folder,
  FolderCode,
  FolderOpen,
  FolderPlus,
  FolderTree,
  GitBranch,
  GitBranchPlus,
  List,
  ListTree,
  Mic,
  Plus,
  Pointer,
  RefreshCw,
  Route,
  Save,
  Square,
  SquareTerminal,
  Terminal,
  Upload,
  X,
} from 'lucide-vue-next';
import ChangedFiles from '@/components/development/ChangedFiles.vue';
import FileDocument from '@/components/development/FileDocument.vue';
import ComposerDirectoryButton from '@/components/workspace/ComposerDirectoryButton.vue';
import VoiceInputStatus from '@/components/workspace/VoiceInputStatus.vue';
import DemoGitPanel from './DemoGitPanel.vue';
import MaterialsShowcase from './MaterialsShowcase.vue';
import PanoramaIcon from '@/components/workspace/PanoramaIcon.vue';

const tr = useDisplayText();

export type IntroFeature =
  | 'directory'
  | 'files'
  | 'terminal'
  | 'guidance'
  | 'git'
  | 'materials'
  | 'voice'
  | 'panorama'
  | 'tabs';
defineEmits<{ tryFeature: [feature: IntroFeature] }>();

const initialMarkdown = computed(() => `# search-ui

> ${tr('300 ms 防抖 + 递增序号校验，避免旧请求覆盖新输入。')}

## ${tr('验收清单')}

- [x] ${tr('忽略过期的搜索结果')}（\`src/search.ts\`）
- [ ] ${tr('补充输入防抖单测')}（\`tests/search.test.ts\`）
- [ ] ${tr('核对按回车立即搜索与拼音组词')}

| ${tr('场景')} | ${tr('预期行为')} |
| --- | --- |
| ${tr('连续输入')} | ${tr('取消前序请求，仅保留最新结果')} |
| ${tr('按下回车')} | ${tr('跳过防抖等待，立即触发查询')} |`);
const markdownManual = ref(false);
const markdownSaved = ref(initialMarkdown.value);
const markdownDraft = ref(initialMarkdown.value);
watch(initialMarkdown, (next, previous) => {
  if (markdownDraft.value === previous && markdownSaved.value === previous) {
    markdownDraft.value = markdownSaved.value = next;
  }
});
const markdownDirty = computed(() => markdownDraft.value !== markdownSaved.value);
function updateMarkdown(value: string) {
  markdownManual.value = true;
  markdownDraft.value = value;
}
function saveMarkdown() {
  if (!markdownDirty.value) return;
  markdownSaved.value = markdownDraft.value;
}
function resetMarkdown() {
  markdownDraft.value = markdownSaved.value;
}

const sampleDirectories = [
  { name: 'api-gateway', active: false },
  { name: 'docs-site', active: false },
  { name: 'search-ui', active: true },
];

const voiceQuestion = '回车能直接搜索吗？';
const sampleLevels = [
  0.22, 0.36, 0.62, 0.45, 0.78, 0.55, 0.34, 0.72, 0.88, 0.5, 0.4, 0.66, 0.84, 0.52, 0.38, 0.74, 0.6,
  0.42, 0.8, 0.48, 0.35, 0.65, 0.44, 0.28,
];

const editorLines = [
  { n: 1, text: 'let seq = 0' },
  { n: 2, text: 'let controller: AbortController | null = null' },
  { n: 3, text: '' },
  { n: 4, text: 'export async function runSearch(query: string) {' },
  { n: 5, text: '  controller?.abort()' },
  { n: 6, text: '  if (!query.trim()) return []' },
  { n: 7, text: '  const current = ++seq' },
  { n: 8, text: '  controller = new AbortController()' },
  { n: 9, text: '  const res = await fetch(`/api/search?q=${query}`, {' },
  { n: 10, text: '    signal: controller.signal,' },
  { n: 11, text: '  })' },
  { n: 12, text: '  return current === seq ? res.json() : null' },
  { n: 13, text: '}' },
];

const tabExamples = [
  { title: '搜索优化', depth: 0, time: '09:00', expanded: true },
  { title: '防抖与节流', depth: 1, time: '09:12', expanded: true },
  { title: '拼音组词', depth: 2, time: '09:52', active: true },
  { title: '鼠标粘贴', depth: 2, time: '09:32' },
  { title: '等待时间', depth: 2, time: '09:24', expanded: true },
  { title: '回车搜索', depth: 3, time: '09:46' },
  { title: '请求竞态', depth: 1, time: '09:18', expanded: false },
];
const recentTabs = [...tabExamples].sort((a, b) => b.time.localeCompare(a.time));

const quickKeys = ['Ctrl+C', 'Tab', 'Esc', '↑', '↓', 'Enter'];
</script>

<template>
  <div class="showcase-list">
    <!-- 1. 文件系统 / 文本编辑器与可交互 Markdown -->
    <article
      id="feature-editor"
      class="showcase-row branches"
      aria-labelledby="feature-editor-title"
    >
      <div class="col-span-full">
        <p class="eyebrow">
          <FolderTree :size="15" aria-hidden="true" />
          {{ tr('文件系统 / 文本编辑器') }}
        </p>
        <h3 id="feature-editor-title" class="feature-title">{{ tr('编辑代码与可交互 Markdown') }}</h3>
        <p class="feature-description">
          {{ tr('在文件树里按颜色找到改动，直接编辑源码，或在 Markdown 预览里勾选任务、切换源码。按 Ctrl/⌘ + S 保存到项目目录。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'files')">
          {{ tr('在预览中体验文件编辑器') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div class="editor-subpanel">
        <h4 class="text-base font-semibold tracking-tight text-white">{{ tr('Git 着色文件树与代码编辑') }}</h4>
        <div data-scene class="showcase-panel flex-1" aria-hidden="true">
          <div class="panel-header">
            <ChevronsLeft :size="15" class="shrink-0 text-[var(--text-muted)]" />
            <div class="panel-tabs">
              <span class="panel-tab active"><FolderTree :size="13" />{{ tr('文件系统') }}</span>
              <span class="panel-tab"><Terminal :size="13" />{{ tr('终端') }}</span>
              <span class="panel-tab"><GitBranch :size="13" />Git</span>
              <span class="panel-tab"><Files :size="13" />{{ tr('资料') }}</span>
            </div>
            <X :size="14" class="ml-auto shrink-0 text-[var(--text-muted)]" />
          </div>

          <div class="editor-grid">
            <div class="tree-pane">
              <div
                class="mb-2 flex items-center justify-between px-1 text-[11px] text-[var(--text-muted)]"
              >
                <span>{{ tr('项目文件') }}</span>
                <RefreshCw :size="11" />
              </div>
              <div class="tree-item text-[var(--status-warning)]">
                <ChevronDown :size="11" class="shrink-0" />
                <FolderOpen :size="13" class="shrink-0" />
                <span class="truncate">src</span>
              </div>
              <div class="tree-item active pl-5 text-[var(--status-warning)]">
                <FileCode2 :size="13" class="shrink-0" />
                <span class="min-w-0 flex-1 truncate">search.ts</span>
                <span class="font-mono text-[10px] font-semibold">M</span>
              </div>
              <div class="tree-item pl-5 text-[var(--text-secondary)]">
                <FileCode2 :size="13" class="shrink-0" />
                <span class="truncate">format.ts</span>
              </div>
              <div class="tree-item mt-0.5 text-[var(--status-success)]">
                <ChevronDown :size="11" class="shrink-0" />
                <FolderOpen :size="13" class="shrink-0" />
                <span class="truncate">tests</span>
              </div>
              <div class="tree-item pl-5 text-[var(--status-success)]">
                <FileCode2 :size="13" class="shrink-0" />
                <span class="min-w-0 flex-1 truncate">search.test.ts</span>
                <span class="font-mono text-[10px] font-semibold">A</span>
              </div>
              <div class="tree-item mt-0.5 text-[var(--text-muted)]">
                <ChevronRight :size="11" class="shrink-0" />
                <Folder :size="13" class="shrink-0" />
                <span class="truncate">dist</span>
              </div>
              <div class="tree-item pl-4 text-[var(--text-secondary)]">
                <FileCode2 :size="13" class="shrink-0" />
                <span class="truncate">README.md</span>
              </div>
            </div>

            <div class="editor-pane">
              <div
                class="flex items-center gap-2 border-b border-[var(--border-default)] px-3 py-2 text-xs"
              >
                <span class="truncate font-mono text-[var(--text-primary)]">● src/search.ts</span>
                <RefreshCw :size="12" class="ml-auto shrink-0 text-[var(--text-muted)]" />
                <Save :size="13" :stroke-width="1.75" class="shrink-0 text-[var(--text-secondary)]" />
              </div>
              <div class="code-body">
                <div
                  v-for="line in editorLines"
                  :key="line.n"
                  class="code-line"
                  :style="{ '--step': line.n }"
                >
                  <span class="line-no">{{ line.n }}</span>
                  <span class="line-text">{{ line.text || ' ' }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="editor-subpanel">
        <h4 class="text-base font-semibold tracking-tight text-white">{{ tr('可交互 Markdown 预览') }}</h4>
        <div
          class="showcase-panel markdown-stage flex flex-1 flex-col"
          data-scene
          :class="{ 'demo-tasks': !markdownManual }"
          @pointerdown.capture="markdownManual = true"
          @focusin="markdownManual = true"
          data-markdown-theme-swatch="kanagawa"
          role="region"
          :aria-label="tr('可交互 Markdown 演示')"
        >
          <FileDocument
            :model-value="markdownDraft"
            demo
            theme="dark"
            markdown-theme="kanagawa"
            path="README.md"
            :dirty="markdownDirty"
            @update:model-value="updateMarkdown"
            @reload="resetMarkdown"
            @save="saveMarkdown"
          />
        </div>
      </div>
    </article>

    <!-- 2. 交互终端 -->
    <article id="feature-terminal" class="showcase-row" aria-labelledby="feature-terminal-title">
      <div class="showcase-copy">
        <p class="eyebrow">
          <Terminal :size="15" aria-hidden="true" />
          {{ tr('交互终端') }}
        </p>
        <h3 id="feature-terminal-title" class="feature-title">{{ tr('让长任务在后台运行') }}</h3>
        <p class="feature-description">
          {{ tr('开多个终端同时跑服务、做测试。长任务放到后台，换到手机也能接着看输出。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'terminal')">
          {{ tr('在预览中体验终端') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div data-scene class="showcase-panel" aria-hidden="true">
        <div class="panel-header">
          <div class="panel-tabs">
            <span class="panel-tab"><FolderTree :size="13" />{{ tr('文件系统') }}</span>
            <span class="panel-tab active"><Terminal :size="13" />{{ tr('终端') }}</span>
            <span class="panel-tab"><GitBranch :size="13" />Git</span>
            <span class="panel-tab"><Files :size="13" />{{ tr('资料') }}</span>
          </div>
          <X :size="14" class="ml-auto shrink-0 text-[var(--text-muted)]" />
        </div>

        <div class="space-y-2.5 p-3">
          <div class="flex flex-wrap items-center gap-1.5 text-xs">
            <span
              class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[var(--text-primary)]"
            >
              {{ tr('● 终端 1') }}
            </span>
            <span class="grid size-7 place-items-center rounded-md text-[var(--text-muted)]">
              <RefreshCw :size="13" />
            </span>
            <span
              class="inline-flex items-center gap-1 rounded-md bg-[var(--accent-primary)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--accent-primary-foreground)]"
            >
              <Plus :size="12" />{{ tr('新终端') }}
            </span>
            <span
              class="inline-flex items-center gap-1 rounded-md border border-[var(--status-danger)]/50 px-2.5 py-1.5 text-[11px] text-[var(--status-danger)]"
            >
              <Square :size="10" />{{ tr('停止') }}
            </span>
          </div>

          <p class="truncate font-mono text-[11px] text-[var(--text-muted)]">
            ~/projects/search-ui
          </p>

          <div
            class="shell-output rounded-lg bg-[var(--terminal-background)] p-3 font-mono text-xs leading-relaxed text-[var(--terminal-foreground)]"
          >
            <p class="text-[var(--text-muted)]">$ <span class="command">pnpm test search</span></p>
            <p class="mt-1.5 text-[var(--status-success)]">✓ tests/search.test.ts (3 tests) 18ms</p>
            <p class="mt-1 text-[var(--text-muted)]">Test Files 1 passed (1)</p>
            <p class="text-[var(--text-muted)]">Tests 3 passed (3)</p>
            <p class="mt-2 flex items-center gap-1.5">
              <span class="text-[var(--text-muted)]">$</span>
              <span class="inline-block h-3.5 w-2 bg-[var(--terminal-cursor)]" />
            </p>
          </div>

          <div class="flex flex-wrap gap-1.5">
            <span v-for="key in quickKeys" :key="key" class="key-chip">{{ key }}</span>
          </div>

          <div class="flex items-center gap-2 pt-0.5 text-xs">
            <span
              class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] px-2.5 py-1.5 font-mono text-[var(--text-muted)]"
            >
              pnpm dev
            </span>
            <span
              class="shrink-0 rounded-md border border-[var(--border-default)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--text-primary)]"
            >
              {{ tr('后台运行') }}
            </span>
          </div>
        </div>
      </div>
    </article>

    <!-- 3. 会话排队与引导 -->
    <article id="feature-guidance" class="showcase-row" aria-labelledby="feature-guidance-title">
      <div class="showcase-copy">
        <p class="eyebrow">
          <Route :size="15" aria-hidden="true" />
          {{ tr('排队与引导') }}
        </p>
        <h3 id="feature-guidance-title" class="feature-title">{{ tr('生成中也能插话引导') }}</h3>
        <p class="feature-description">
          {{ tr('回答还没结束就能继续发送。点「引导」立刻调整方向，已接收的引导留在当时的回复段落之后，其余问题继续排队。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'guidance')">
          {{ tr('在预览中体验排队与引导') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div data-scene class="showcase-panel guidance-stage" aria-hidden="true">
        <div
          class="flex items-center gap-2 border-b border-[var(--border-default)] px-4 py-2.5 text-xs"
        >
          <span class="font-medium text-[var(--text-primary)]">{{ tr('修复搜索框单测') }}</span>
          <span class="ml-auto truncate font-mono text-[11px] text-[var(--text-muted)]">
            Codex · search-ui
          </span>
        </div>

        <div class="space-y-3 p-4 text-[13px] leading-relaxed">
          <p class="qa-question !mb-0">{{ tr('帮我优化搜索框并加上单测') }}</p>

          <p class="guidance-step text-[var(--text-primary)]" style="--step: 1">
            {{ tr('已给') }} <code class="qa-code">src/search.ts</code> {{ tr('加上 300 ms 防抖，正准备修改相关组件。') }}
          </p>

          <div class="guidance-step ml-auto w-fit max-w-[88%]" style="--step: 2">
            <div class="rounded-[18px] bg-[var(--bg-user-bubble)] px-3.5 py-2">
              <div class="mb-0.5 text-[11px] font-medium text-[var(--accent-primary)]">{{ tr('引导') }}</div>
              <div class="text-[var(--text-primary)]">{{ tr('先别改组件，只补竞态和回车测试') }}</div>
            </div>
          </div>

          <p class="guidance-step text-[var(--text-primary)]" style="--step: 3">
            {{ tr('收到，已跳过组件改动，改为在') }} <code class="qa-code">tests/search.test.ts</code> {{ tr('补齐两项用例。') }}
            <span
              class="ml-1 inline-block size-1.5 rounded-full bg-[var(--accent-primary)] align-middle"
            />
          </p>

          <div class="guidance-step ml-auto flex w-fit max-w-[88%] flex-col items-end gap-1" style="--step: 4">
            <div class="rounded-[18px] bg-[var(--bg-user-bubble)] px-3.5 py-2 text-[var(--text-primary)]">
              {{ tr('顺便检查一下拼音组词场景') }}
            </div>
            <div class="flex items-center gap-2.5 text-[11px] text-[var(--text-muted)]">
              <span>{{ tr('排队中') }}</span>
              <span class="inline-flex items-center gap-0.5 text-[var(--text-secondary)]">
                <Route :size="12" />{{ tr('引导') }}
              </span>
              <span class="inline-flex items-center gap-0.5 text-[var(--text-secondary)]">
                <CornerUpLeft :size="12" />{{ tr('撤回') }}
              </span>
            </div>
          </div>

          <div
            class="flex items-center gap-2 rounded-full border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs"
          >
            <span class="min-w-0 flex-1 truncate text-[var(--text-muted)]">{{ tr('继续输入下一问…') }}</span>
            <span
              class="grid size-6 shrink-0 place-items-center rounded-full border border-[var(--border-default)] text-[var(--text-primary)]"
            >
              <Square :size="9" fill="currentColor" />
            </span>
            <span
              class="grid size-6 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)]"
            >
              <ArrowUp :size="12" :stroke-width="2.5" />
            </span>
          </div>
        </div>
      </div>
    </article>

    <!-- 4. 分支全景图与会话排列 -->
    <article id="feature-branches" class="showcase-row branches" aria-labelledby="branches-title">
      <div class="col-span-full">
        <h3 id="branches-title" class="eyebrow">
          <PanoramaIcon class="h-4 w-4 shrink-0" aria-hidden="true" />
          {{ tr('分支全景图与会话选项卡组织') }}
        </h3>
        <p class="leading-relaxed text-zinc-300">
          {{ tr('在全景图里预览分支，双击进入对话。也可以在侧栏按最近使用时间或分支层级找回会话。') }}
        </p>
      </div>

      <div id="feature-panorama" class="branch-view">
        <h4 class="text-xl font-semibold tracking-tight text-white">
          {{ tr('整棵分支树的脉络，一张图看全') }}
        </h4>
        <div
          data-scene
          class="showcase-panel panorama-stage curio-panorama-grid"
          aria-hidden="true"
        >
          <div class="mb-4 flex items-center justify-between gap-2">
            <div
              class="inline-flex min-w-0 items-center gap-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs shadow-[var(--shadow-popover)]"
            >
              <PanoramaIcon class="h-3.5 w-4 shrink-0 text-[var(--accent-primary)]" />
              <span class="truncate font-semibold text-[var(--text-primary)]">{{ tr('搜索优化') }}</span>
              <span class="shrink-0 text-[var(--text-muted)]">{{ tr('9 个分支') }}</span>
            </div>
            <span
              class="grid size-7 shrink-0 place-items-center rounded-full bg-[var(--bg-surface)] text-[var(--text-secondary)]"
            >
              <X :size="13" />
            </span>
          </div>

          <div class="pb-1">
            <div class="panorama-tree">
              <div class="panorama-col">
                <div class="panorama-node ancestor" style="top: 66px">
                  <span class="truncate">{{ tr('搜索优化') }}</span>
                </div>
              </div>

              <svg viewBox="0 0 36 164" preserveAspectRatio="none" class="h-[164px] w-full">
                <path
                  d="M0 82 C18 82 18 38 36 38"
                  stroke="var(--accent-primary)"
                  stroke-width="1.8"
                  fill="none"
                  vector-effect="non-scaling-stroke"
                />
                <path
                  d="M0 82 C18 82 18 104 36 104"
                  stroke="var(--border-strong)"
                  stroke-width="1.4"
                  fill="none"
                  vector-effect="non-scaling-stroke"
                />
                <path
                  d="M0 82 C18 82 18 148 36 148"
                  stroke="var(--border-strong)"
                  stroke-width="1.4"
                  fill="none"
                  vector-effect="non-scaling-stroke"
                />
              </svg>

              <div class="panorama-col">
                <div class="panorama-node ancestor" style="top: 22px">
                  <span class="truncate">{{ tr('防抖与节流') }}</span>
                </div>
                <div class="panorama-node" style="top: 88px">
                  <span class="truncate">{{ tr('等待时间') }}</span>
                </div>
                <div class="panorama-node" style="top: 132px">
                  <span class="truncate">{{ tr('请求竞态') }}</span>
                  <span class="panorama-count">+2</span>
                </div>
              </div>

              <svg viewBox="0 0 36 164" preserveAspectRatio="none" class="h-[164px] w-full">
                <path
                  d="M0 38 C18 38 18 16 36 16"
                  stroke="var(--accent-primary)"
                  stroke-width="1.8"
                  fill="none"
                  vector-effect="non-scaling-stroke"
                />
                <path
                  d="M0 38 C18 38 18 60 36 60"
                  stroke="var(--border-strong)"
                  stroke-width="1.4"
                  fill="none"
                  vector-effect="non-scaling-stroke"
                />
                <path
                  d="M0 104 C18 104 18 104 36 104"
                  stroke="var(--border-strong)"
                  stroke-width="1.4"
                  fill="none"
                  vector-effect="non-scaling-stroke"
                />
              </svg>

              <div class="panorama-col">
                <div class="panorama-node active" style="top: 0px">
                  <span class="truncate">{{ tr('拼音组词') }}</span>
                </div>
                <div class="panorama-node" style="top: 44px">
                  <span class="truncate">{{ tr('鼠标粘贴') }}</span>
                </div>
                <div class="panorama-node" style="top: 88px">
                  <span class="truncate">{{ tr('回车搜索') }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
        <a href="#preview" class="try-link" @click="$emit('tryFeature', 'panorama')">
          {{ tr('在预览中体验全景图') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div id="feature-tabs" class="branch-view">
        <h4 class="text-xl font-semibold tracking-tight text-white">{{ tr('在平铺和树形排列间切换') }}</h4>
        <div data-scene class="showcase-panel tabs-stage" aria-hidden="true">
          <div class="tabs-column">
            <div class="mb-2 flex items-center gap-1.5 text-xs font-medium">
              <ListTree :size="14" class="text-[var(--accent-primary)]" />
              {{ tr('树形排列') }}
            </div>
            <div
              v-for="(tab, index) in tabExamples"
              :key="tab.title"
              class="tab-row"
              :class="{ active: tab.active }"
              :style="{ '--depth': tab.depth, '--step': index }"
            >
              <ChevronDown v-if="tab.expanded" :size="12" />
              <ChevronRight v-else-if="tab.expanded === false" :size="12" />
              <span v-else class="tab-dot" />
              <span class="truncate">{{ tr(tab.title) }}</span>
            </div>
          </div>

          <div class="tabs-column">
            <div class="mb-2 flex items-center gap-1.5 text-xs font-medium">
              <List :size="14" />
              {{ tr('平铺列表') }}
            </div>
            <div
              v-for="(tab, index) in recentTabs"
              :key="tab.title"
              class="tab-row"
              :class="{ active: tab.active }"
              :style="{ '--step': index }"
            >
              <span class="min-w-0 flex-1 truncate">{{ tr(tab.title) }}</span>
              <span class="font-mono text-[10px] text-[var(--text-muted)]">{{ tab.time }}</span>
            </div>
          </div>
        </div>
        <a href="#preview" class="try-link" @click="$emit('tryFeature', 'tabs')">
          {{ tr('在预览中切换树形排列') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>
    </article>

    <!-- 4. 本地语音输入 -->
    <article id="feature-voice" class="showcase-row" aria-labelledby="feature-voice-title">
      <div class="showcase-copy">
        <p class="eyebrow">
          <Mic :size="15" aria-hidden="true" />
          {{ tr('本地语音输入') }}
        </p>
        <h3 id="feature-voice-title" class="feature-title">{{ tr('一边说，一边看转写结果') }}</h3>
        <p class="feature-description">
          {{ tr('在你的电脑上用 CPU 本地转文字，无需显卡，每次最长两分钟。松手填入文字，上滑取消，右滑松手直接发送。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'voice')">
          {{ tr('在预览中体验语音输入') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div data-scene class="showcase-panel voice-stage" aria-hidden="true">
        <div class="voice-chat grid gap-4 pb-5 text-sm">
          <p class="voice-question justify-self-end rounded-2xl bg-[var(--bg-surface)] px-4 py-2.5">
            {{ tr(voiceQuestion) }}
          </p>
          <div class="grid items-center px-2">
            <span
              class="replying col-start-1 row-start-1 flex items-center gap-2 text-[var(--text-secondary)]"
            >
              <i class="size-2 rounded-full bg-[var(--accent-primary)]" />{{ tr('回复中') }}
            </span>
            <span class="voice-answer col-start-1 row-start-1">{{ tr('可以…') }}</span>
          </div>
        </div>
        <div class="voice-composer flex items-end gap-2">
          <div class="grid min-w-0 flex-1 px-1">
            <span
              class="voice-idle col-start-1 row-start-1 flex h-9 items-center self-end text-sm text-[var(--text-muted)]"
              >{{ tr('按住说话') }}</span
            >
            <div class="recording col-start-1 row-start-1 min-w-0">
              <p class="dictation w-fit whitespace-nowrap text-sm">{{ tr(voiceQuestion) }}</p>
              <div class="mt-2 flex items-center gap-2">
                <span class="grid size-9 shrink-0 place-items-center text-[var(--text-primary)]">
                  <X :size="22" :stroke-width="1.9" />
                </span>
                <VoiceInputStatus
                  class="flex-1"
                  phase="recording"
                  :seconds="0"
                  :levels="sampleLevels"
                  :slipping="false"
                >
                  <template #timer>
                    <span class="h-4 shrink-0 overflow-hidden leading-4 tabular-nums">
                      <span class="voice-seconds block">00:00<br />00:01<br />00:02</span>
                    </span>
                  </template>
                </VoiceInputStatus>
              </div>
            </div>
          </div>
          <span
            class="voice-mic relative grid size-9 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)]"
          >
            <Mic class="voice-idle col-start-1 row-start-1" :size="19" />
            <Square class="recording col-start-1 row-start-1" :size="14" fill="currentColor" />
            <Pointer
              class="finger absolute top-1/2 left-1/2 fill-white text-black"
              :size="31"
              :stroke-width="1.4"
            />
          </span>
        </div>
      </div>
    </article>

    <!-- 5. 在本机目录中工作 -->
    <article id="feature-directory" class="showcase-row" aria-labelledby="feature-directory-title">
      <div class="showcase-copy">
        <p class="eyebrow">
          <FolderCode :size="15" aria-hidden="true" />
          {{ tr('在本机目录中工作') }}
        </p>
        <h3 id="feature-directory-title" class="feature-title">{{ tr('直接打开本机项目') }}</h3>
        <p class="feature-description">
          {{ tr('选好工作目录，Agent 就能使用本机的开发环境，无需上传或复制仓库。绑定后，输入框上方显示项目与目录名，点一下直达开发工具，改动文件独立展示。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'directory')">
          {{ tr('在预览中查看开发项目') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div data-scene class="showcase-panel directory-stage" aria-hidden="true">
        <div class="directory-card">
          <div
            class="flex items-start justify-between gap-2 border-b border-[var(--border-default)] px-3 py-2"
          >
            <div>
              <p class="text-[12px] font-semibold text-[var(--text-primary)]">{{ tr('选择工作目录') }}</p>
              <p class="text-[11px] text-[var(--text-muted)]">{{ tr('本机目录 · Windows / Linux / WSL2') }}</p>
            </div>
            <Check :size="13" class="mt-0.5 shrink-0 text-[var(--status-success)]" />
          </div>

          <div class="space-y-1.5 p-2.5">
            <div class="flex items-center gap-1 text-[var(--text-secondary)]">
              <span class="grid size-5 shrink-0 place-items-center rounded-md">
                <ArrowUp :size="12" />
              </span>
              <span
                class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-canvas)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-primary)]"
              >
                ~/projects
              </span>
              <span class="grid size-5 shrink-0 place-items-center rounded-md">
                <ArrowRight :size="12" />
              </span>
              <span class="grid size-5 shrink-0 place-items-center rounded-md">
                <FolderPlus :size="12" />
              </span>
            </div>

            <ul class="space-y-0.5 text-[11px]">
              <li
                v-for="dir in sampleDirectories"
                :key="dir.name"
                class="flex items-center gap-2 rounded-md px-2 py-1"
                :class="
                  dir.active
                    ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--text-primary)]'
                    : 'text-[var(--text-secondary)]'
                "
              >
                <Folder
                  :size="13"
                  class="shrink-0"
                  :class="
                    dir.active ? 'text-[var(--accent-primary)]' : 'text-[var(--text-secondary)]'
                  "
                />
                <span class="min-w-0 flex-1 truncate font-mono">{{ dir.name }}</span>
                <Check v-if="dir.active" :size="12" class="shrink-0 text-[var(--accent-primary)]" />
              </li>
            </ul>
          </div>
        </div>

        <div
          class="directory-workspace mt-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-sidebar)] p-2.5 text-xs"
        >
          <div class="flex flex-wrap items-center gap-1.5 border-b border-[var(--border-default)] pb-2">
            <span class="inline-flex items-center gap-1 font-medium text-[var(--text-primary)]">
              <FolderCode :size="13" class="text-[var(--accent-primary)]" />
              search-ui
            </span>
            <span class="ml-auto flex items-center gap-1 text-[10px] text-[var(--text-muted)]">
              <span class="rounded bg-[var(--accent-primary-soft)] px-1.5 py-0.5 text-[var(--accent-primary)]">Git</span>
              <span class="rounded bg-[var(--bg-surface)] px-1.5 py-0.5">{{ tr('文件系统') }}</span>
              <span class="rounded bg-[var(--bg-surface)] px-1.5 py-0.5">{{ tr('终端') }}</span>
            </span>
          </div>

          <div class="mt-2">
            <ChangedFiles
              :files="[
                { path: 'src/search.ts', additions: 8, deletions: 2 },
                { path: 'tests/search.test.ts', additions: 6, deletions: 0 },
              ]"
            />
          </div>

          <div class="mt-2.5 space-y-1">
            <ComposerDirectoryButton project-title="search-ui" path="~/projects/search-ui" />
            <div
              class="flex items-center gap-2 rounded-full border border-[var(--border-default)] bg-[var(--bg-surface)] px-3 py-1.5 text-[11px] text-[var(--text-muted)]"
            >
              <span class="min-w-0 flex-1 truncate">{{ tr('在 search-ui 中继续提问…') }}</span>
              <span
                class="grid size-5 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)]"
              >
                <ArrowUp :size="11" :stroke-width="2.5" />
              </span>
            </div>
          </div>
        </div>
      </div>
    </article>

    <!-- 6. 执行详情（真实问答页样式） -->
    <article
      id="feature-run-details"
      class="showcase-row"
      aria-labelledby="feature-run-details-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow">
          <SquareTerminal :size="15" :stroke-width="1.75" aria-hidden="true" />
          {{ tr('执行详情') }}
        </p>
        <h3 id="feature-run-details-title" class="feature-title">{{ tr('随时查看 Agent 的执行过程') }}</h3>
        <p class="feature-description">
          {{ tr('展开「执行详情」查看命令，在下方查看改动文件。需要你做选择时，直接在回答下方点选。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'directory')">
          {{ tr('在预览中查看开发项目') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div data-scene class="showcase-panel qa-stage" aria-hidden="true">
        <div
          class="flex items-center gap-2 border-b border-[var(--border-default)] px-4 py-2.5 text-xs"
        >
          <span class="font-medium text-[var(--text-primary)]">{{ tr('修复搜索框单测') }}</span>
          <span
            class="ml-auto inline-flex items-center gap-1 font-mono text-[11px] text-[var(--text-muted)]"
          >
            <FolderCode :size="12" class="shrink-0" />
            search-ui
          </span>
        </div>

        <div class="p-4 text-[13px] leading-relaxed">
          <p class="qa-question">{{ tr('运行搜索框单测并修复竞态失败') }}</p>

          <p class="text-[var(--text-primary)]">
            {{ tr('已为请求加上递增序号并在清空时中止旧请求，改动集中在') }}
            <code class="qa-code">src/search.ts</code>{{ tr('，单测现已通过。') }}
          </p>

          <div class="mt-3 text-xs">
            <div
              class="flex items-center gap-1.5 py-1 whitespace-nowrap text-[var(--text-primary)]"
            >
              <SquareTerminal
                :size="15"
                :stroke-width="1.75"
                aria-hidden="true"
                class="shrink-0 text-[var(--run-details-icon)]"
              />
              <span class="min-w-0 truncate">{{ tr('执行详情') }}</span>
              <span
                class="shrink-0 text-[11px] text-[var(--text-muted)]"
                >· {{ tr('4 步') }} · 4.2s</span
              >
              <ChevronDown
                :size="14"
                :stroke-width="1.75"
                aria-hidden="true"
                class="shrink-0 text-[var(--text-secondary)]"
              />
            </div>
            <p class="truncate pl-[21px] leading-4 text-[var(--text-muted)]">
              {{ tr('命令 pnpm test') }}
            </p>
            <div
              class="run-log mt-1 space-y-1.5 rounded-xl border border-[var(--border-default)] bg-[var(--bg-canvas)] p-2.5 text-[11px]"
            >
              <div class="flex items-center justify-between text-[var(--text-muted)]">
                <span>Codex · search-ui</span>
              </div>
              <div class="rounded-md px-1.5 py-0.5 text-[var(--text-secondary)]">
                {{ tr('▸ 已探索：读取 2 项 · 搜索 1 次') }}
              </div>
              <div class="flex items-center justify-between rounded-md px-1.5 py-0.5">
                <span class="font-mono text-[var(--text-primary)]">{{ tr('修改 src/search.ts') }}</span>
                <span class="font-mono">
                  <span class="text-[var(--status-success)]">+8</span>
                  <span class="ml-1 text-[var(--status-danger)]">-2</span>
                </span>
              </div>
              <div class="rounded-md bg-[var(--bg-surface)] px-2 py-1.5 font-mono leading-relaxed">
                <div class="text-[var(--text-primary)]">$ pnpm test search</div>
                <div class="text-[var(--status-success)]">
                  ✓ tests/search.test.ts (2 tests) 14ms
                </div>
              </div>
            </div>
            <ChangedFiles :files="[{ path: 'src/search.ts', additions: 8, deletions: 2 }]" />
            <div
              class="run-choice mt-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 shadow-sm"
            >
              <p class="font-medium text-[var(--text-primary)]">
                {{ tr('是否同步补充按回车立即搜索的用例？') }}
              </p>
              <div class="mt-2 flex flex-wrap gap-2">
                <span
                  class="rounded-md bg-[var(--accent-primary)] px-2.5 py-1 text-[var(--accent-primary-foreground)]"
                >
                  {{ tr('补充并复测') }}
                </span>
                <span
                  class="rounded-md border border-[var(--border-default)] px-2.5 py-1 text-[var(--text-secondary)]"
                >
                  {{ tr('保持现状') }}
                </span>
              </div>
            </div>
          </div>

          <div class="mt-3 flex items-center gap-3.5 text-[var(--text-secondary)]">
            <Copy :size="14" />
            <GitBranchPlus :size="14" />
            <Ellipsis :size="15" />
          </div>
        </div>
      </div>
    </article>

    <!-- 7. Git 工作树与差异 -->
    <article id="feature-git" class="showcase-row" aria-labelledby="feature-git-title">
      <div class="showcase-copy">
        <p class="eyebrow"><GitBranch :size="15" aria-hidden="true" />Git</p>
        <h3 id="feature-git-title" class="feature-title">{{ tr('切换工作树，逐行看差异') }}</h3>
        <p class="feature-description">
          {{ tr('为不同分支创建独立工作树，随时切换。点开改过的文件，逐行对比代码增删。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'git')">
          {{ tr('在预览中查看 Git 差异') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>
      <div data-scene class="showcase-panel git-stage p-3 text-xs sm:p-5" aria-hidden="true">
        <DemoGitPanel work-dir="~/projects/search-ui" />
      </div>
    </article>

    <!-- 8. 上传文件与会话资料 -->
    <article
      id="feature-materials"
      class="showcase-row wide"
      aria-labelledby="feature-materials-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow"><Upload :size="15" aria-hidden="true" />{{ tr('上传文件 / 资料') }}</p>
        <h3 id="feature-materials-title" class="feature-title">{{ tr('上传一次，追问时接着用') }}</h3>
        <p class="feature-description">
          {{ tr('拖入文档或粘贴截图，随问题一起发送。在') }}<span class="whitespace-nowrap">{{ tr('「资料」') }}</span
          >{{ tr('里找到附件和回答生成的文件，加上星标，下一问就会优先参考。') }}
        </p>
        <a href="#preview" class="try-link mt-4" @click="$emit('tryFeature', 'materials')">
          {{ tr('在预览中查看会话资料') }}
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>
      <MaterialsShowcase class="showcase-panel" />
    </article>
  </div>
</template>

<style scoped src="./featureMotion.css"></style>

<style scoped>
.showcase-list {
  display: grid;
  gap: clamp(1rem, 2vw, 2rem);
  grid-template-columns: repeat(2, minmax(0, 1fr));
  width: min(1140px, 92%);
  margin: clamp(2rem, 5vw, 4.5rem) auto 0;
}
.showcase-row {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 2rem;
  padding: clamp(1.25rem, 2.65vw, 2.5rem);
  background: var(--brand-panel);
  border: 1px solid var(--brand-panel-border);
  border-radius: 20px;
}
.showcase-row > .showcase-panel {
  margin-block: auto;
}
.wide,
.branches {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: clamp(1.5rem, 4vw, 4rem);
}
.wide {
  align-items: center;
}
.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  margin-bottom: 0.75rem;
  font-size: 0.8125rem;
  color: var(--brand-link);
}
.feature-title {
  font-size: clamp(1.25rem, 1.85vw, 1.5rem);
  line-height: 1.4;
  font-weight: 500;
  letter-spacing: -0.02em;
}
.feature-description {
  margin-top: 0.75rem;
  font-size: 0.9375rem;
  line-height: 1.75;
  color: var(--brand-note);
}
.try-link {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  font-size: 0.875rem;
  font-weight: 500;
  color: var(--brand-link);
}
.try-link:hover {
  text-decoration: underline;
}
.showcase-panel {
  min-width: 0;
  overflow: hidden;
  border-radius: 14px;
  border: 1px solid var(--brand-preview-border);
  background: var(--bg-sidebar);
  box-shadow: var(--brand-preview-shadow);
  color: var(--text-primary);
}
.showcase-panel.materials-stage {
  border: 0;
}
.panel-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0.625rem;
  border-bottom: 1px solid var(--border-default);
}
.panel-tabs {
  display: flex;
  min-width: 0;
  gap: 0.125rem;
  overflow: hidden;
}
.panel-tab {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  gap: 0.3rem;
  padding: 0.35rem 0.5rem;
  border-radius: 8px;
  font-size: 0.75rem;
  font-weight: 500;
  color: var(--text-secondary);
}
.panel-tab.active {
  background: var(--accent-primary-soft);
  color: var(--accent-primary);
}
.editor-grid {
  display: grid;
  grid-template-columns: 30% minmax(0, 1fr);
}
.tree-pane {
  padding: 0.625rem 0.375rem;
  border-right: 1px solid var(--border-default);
  background: var(--bg-sidebar);
}
.tree-item {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.3rem 0.375rem;
  border-radius: 6px;
  font-size: 0.75rem;
}
.tree-item.active {
  background: var(--accent-primary-soft);
  font-weight: 500;
}
.editor-pane {
  display: flex;
  min-width: 0;
  flex-direction: column;
  background: var(--bg-canvas);
}
.code-body {
  padding: 0.625rem 0.75rem;
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  line-height: 1.65;
}
.code-line {
  display: flex;
  gap: 0.75rem;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.line-no {
  width: 1.25rem;
  flex-shrink: 0;
  text-align: right;
  color: var(--text-muted);
  user-select: none;
}
.line-text {
  color: var(--text-primary);
}
.key-chip {
  border-radius: 6px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  padding: 0.25rem 0.5rem;
  font-family: var(--font-mono);
  font-size: 0.6875rem;
  color: var(--text-secondary);
}
.directory-stage {
  padding: 1.25rem;
  background: var(--bg-canvas);
}
.directory-card {
  max-width: 340px;
  margin-inline: auto;
  overflow: hidden;
  border-radius: 14px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  box-shadow: var(--shadow-composer);
}
.directory-workspace {
  max-width: 340px;
  margin-inline: auto;
}
.editor-subpanel {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.875rem;
}
.guidance-stage {
  background: var(--bg-canvas);
}
.markdown-stage {
  background: var(--bg-canvas);
}
.markdown-stage :deep(.file-preview) {
  --reading-font-size: 13px;
  --reading-line-height: 1.56;
  padding: 0.95rem 1.15rem;
}
.markdown-stage :deep(textarea) {
  padding: 0.95rem 1.15rem;
  font-size: 0.72rem;
  line-height: 1.65;
}
.markdown-stage :deep(.file-preview h1) {
  font-size: 1.25em;
  margin: 0 0 0.5rem;
  padding-bottom: 0.28rem;
}
.markdown-stage :deep(.file-preview h2) {
  font-size: 1.03em;
  margin: 0.68rem 0 0.34rem;
  padding-bottom: 0.18rem;
}
.markdown-stage :deep(.file-preview blockquote) {
  margin: 0.45rem 0 0.6rem;
  padding: 0.36rem 0.72rem;
  font-size: 0.93em;
}
.markdown-stage :deep(.file-preview blockquote p) {
  margin: 0;
}
.markdown-stage :deep(.file-preview ul) {
  margin: 0.34rem 0 0.62rem;
}
.markdown-stage :deep(.file-preview li) {
  margin: 0.22rem 0;
}
.markdown-stage :deep(.file-preview table) {
  display: table;
  width: 100%;
  margin: 0.56rem 0 0;
  font-size: 0.89em;
}
.markdown-stage :deep(.file-preview th),
.markdown-stage :deep(.file-preview td) {
  padding: 0.32rem 0.62rem;
}
.qa-stage {
  background: var(--bg-canvas);
}
.qa-question {
  width: fit-content;
  max-width: 85%;
  margin-left: auto;
  margin-bottom: 1rem;
  border-radius: 22px;
  background: var(--bg-user-bubble);
  padding: 0.55rem 0.9rem;
  color: var(--text-primary);
}
.qa-code {
  border-radius: 5px;
  background: var(--bg-subtle);
  padding: 0.1rem 0.35rem;
  font-family: var(--font-mono);
  font-size: 0.9em;
}
.qa-log {
  margin-top: 0.25rem;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-all;
  border-radius: 8px;
  background: var(--bg-sidebar);
  padding: 0.65rem 0.75rem;
  font-family: var(--font-mono);
  line-height: 1.65;
  color: var(--text-primary);
}
.voice-stage {
  padding: 1.75rem 1.25rem 1.25rem;
  background: var(--bg-canvas);
}
.recording,
.finger,
.replying {
  opacity: 0;
}
.voice-composer {
  border-radius: 26px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  padding: 0.875rem 0.875rem 0.75rem;
  box-shadow: var(--shadow-composer);
}
.branches {
  row-gap: 2rem;
}
.branch-view {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 1.25rem;
}
.panorama-stage {
  display: grid;
  align-content: center;
  flex: 1;
  padding: 1rem;
}
.panorama-tree {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 26px minmax(0, 1fr) 26px minmax(0, 1fr);
  align-items: start;
  padding-block: 0.25rem;
}
.panorama-col {
  position: relative;
  height: 164px;
}
.panorama-node {
  position: absolute;
  left: 0;
  right: 0;
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 0.55rem;
  border-radius: 10px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  box-shadow: var(--shadow-bubble);
  font-size: 0.6875rem;
  font-weight: 500;
  color: var(--text-primary);
}
.panorama-node.ancestor {
  border-color: color-mix(in srgb, var(--accent-primary) 45%, var(--border-default));
}
.panorama-node.active {
  border-color: var(--accent-primary);
  box-shadow:
    0 0 0 3px var(--accent-primary-soft),
    var(--shadow-popover);
}
.panorama-count {
  position: absolute;
  right: -8px;
  border-radius: 999px;
  border: 1px solid var(--border-default);
  background: var(--bg-canvas);
  padding: 0 0.3rem;
  font-size: 0.6rem;
  line-height: 1.5;
  color: var(--text-secondary);
}
.tabs-stage {
  padding: 1rem;
  background: var(--bg-canvas);
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.75rem;
}
.tabs-column {
  min-width: 0;
  border-radius: 12px;
  border: 1px solid var(--border-default);
  background: var(--bg-sidebar);
  padding: 0.75rem;
}
.tab-row {
  display: flex;
  min-height: 27px;
  align-items: center;
  gap: 0.35rem;
  border-radius: 7px;
  padding-right: 0.45rem;
  padding-left: calc(0.4rem + var(--depth, 0) * 0.9rem);
  font-size: 0.72rem;
  color: var(--text-secondary);
}
.tab-row.active {
  color: var(--text-primary);
  background: var(--accent-primary-soft);
  font-weight: 500;
}
.tab-dot {
  width: 5px;
  height: 5px;
  flex-shrink: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--text-muted) 65%, transparent);
}
.active .tab-dot {
  background: var(--accent-primary);
}
@media (width < 960px) {
  .showcase-list,
  .wide,
  .branches {
    grid-template-columns: minmax(0, 1fr);
  }
  .showcase-list {
    max-width: 660px;
  }
}
@media (width < 600px) {
  .showcase-row {
    padding: 1.5rem 0.75rem 0.75rem;
    gap: 1.5rem;
  }
  .showcase-copy,
  .branches > .col-span-full {
    padding-inline: 0.5rem;
  }
  .feature-description {
    font-size: 0.875rem;
  }
  .branch-view {
    padding-bottom: 1rem;
  }
  .branch-view h4 {
    font-size: 1rem;
  }
  .panel-tab {
    gap: 0.15rem;
    padding-inline: 0.25rem;
    font-size: 0.6875rem;
  }
}
@media (max-width: 480px) {
  .panorama-stage,
  .tabs-stage {
    padding: 0.5rem;
  }
  .panorama-tree {
    grid-template-columns: minmax(0, 1fr) 16px minmax(0, 1fr) 16px minmax(0, 1fr);
  }
  .panorama-node {
    padding: 0 0.25rem;
  }
  .tabs-stage {
    gap: 0.5rem;
  }
  .tabs-column {
    padding: 0.5rem 0.25rem;
  }
  .tab-row {
    gap: 0.25rem;
    padding-left: calc(0.25rem + var(--depth, 0) * 0.65rem);
  }
  .editor-grid {
    grid-template-columns: 1fr;
  }
  .tree-pane {
    border-right: none;
    border-bottom: 1px solid var(--border-default);
  }
  .voice-stage {
    padding: 1.25rem 0.875rem 1rem;
  }
}
</style>
