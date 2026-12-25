<script setup lang="ts">
import {
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsLeft,
  Copy,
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
  Mic,
  Plus,
  RefreshCw,
  Save,
  Square,
  SquareTerminal,
  Terminal,
  X,
} from 'lucide-vue-next';
import VoiceInputStatus from '@/components/workspace/VoiceInputStatus.vue';

export type IntroFeature = 'directory' | 'files' | 'terminal' | 'voice';
defineEmits<{ tryFeature: [feature: IntroFeature] }>();

const sampleDirectories = [
  { name: 'api-gateway', active: false },
  { name: 'docs-site', active: false },
  { name: 'search-ui', active: true },
];

const sampleLevels = [
  0.22, 0.36, 0.62, 0.45, 0.78, 0.55, 0.34, 0.72, 0.88, 0.5, 0.4, 0.66, 0.84, 0.52, 0.38, 0.74,
  0.6, 0.42, 0.8, 0.48, 0.35, 0.65, 0.44, 0.28,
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

const quickKeys = ['Ctrl+C', 'Tab', 'Esc', '↑', '↓', 'Enter'];
</script>

<template>
  <div class="showcase-list mt-12 space-y-16 sm:space-y-24">
    <!-- 1. 文件系统 / 文本编辑器 -->
    <article
      id="feature-editor"
      class="showcase-row"
      aria-labelledby="feature-editor-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow">
          <FolderTree :size="15" aria-hidden="true" />
          文件系统 / 文本编辑器
        </p>
        <h3 id="feature-editor-title" class="text-2xl font-semibold tracking-tight text-white">
          在浏览器里直接改部署机代码
        </h3>
        <p class="mt-4 text-sm leading-relaxed text-zinc-300">
          正式管理员为部署机开发项目绑定 Linux 或 WSL2 目录后，右侧栏即提供按层加载的文件树与内置文本编辑器，与 Agent 共享同一份源码。
        </p>
        <ul class="mt-5 space-y-3 text-sm leading-relaxed text-zinc-300">
          <li>
            <strong class="font-medium text-white">Git 状态实时着色：</strong>
            修改、新增／未跟踪、重命名、冲突与已忽略项按语义色标注，各级目录自动按优先级汇总；非 Git 目录保持默认样式。
          </li>
          <li>
            <strong class="font-medium text-white">可调宽树与窄幅滚动条：</strong>
            并排时可在分割线处拖动或键盘调节宽度（140～480 px，自动记忆）；滚动条仅在滚动时显示，停止 400 ms 后隐藏。
          </li>
          <li>
            <strong class="font-medium text-white">安全保存与冲突保护：</strong>
            支持 Ctrl/⌘ + S 保存与未保存圆点提示；收起侧栏不丢草稿，外部同时改动文件时保留两端内容供核对合并。
          </li>
          <li>
            <strong class="font-medium text-white">宽窄屏与全宽模式：</strong>
            桌面右栏可一键全宽展开并收起对话区；手机端自动切换列表／编辑视图并软换行，保存不破坏原有换行符。
          </li>
        </ul>
        <a href="#preview" class="try-link mt-6" @click="$emit('tryFeature', 'files')">
          在预览中体验文件编辑器
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div class="showcase-panel" aria-hidden="true">
        <div class="panel-header">
          <ChevronsLeft :size="15" class="shrink-0 text-[var(--text-muted)]" />
          <div class="panel-tabs">
            <span class="panel-tab active"><FolderTree :size="13" />文件系统</span>
            <span class="panel-tab"><Terminal :size="13" />终端</span>
            <span class="panel-tab"><GitBranch :size="13" />Git</span>
            <span class="panel-tab"><Files :size="13" />资料</span>
          </div>
          <X :size="14" class="ml-auto shrink-0 text-[var(--text-muted)]" />
        </div>

        <div class="editor-grid">
          <div class="tree-pane">
            <div class="mb-2 flex items-center justify-between px-1 text-[11px] text-[var(--text-muted)]">
              <span>项目文件</span>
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
            <div class="flex items-center gap-2 border-b border-[var(--border-default)] px-3 py-2 text-xs">
              <span class="truncate font-mono text-[var(--text-primary)]">● src/search.ts</span>
              <RefreshCw :size="12" class="ml-auto shrink-0 text-[var(--text-muted)]" />
              <span
                class="inline-flex shrink-0 items-center gap-1 rounded-md bg-[var(--accent-primary)] px-2 py-1 text-[11px] font-medium text-[var(--accent-primary-foreground)]"
              >
                <Save :size="11" />保存
              </span>
            </div>
            <div class="code-body">
              <div v-for="line in editorLines" :key="line.n" class="code-line">
                <span class="line-no">{{ line.n }}</span>
                <span class="line-text">{{ line.text || ' ' }}</span>
              </div>
            </div>
            <div
              class="flex items-center justify-between border-t border-[var(--border-default)] px-3 py-1.5 text-[11px] text-[var(--text-muted)]"
            >
              <span>Ctrl/⌘ + S 保存</span>
              <span>冲突时保留两端内容</span>
            </div>
          </div>
        </div>
      </div>
    </article>

    <!-- 2. 交互终端 -->
    <article
      id="feature-terminal"
      class="showcase-row showcase-reverse"
      aria-labelledby="feature-terminal-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow">
          <Terminal :size="15" aria-hidden="true" />
          交互终端
        </p>
        <h3 id="feature-terminal-title" class="text-2xl font-semibold tracking-tight text-white">
          交互 Shell 与后台命令，断开也不中断
        </h3>
        <p class="mt-4 text-sm leading-relaxed text-zinc-300">
          基于 xterm.js 的实时终端直接运行在部署机工作目录中，电脑和手机都能随时接续输出、跑测试或管理长任务。
        </p>
        <ul class="mt-5 space-y-3 text-sm leading-relaxed text-zinc-300">
          <li>
            <strong class="font-medium text-white">多终端并行切换：</strong>
            同一项目可按需开启多个终端，支持连续输入、窗口尺寸自适应与状态圆点标识。
          </li>
          <li>
            <strong class="font-medium text-white">托管后台运行：</strong>
            输入命令一键放入后台；关闭右侧栏、锁屏、刷新或换设备都不会终止进程，重连自动续传输出。
          </li>
          <li>
            <strong class="font-medium text-white">手机端快捷按键：</strong>
            内置 Ctrl+C、Tab、Esc、方向键与 Enter，外出单手也能中断或补全命令。
          </li>
          <li>
            <strong class="font-medium text-white">复用部署机原有环境：</strong>
            直接使用原有 Shell、虚拟环境、工具链与网络配置，改完代码就地验证，无需切回 SSH。
          </li>
        </ul>
        <a href="#preview" class="try-link mt-6" @click="$emit('tryFeature', 'terminal')">
          在预览中体验终端
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div class="showcase-panel" aria-hidden="true">
        <div class="panel-header">
          <div class="panel-tabs">
            <span class="panel-tab"><FolderTree :size="13" />文件系统</span>
            <span class="panel-tab active"><Terminal :size="13" />终端</span>
            <span class="panel-tab"><GitBranch :size="13" />Git</span>
            <span class="panel-tab"><Files :size="13" />资料</span>
          </div>
          <X :size="14" class="ml-auto shrink-0 text-[var(--text-muted)]" />
        </div>

        <div class="space-y-2.5 p-3">
          <div class="flex flex-wrap items-center gap-1.5 text-xs">
            <span
              class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-[var(--text-primary)]"
            >
              ● 终端 1
            </span>
            <span class="grid size-7 place-items-center rounded-md text-[var(--text-muted)]">
              <RefreshCw :size="13" />
            </span>
            <span
              class="inline-flex items-center gap-1 rounded-md bg-[var(--accent-primary)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--accent-primary-foreground)]"
            >
              <Plus :size="12" />新终端
            </span>
            <span
              class="inline-flex items-center gap-1 rounded-md border border-[var(--status-danger)]/50 px-2.5 py-1.5 text-[11px] text-[var(--status-danger)]"
            >
              <Square :size="10" />停止
            </span>
          </div>

          <p class="truncate font-mono text-[11px] text-[var(--text-muted)]">
            ~/projects/search-ui
          </p>

          <div
            class="rounded-lg bg-[var(--terminal-background)] p-3 font-mono text-xs leading-relaxed text-[var(--terminal-foreground)]"
          >
            <p class="text-[var(--text-muted)]">$ pnpm test search</p>
            <p class="mt-1.5 text-[var(--status-success)]">
              ✓ tests/search.test.ts (3 tests) 18ms
            </p>
            <p class="mt-1 text-[var(--text-muted)]">Test Files  1 passed (1)</p>
            <p class="text-[var(--text-muted)]">Tests       3 passed (3)</p>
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
              后台运行
            </span>
          </div>
        </div>
      </div>
    </article>

    <!-- 3. 本地语音输入 -->
    <article
      id="feature-voice"
      class="showcase-row"
      aria-labelledby="feature-voice-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow">
          <Mic :size="15" aria-hidden="true" />
          本地语音输入
        </p>
        <h3 id="feature-voice-title" class="text-2xl font-semibold tracking-tight text-white">
          按住说话、边说边预览
        </h3>
        <p class="mt-4 text-sm leading-relaxed text-zinc-300">
          浏览器采集音频并经 HTTPS 传至服务电脑，在 CPU 上本地转写文字；独立于回答模型与计费，原始录音和预览不写入数据库、附件或日志。
        </p>
        <ul class="mt-5 space-y-3 text-sm leading-relaxed text-zinc-300">
          <li>
            <strong class="font-medium text-white">按需下载与来源校验：</strong>
            管理员在「设置 → 输入」下载一次约 242 MB 的模型（支持断点续传与备用源校验）即可启用，麦克风显隐按账号跨浏览器保存。
          </li>
          <li>
            <strong class="font-medium text-white">点按与长按双重手势：</strong>
            轻点开始／结束；按住麦克风或空输入框约 350 ms 即可说话，上滑约 60 px 取消，空框短按仍正常聚焦调起键盘。
          </li>
          <li>
            <strong class="font-medium text-white">分段预览与安全回填：</strong>
            中英文混合听写边说边显示，单次最长 120 秒；结束后插入原光标处且不自动发送，期间继续编辑也不会覆盖新文字。
          </li>
          <li>
            <strong class="font-medium text-white">自动恢复与原生回退：</strong>
            实时采集受阻时自动切换原生录音；短时断网保留音频自动重试一次，静音仅灰色提示「未识别到语音」。
          </li>
        </ul>
        <a href="#preview" class="try-link mt-6" @click="$emit('tryFeature', 'voice')">
          在预览中体验语音输入
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div class="showcase-panel voice-stage" aria-hidden="true">
        <div class="mb-3 flex justify-center">
          <span
            class="rounded-full border border-white/12 bg-white/6 px-3.5 py-1 text-xs text-zinc-300"
          >
            松手完成录音，上移取消
          </span>
        </div>

        <div class="voice-composer">
          <p class="px-2 pb-2.5 text-sm leading-relaxed text-[var(--text-secondary)]">
            帮我检查一下搜索框的防抖逻辑，按回车也要…
          </p>
          <div class="flex items-center gap-2">
            <span
              class="grid size-9 shrink-0 place-items-center rounded-full text-[var(--text-primary)]"
            >
              <X :size="20" :stroke-width="1.9" />
            </span>
            <VoiceInputStatus
              class="min-w-0 flex-1"
              phase="recording"
              :seconds="6"
              :levels="sampleLevels"
              :slipping="false"
            />
            <span
              class="grid size-9 shrink-0 place-items-center rounded-full bg-[var(--accent-primary)] text-[var(--accent-primary-foreground)]"
            >
              <Square :size="13" fill="currentColor" />
            </span>
          </div>
        </div>

        <div class="mt-5 grid grid-cols-3 gap-2 text-center text-[11px] text-zinc-400">
          <div class="voice-meta">
            <strong class="block font-medium text-zinc-200">CPU 转写</strong>
            本地识别 · 约 242 MB
          </div>
          <div class="voice-meta">
            <strong class="block font-medium text-zinc-200">最长 120 s</strong>
            停顿分段 · 光标回填
          </div>
          <div class="voice-meta">
            <strong class="block font-medium text-zinc-200">隐私优先</strong>
            录音不落盘 · 校对再发
          </div>
        </div>
      </div>
    </article>

    <!-- 4. 在本机目录中工作 -->
    <article
      id="feature-directory"
      class="showcase-row showcase-reverse"
      aria-labelledby="feature-directory-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow">
          <FolderCode :size="15" aria-hidden="true" />
          在本机目录中工作
        </p>
        <h3 id="feature-directory-title" class="text-2xl font-semibold tracking-tight text-white">
          直接绑定部署机文件夹，无需上传或复制仓库
        </h3>
        <p class="mt-4 text-sm leading-relaxed text-zinc-300">
          正式管理员新建项目时，可直接选取 Linux 或 WSL2 部署机上的已有仓库、普通文件夹或空目录；Agent 在原目录读写源码并调用本机工具链，改动真实落盘。
        </p>
        <ul class="mt-5 space-y-3 text-sm leading-relaxed text-zinc-300">
          <li>
            <strong class="font-medium text-white">按层浏览与路径直达：</strong>
            支持逐级进入、返回上级、粘贴绝对路径和就地新建文件夹；默认隐藏以 <code>.</code> 开头的目录、<code>node_modules</code> 与 <code>__pycache__</code>，大目录分批显示。
          </li>
          <li>
            <strong class="font-medium text-white">复用本机完整环境：</strong>
            直接沿用原有 Shell、虚拟环境、工具链、代理与项目配置（如 AGENTS.md、Skills、MCP 与钩子），非 Git 目录同样可用。
          </li>
          <li>
            <strong class="font-medium text-white">权限与数据边界清晰：</strong>
            仅正式管理员可用，本机与远程浏览器同权操作；普通项目与独立聊天继续使用隔离目录，归档或删除项目不会删除真实源码。
          </li>
          <li>
            <strong class="font-medium text-white">灵活改绑与并行分支：</strong>
            可随时更换或解除绑定，历史与草稿保留每轮实际目录；多分支默认共享目录，也可通过独立工作树并行开发。
          </li>
        </ul>
        <a href="#preview" class="try-link mt-6" @click="$emit('tryFeature', 'directory')">
          在预览中查看开发项目
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div class="showcase-panel directory-stage" aria-hidden="true">
        <div class="directory-card">
          <div class="flex items-start justify-between gap-2 border-b border-[var(--border-default)] px-3.5 py-2.5">
            <div>
              <p class="text-[13px] font-semibold text-[var(--text-primary)]">选择工作目录</p>
              <p class="text-[11px] text-[var(--text-muted)]">部署机 · Linux / WSL2</p>
            </div>
            <X :size="14" class="mt-0.5 shrink-0 text-[var(--text-muted)]" />
          </div>

          <div class="space-y-2 p-3">
            <div class="flex items-center gap-1 text-[var(--text-secondary)]">
              <span class="grid size-6 shrink-0 place-items-center rounded-md">
                <ArrowUp :size="13" />
              </span>
              <span
                class="min-w-0 flex-1 truncate rounded-md border border-[var(--border-default)] bg-[var(--bg-canvas)] px-2 py-1 font-mono text-[11px] text-[var(--text-primary)]"
              >
                /home/dev/projects
              </span>
              <span class="grid size-6 shrink-0 place-items-center rounded-md">
                <ArrowRight :size="13" />
              </span>
              <span class="grid size-6 shrink-0 place-items-center rounded-md">
                <FolderPlus :size="13" />
              </span>
            </div>

            <ul class="space-y-0.5 text-xs">
              <li
                v-for="dir in sampleDirectories"
                :key="dir.name"
                class="flex items-center gap-2 rounded-md px-2 py-1.5"
                :class="
                  dir.active
                    ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--text-primary)]'
                    : 'text-[var(--text-secondary)]'
                "
              >
                <Folder
                  :size="14"
                  class="shrink-0"
                  :class="dir.active ? 'text-[var(--accent-primary)]' : 'text-[var(--text-secondary)]'"
                />
                <span class="min-w-0 flex-1 truncate font-mono">{{ dir.name }}</span>
                <Check
                  v-if="dir.active"
                  :size="13"
                  class="shrink-0 text-[var(--accent-primary)]"
                />
              </li>
            </ul>
          </div>

          <div class="flex items-center justify-end gap-1.5 border-t border-[var(--border-default)] px-3 py-2 text-[11px]">
            <span class="rounded-md border border-[var(--border-default)] px-2 py-1 text-[var(--text-secondary)]">
              取消
            </span>
            <span
              class="inline-flex items-center gap-1 rounded-md bg-[var(--accent-primary)] px-2 py-1 font-medium text-[var(--accent-primary-foreground)]"
            >
              <Check :size="11" />选择此目录
            </span>
          </div>
        </div>

        <div class="mt-2.5 flex items-center justify-center">
          <span
            class="inline-flex max-w-full items-center gap-1.5 rounded-full border border-white/12 bg-white/6 px-2.5 py-0.5 font-mono text-[11px] text-zinc-300"
          >
            <FolderCode :size="12" class="shrink-0 text-[var(--accent-primary)]" />
            <span class="truncate">~/projects/search-ui</span>
          </span>
        </div>
      </div>
    </article>

    <!-- 5. 执行详情（真实问答页样式） -->
    <article
      id="feature-run-details"
      class="showcase-row"
      aria-labelledby="feature-run-details-title"
    >
      <div class="showcase-copy">
        <p class="eyebrow">
          <SquareTerminal :size="15" :stroke-width="1.75" aria-hidden="true" />
          执行详情
        </p>
        <h3 id="feature-run-details-title" class="text-2xl font-semibold tracking-tight text-white">
          执行过程收在回答下方，随时展开与就地作答
        </h3>
        <p class="mt-4 text-sm leading-relaxed text-zinc-300">
          在开发项目对话中，Agent 读写文件与运行命令的输出统一折叠在对应回答的「执行详情」内，主对话保持清爽易读。
        </p>
        <ul class="mt-5 space-y-3 text-sm leading-relaxed text-zinc-300">
          <li>
            <strong class="font-medium text-white">展开即看最新输出：</strong>
            点击「执行详情」自动滚至底部并随输出跟随；向上翻阅历史日志时保留阅读位置，不强行跳回。
          </li>
          <li>
            <strong class="font-medium text-white">就地交互、多端同步：</strong>
            Harness 需要补充输入或确认选项时直接在回答内弹出卡片，电脑或手机任一设备答复即可，同一请求只处理一次。
          </li>
          <li>
            <strong class="font-medium text-white">断线自动续传：</strong>
            弱网或重连时自动补齐未读输出，不会重复执行命令，停止与查看旧版也不会回滚磁盘文件。
          </li>
        </ul>
        <a href="#preview" class="try-link mt-6" @click="$emit('tryFeature', 'directory')">
          在预览中查看开发项目
          <ArrowUpRight :size="15" aria-hidden="true" />
        </a>
      </div>

      <div class="showcase-panel qa-stage" aria-hidden="true">
        <div class="flex items-center gap-2 border-b border-[var(--border-default)] px-4 py-2.5 text-xs">
          <span class="font-medium text-[var(--text-primary)]">修复搜索框单测</span>
          <span class="ml-auto inline-flex items-center gap-1 font-mono text-[11px] text-[var(--text-muted)]">
            <FolderCode :size="12" class="shrink-0" />
            search-ui
          </span>
        </div>

        <div class="p-4 text-[13px] leading-relaxed">
          <p class="qa-question">运行搜索框单测并修复竞态失败</p>

          <p class="text-[var(--text-primary)]">
            已为请求加上递增序号并在清空时中止旧请求，改动集中在
            <code class="qa-code">src/search.ts</code>，单测现已通过。
          </p>

          <div class="mt-3 text-xs">
            <div class="flex items-center gap-1.5 py-1 text-[var(--text-primary)]">
              <SquareTerminal
                :size="15"
                :stroke-width="1.75"
                aria-hidden="true"
                class="shrink-0 text-[var(--run-details-icon)]"
              />
              <span>执行详情</span>
              <ChevronDown
                :size="14"
                :stroke-width="1.75"
                aria-hidden="true"
                class="shrink-0 text-[var(--text-secondary)]"
              />
            </div>
            <pre class="qa-log">$ pnpm test search
<span class="text-[var(--status-success)]">✓ tests/search.test.ts (2 tests) 14ms</span>
<span class="text-[var(--text-muted)]">Test Files  1 passed (1) · 退出码 0</span></pre>
            <div
              class="mt-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-3 shadow-sm"
            >
              <p class="text-[var(--text-primary)]">是否同步补充按回车立即搜索的用例？</p>
              <div class="mt-2 flex flex-wrap gap-2">
                <span
                  class="rounded-md border border-[var(--border-default)] bg-[var(--bg-canvas)] px-2.5 py-1 text-[var(--text-primary)]"
                >
                  补充并复测
                </span>
                <span
                  class="rounded-md border border-[var(--border-default)] px-2.5 py-1 text-[var(--text-secondary)]"
                >
                  保持现状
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
  </div>
</template>

<style scoped>
.showcase-list {
  width: min(1040px, 92%);
  margin-inline: auto;
}
.showcase-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.12fr);
  align-items: center;
  gap: clamp(2rem, 4.5vw, 4rem);
}
.showcase-reverse .showcase-copy {
  order: 2;
}
.showcase-reverse .showcase-panel {
  order: 1;
}
.eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  margin-bottom: 0.875rem;
  font-size: 0.8125rem;
  font-weight: 500;
  color: var(--accent-primary);
}
.try-link {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  font-size: 0.875rem;
  font-weight: 500;
  color: white;
}
.try-link:hover {
  text-decoration: underline;
}
.showcase-panel {
  overflow: hidden;
  border-radius: 16px;
  border: 1px solid var(--brand-preview-border);
  background: var(--bg-sidebar);
  box-shadow: var(--brand-preview-shadow);
  color: var(--text-primary);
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
  grid-template-columns: 152px minmax(0, 1fr);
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
  overflow-x: auto;
}
.code-line {
  display: flex;
  gap: 0.75rem;
  white-space: pre;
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
  padding: 1.5rem 1.25rem 1.25rem;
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
.voice-composer {
  border-radius: 26px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
  padding: 0.875rem 0.875rem 0.75rem;
  box-shadow: var(--shadow-composer);
}
.voice-meta {
  border-radius: 10px;
  border: 1px solid rgb(255 255 255 / 0.08);
  background: rgb(255 255 255 / 0.03);
  padding: 0.625rem 0.375rem;
  line-height: 1.5;
}
@media (max-width: 860px) {
  .showcase-row {
    grid-template-columns: 1fr;
  }
  .showcase-reverse .showcase-copy,
  .showcase-reverse .showcase-panel {
    order: initial;
  }
}
@media (max-width: 480px) {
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
