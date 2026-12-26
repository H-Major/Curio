<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  AlertCircle,
  AlertTriangle,
  Brain,
  Check,
  CheckCircle2,
  ChevronRight,
  Circle,
  Copy,
  FileCode2,
  ListChecks,
  Loader2,
  Maximize2,
  Minimize2,
  MinusCircle,
  Search,
  ShieldAlert,
  SquareTerminal,
} from 'lucide-vue-next';
import {
  request,
  problem,
  type Events,
  type Question,
  type Notice,
  type TraceSnapshot,
} from '@/lib/development';
import { ApiError } from '@/lib/errorMessages';
import { interruptedRead } from '@/lib/readRecovery';
import { copyToClipboard } from '@/lib/utils';
import {
  buildSummaryPresentation,
  canOpenFileInSidebar,
  formatDuration,
  formatNoticeText,
  groupSteps,
  selectLiveRows,
} from '@/engine/runDetails';
import { useRightSidebar } from '@/composables/useRightSidebar';
import PulseDots from '@/components/ui/PulseDots.vue';
import ActionNotice from './ActionNotice.vue';
import Button from '@/components/ui/Button.vue';
import RunDetailsStep from './RunDetailsStep.vue';

const props = defineProps<{ run: string; active: boolean }>();
const rightSidebar = useRightSidebar();

const open = ref(false);
const expandedTall = ref(false);
const thoughtOpen = ref(false);
const openGroups = ref<Record<string, boolean>>({});
const loaded = ref(false);
const text = ref('');
const snapshot = ref<TraceSnapshot | null>(null);
const error = ref<Notice>();
const reconnecting = ref(false);
const copiedAll = ref(false);

let unconfirmed = '';
let cursor = 0;
let traceVersion: number | undefined;
let seenActive = props.active;
let copyTimer: ReturnType<typeof setTimeout> | undefined;

const questions = ref<Question[]>([]);
const answers = ref<Record<string, string>>({});
const pending = ref('');
const path = 'runs/' + encodeURIComponent(props.run);
const output = ref<HTMLElement>();

const canJump = computed(() => !!rightSidebar?.project.value);
const summaryInfo = computed(() =>
  buildSummaryPresentation(snapshot.value?.summary, props.active),
);
const timelineEntries = computed(() =>
  snapshot.value ? groupSteps(snapshot.value.steps) : [],
);
const liveRows = computed(() =>
  props.active && !open.value ? selectLiveRows(snapshot.value ?? undefined, 4) : [],
);
const liveFallbackLines = computed(() => {
  if (!props.active || open.value || snapshot.value || !text.value.trim()) return [];
  return text.value
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(-4);
});
const planCompleted = computed(
  () => snapshot.value?.plan.filter((item) => item.status === 'completed').length ?? 0,
);
const metaLabel = computed(() => {
  const meta = snapshot.value?.meta;
  if (!meta) return '';
  return [meta.harness, meta.directory, meta.model].filter(Boolean).join(' · ');
});
const durationLabel = computed(() => formatDuration(snapshot.value?.summary.duration_ms));

watch([open, text, () => snapshot.value?.steps.length, () => snapshot.value?.notices.length], async () => {
  if (!open.value) return;
  // 在输出追加前判断是否仍在底部，避免打断上翻阅读。
  const el = output.value;
  if (el && el.scrollHeight - el.clientHeight - el.scrollTop > 1) return;
  await nextTick();
  if (output.value) output.value.scrollTop = output.value.scrollHeight;
});

async function fetchOnce(signal: AbortSignal, wait: boolean): Promise<boolean> {
  const body: { cursor: number; wait: boolean; trace_version?: number } = { cursor, wait };
  if (traceVersion !== undefined) body.trace_version = traceVersion;
  const page = await request<Events>(path + '/events', body, signal);
  if (signal.aborted) return true;
  reconnecting.value = false;
  questions.value = page.questions;
  if (unconfirmed && !page.questions.some((item) => item.id === unconfirmed)) {
    unconfirmed = '';
    error.value = undefined;
  }
  if (page.lost) text.value = '[仅显示最近的输出]\n';
  if (page.data) text.value = (text.value + page.data).slice(-1024 * 1024);
  cursor = page.cursor;
  if (typeof page.version === 'number') traceVersion = page.version;
  if (page.snapshot) snapshot.value = page.snapshot;
  if (page.done) {
    loaded.value = true;
    return true;
  }
  return false;
}

async function refresh(signal: AbortSignal, singleShot = false) {
  error.value = undefined;
  while (!signal.aborted) {
    try {
      const done = await fetchOnce(signal, !singleShot && (cursor > 0 || (traceVersion ?? 0) > 0));
      if (signal.aborted || done || singleShot) break;
      if (!cursor && !(traceVersion ?? 0)) {
        await new Promise((resolve) => setTimeout(resolve, 350));
      }
    } catch (e) {
      if (signal.aborted) return;
      if (!interruptedRead(e) && !(e instanceof ApiError && e.status === 429)) {
        reconnecting.value = false;
        error.value = problem(e);
        break;
      }
      reconnecting.value = true;
      await new Promise((resolve) => setTimeout(resolve, 1200));
    }
  }
}

watch(
  () => [props.active, open.value] as const,
  ([active, isOpen], prev, cleanup) => {
    if (active) seenActive = true;
    const justFinished = !!prev?.[0] && !active;
    if (!active && !isOpen) {
      questions.value = [];
      error.value = undefined;
      // 任务刚结束时补读一次终态摘要，避免收起头停留在“正在运行…”。
      if ((justFinished || seenActive) && !loaded.value) {
        const controller = new AbortController();
        cleanup(() => controller.abort());
        void refresh(controller.signal, true);
      }
      return;
    }
    if (loaded.value) return;
    const controller = new AbortController();
    cleanup(() => controller.abort());
    void refresh(controller.signal, false);
  },
  { immediate: true },
);

async function respond(q: Question, value: string) {
  if (pending.value) return;
  pending.value = q.id;
  error.value = undefined;
  unconfirmed = '';
  try {
    await request(path + '/reply', { request_id: q.id, value });
    questions.value = questions.value.filter((item) => item.id !== q.id);
  } catch (e) {
    if (interruptedRead(e)) {
      if (!questions.value.some((item) => item.id === q.id)) return;
      unconfirmed = q.id;
    }
    error.value = problem(e, '尚未确认回复结果，请核对当前请求。');
  } finally {
    pending.value = '';
  }
}

function toggleGroup(id: string) {
  openGroups.value = { ...openGroups.value, [id]: !openGroups.value[id] };
}

function openFileInSidebar(relPath: string) {
  if (canJump.value && canOpenFileInSidebar(relPath)) {
    rightSidebar?.openFile(relPath);
  }
}

function openTerminalInSidebar() {
  if (canJump.value) rightSidebar?.show('terminal');
}

async function copyAllDetails() {
  const parts: string[] = [];
  if (metaLabel.value) parts.push(metaLabel.value);
  if (snapshot.value) {
    for (const s of snapshot.value.steps) {
      parts.push(`[${s.status}] ${s.title}${s.exit_code ? ` (exit ${s.exit_code})` : ''}`);
      if (s.command) parts.push(`$ ${s.command}`);
      if (s.output.trim()) parts.push(s.output.trim());
    }
    for (const n of snapshot.value.notices) {
      parts.push(formatNoticeText(n));
    }
  } else if (text.value) {
    parts.push(text.value);
  }
  const content = parts.join('\n\n').trim();
  if (!content) return;
  const ok = await copyToClipboard(content).catch(() => false);
  if (!ok) return;
  copiedAll.value = true;
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => {
    copiedAll.value = false;
  }, 1600);
}

onBeforeUnmount(() => clearTimeout(copyTimer));
</script>

<template>
  <div class="mt-3 clear-both text-xs">
    <!-- L0 折叠摘要行 -->
    <button
      type="button"
      class="group inline-flex max-w-full cursor-pointer items-center gap-1.5 rounded-md py-1 text-left transition-colors duration-150 motion-reduce:transition-none"
      :class="
        open
          ? 'text-[var(--text-primary)]'
          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
      "
      :aria-expanded="open"
      @click="open = !open"
    >
      <SquareTerminal
        :size="15"
        :stroke-width="1.75"
        aria-hidden="true"
        class="shrink-0 text-[var(--run-details-icon)] transition-[color,scale] duration-150 group-hover:text-[var(--run-details-icon-hover)] motion-reduce:transition-none"
      />
      <template v-if="summaryInfo">
        <span class="min-w-0 truncate" :title="summaryInfo.primary">{{ summaryInfo.primary }}</span>
        <span
          v-if="summaryInfo.additions > 0 || summaryInfo.deletions > 0"
          class="inline-flex shrink-0 items-center gap-1 font-mono text-[11px] tabular-nums"
        >
          <span v-if="summaryInfo.additions > 0" class="text-[var(--status-success)]"
            >+{{ summaryInfo.additions }}</span
          >
          <span v-if="summaryInfo.deletions > 0" class="text-[var(--status-danger)]"
            >-{{ summaryInfo.deletions }}</span
          >
        </span>
        <span
          v-if="summaryInfo.failed > 0"
          class="shrink-0 text-[11px] text-[var(--status-danger)]"
          >· {{ summaryInfo.failed }} 项失败</span
        >
        <span
          v-if="summaryInfo.meta"
          class="hidden shrink-0 text-[11px] text-[var(--text-muted)] sm:inline"
          >· {{ summaryInfo.meta }}</span
        >
      </template>
      <span v-else>执行详情</span>
      <ChevronRight
        :size="14"
        :stroke-width="1.75"
        aria-hidden="true"
        class="shrink-0 transition-[transform,color,scale] duration-150 motion-reduce:transition-none"
        :class="
          open
            ? 'rotate-90 text-[var(--text-secondary)]'
            : 'text-[var(--text-muted)] group-hover:text-[var(--text-secondary)]'
        "
      />
    </button>

    <!-- 运行中自动露出 3～4 行紧凑实时流，结束后自动收起 -->
    <div
      v-if="liveRows.length"
      data-testid="run-details-live"
      role="button"
      tabindex="0"
      aria-label="展开完整执行详情"
      class="mt-1.5 cursor-pointer space-y-1 rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3 py-2 transition-colors hover:border-[var(--border-hover)]"
      @click="open = true"
      @keydown.enter.prevent="open = true"
      @keydown.space.prevent="open = true"
    >
      <div
        v-for="row in liveRows"
        :key="row.id"
        class="flex items-center gap-2 text-[11px] leading-5"
      >
        <Loader2
          v-if="row.status === 'in_progress' && !row.mono"
          :size="12"
          aria-hidden="true"
          class="shrink-0 text-[var(--accent-primary)] motion-safe:animate-spin"
        />
        <AlertCircle
          v-else-if="row.status === 'failed'"
          :size="12"
          aria-hidden="true"
          class="shrink-0 text-[var(--status-danger)]"
        />
        <span
          v-else-if="row.mono"
          aria-hidden="true"
          class="w-3 shrink-0 text-center font-mono text-[var(--text-muted)]"
          >›</span
        >
        <Check
          v-else
          :size="12"
          aria-hidden="true"
          class="shrink-0 text-[var(--text-muted)]"
        />
        <span
          class="min-w-0 flex-1 truncate"
          :class="
            row.mono
              ? 'font-mono text-[var(--text-muted)]'
              : row.status === 'failed'
                ? 'text-[var(--status-danger)]'
                : 'text-[var(--text-secondary)]'
          "
          >{{ row.label }}</span
        >
        <span
          v-if="row.exitCode !== null && row.exitCode !== undefined && row.exitCode !== 0"
          class="shrink-0 font-mono text-[10px] text-[var(--status-danger)]"
          >退出 {{ row.exitCode }}</span
        >
        <span v-else-if="row.detail" class="shrink-0 font-mono text-[10px] text-[var(--text-muted)]">{{
          row.detail
        }}</span>
      </div>
    </div>

    <!-- 纯文本回退时的运行中 3～4 行紧凑预览 -->
    <div
      v-else-if="liveFallbackLines.length"
      data-testid="run-details-live"
      role="button"
      tabindex="0"
      aria-label="展开完整执行详情"
      class="mt-1.5 cursor-pointer space-y-0.5 rounded-xl border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3 py-2 font-mono text-[11px] text-[var(--text-secondary)]"
      @click="open = true"
      @keydown.enter.prevent="open = true"
      @keydown.space.prevent="open = true"
    >
      <p v-for="(line, i) in liveFallbackLines" :key="i" class="truncate">{{ line }}</p>
    </div>

    <!-- 加载态 -->
    <div
      v-if="open && !loaded && !error && !snapshot && (!text || reconnecting)"
      role="status"
      aria-label="正在读取执行详情"
      class="p-2 text-[var(--text-secondary)]"
    >
      <PulseDots />
    </div>

    <!-- L1 结构化详情面板 -->
    <Transition name="curio-fade">
      <div
        v-if="open && snapshot"
        data-testid="run-details-panel"
        class="mt-1.5 overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-canvas)]"
      >
      <!-- 顶部轻量元信息条 -->
      <div
        class="flex items-center justify-between gap-2 border-b border-[var(--border-default)]/70 px-3 py-1.5 text-[11px] text-[var(--text-muted)]"
      >
        <span class="min-w-0 truncate" :title="snapshot.meta.path || metaLabel">
          {{ metaLabel || '执行记录' }}
        </span>
        <div class="flex shrink-0 items-center gap-1">
          <span v-if="durationLabel" class="mr-1 tabular-nums">{{ durationLabel }}</span>
          <button
            v-if="!snapshot.expired"
            type="button"
            class="cursor-pointer rounded p-1 hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            :title="copiedAll ? '已复制' : '复制执行详情'"
            aria-label="复制执行详情"
            @click="copyAllDetails"
          >
            <Check v-if="copiedAll" :size="12" class="text-[var(--status-success)]" />
            <Copy v-else :size="12" />
          </button>
          <button
            v-if="!snapshot.expired"
            type="button"
            class="cursor-pointer rounded p-1 hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
            :title="expandedTall ? '恢复默认高度' : '扩大阅读高度'"
            :aria-label="expandedTall ? '恢复默认高度' : '扩大阅读高度'"
            @click="expandedTall = !expandedTall"
          >
            <Minimize2 v-if="expandedTall" :size="12" />
            <Maximize2 v-else :size="12" />
          </button>
        </div>
      </div>

      <!-- 滚动内容区（保留自动滚底与上翻不跳回） -->
      <div
        ref="output"
        class="overflow-y-auto overscroll-contain p-2 space-y-2"
        :class="expandedTall ? 'max-h-[32rem]' : 'max-h-72'"
      >
        <!-- 已过期历史摘要视图 -->
        <div v-if="snapshot.expired" class="space-y-2 px-1 py-0.5">
          <div
            v-if="snapshot.summary.total_steps > 0"
            class="flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-secondary)]"
          >
            <span class="rounded-md bg-[var(--bg-surface)] px-2 py-0.5"
              >共 {{ snapshot.summary.total_steps }} 步</span
            >
            <span
              v-if="snapshot.summary.read_count > 0"
              class="rounded-md bg-[var(--bg-surface)] px-2 py-0.5"
              >探索 {{ snapshot.summary.read_count }}</span
            >
            <span
              v-if="snapshot.summary.edit_count > 0"
              class="rounded-md bg-[var(--bg-surface)] px-2 py-0.5"
              >修改 {{ snapshot.summary.edit_count }}</span
            >
            <span
              v-if="snapshot.summary.execute_count > 0"
              class="rounded-md bg-[var(--bg-surface)] px-2 py-0.5"
              >命令 {{ snapshot.summary.execute_count }}</span
            >
            <span
              v-if="snapshot.summary.failed_steps > 0"
              class="rounded-md bg-[var(--status-danger-soft)] px-2 py-0.5 text-[var(--status-danger)]"
              >失败 {{ snapshot.summary.failed_steps }}</span
            >
          </div>
          <p class="text-[11px] text-[var(--text-muted)]">
            详细命令输出已过期，仅保留本次执行摘要。
          </p>
        </div>

        <template v-else>
          <!-- 任务计划清单 -->
          <div
            v-if="snapshot.plan.length"
            data-testid="run-details-plan"
            class="rounded-lg border border-[var(--border-default)]/70 bg-[var(--bg-surface)] px-2.5 py-2"
          >
            <div class="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
              <ListChecks :size="13" aria-hidden="true" class="text-[var(--accent-primary)]" />
              <span>任务计划</span>
              <span class="ml-auto font-mono text-[10px] text-[var(--text-muted)] tabular-nums"
                >{{ planCompleted }}/{{ snapshot.plan.length }}</span
              >
            </div>
            <ul class="space-y-1">
              <li
                v-for="(item, idx) in snapshot.plan"
                :key="idx"
                class="flex items-start gap-1.5 text-[11px] leading-5"
              >
                <CheckCircle2
                  v-if="item.status === 'completed'"
                  :size="13"
                  aria-hidden="true"
                  class="mt-0.5 shrink-0 text-[var(--status-success)]"
                />
                <Loader2
                  v-else-if="item.status === 'in_progress'"
                  :size="13"
                  aria-hidden="true"
                  class="mt-0.5 shrink-0 text-[var(--accent-primary)] motion-safe:animate-spin"
                />
                <AlertCircle
                  v-else-if="item.status === 'failed'"
                  :size="13"
                  aria-hidden="true"
                  class="mt-0.5 shrink-0 text-[var(--status-danger)]"
                />
                <MinusCircle
                  v-else-if="item.status === 'skipped'"
                  :size="13"
                  aria-hidden="true"
                  class="mt-0.5 shrink-0 text-[var(--text-muted)]"
                />
                <Circle
                  v-else
                  :size="13"
                  aria-hidden="true"
                  class="mt-0.5 shrink-0 text-[var(--text-muted)]"
                />
                <span
                  :class="
                    item.status === 'completed' || item.status === 'skipped'
                      ? 'text-[var(--text-muted)] line-through'
                      : 'text-[var(--text-primary)]'
                  "
                  >{{ item.content }}</span
                >
              </li>
            </ul>
          </div>

          <!-- 思考过程（默认折叠，统一收进执行详情内部） -->
          <div
            v-if="snapshot.thought.trim()"
            data-testid="run-details-thought"
            class="rounded-lg border border-[var(--border-default)]/60 bg-[var(--bg-surface)]/70"
          >
            <button
              type="button"
              class="flex w-full cursor-pointer items-center gap-1.5 px-2.5 py-1.5 text-left text-[11px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              :aria-expanded="thoughtOpen"
              @click="thoughtOpen = !thoughtOpen"
            >
              <ChevronRight
                :size="12"
                aria-hidden="true"
                class="shrink-0 text-[var(--text-muted)] transition-transform duration-150 motion-reduce:transition-none"
                :class="{ 'rotate-90': thoughtOpen }"
              />
              <Brain :size="13" aria-hidden="true" class="shrink-0 text-[var(--text-muted)]" />
              <span>思考过程</span>
              <span class="ml-auto text-[10px] text-[var(--text-muted)] tabular-nums"
                >{{ snapshot.thought.length }} 字</span
              >
            </button>
            <Transition name="curio-fade">
              <div
                v-if="thoughtOpen"
                class="border-t border-[var(--border-default)]/60 px-2.5 py-2 text-[11px] leading-relaxed text-[var(--text-secondary)]"
              >
                <p class="whitespace-pre-wrap break-words">{{ snapshot.thought }}</p>
                <p v-if="snapshot.thought_truncated" class="mt-1 text-[10px] text-[var(--text-muted)]">
                  思考内容较长，仅保留前段内容
                </p>
              </div>
            </Transition>
          </div>

          <!-- 分组后的结构化步骤时间线 -->
          <div v-if="timelineEntries.length" class="space-y-1">
            <template v-for="entry in timelineEntries" :key="entry.id">
              <!-- 连续只读步骤合并行 -->
              <div
                v-if="entry.kind === 'read_group'"
                data-testid="run-details-read-group"
                class="rounded-lg hover:bg-[var(--bg-subtle)]/50"
              >
                <button
                  type="button"
                  class="flex min-h-8 w-full cursor-pointer items-center gap-1.5 px-2 py-1 text-left text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  :aria-expanded="!!openGroups[entry.id]"
                  @click="toggleGroup(entry.id)"
                >
                  <ChevronRight
                    :size="12"
                    :stroke-width="2"
                    aria-hidden="true"
                    class="shrink-0 text-[var(--text-muted)] transition-transform duration-150 motion-reduce:transition-none"
                    :class="{ 'rotate-90 text-[var(--text-secondary)]': openGroups[entry.id] }"
                  />
                  <Search :size="13" aria-hidden="true" class="shrink-0 text-[var(--text-muted)]" />
                  <span class="min-w-0 truncate">{{ entry.label }}</span>
                </button>
                <Transition name="curio-fade">
                  <div
                    v-if="openGroups[entry.id]"
                    class="ml-3 space-y-0.5 border-l border-[var(--border-default)] pl-2 pb-1"
                  >
                    <RunDetailsStep
                      v-for="child in entry.steps"
                      :key="child.id"
                      :step="child"
                      :can-jump="canJump"
                      nested
                      @open-file="openFileInSidebar"
                      @open-terminal="openTerminalInSidebar"
                    />
                  </div>
                </Transition>
              </div>

              <!-- 独立高信号步骤行 -->
              <RunDetailsStep
                v-else
                :step="entry.step"
                :can-jump="canJump"
                @open-file="openFileInSidebar"
                @open-terminal="openTerminalInSidebar"
              />
            </template>
          </div>

          <!-- 状态提示与错误（中文语义化） -->
          <div v-if="snapshot.notices.length" class="space-y-1">
            <div
              v-for="notice in snapshot.notices"
              :key="notice.id"
              class="flex items-start gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px]"
              :class="{
                'bg-[var(--status-danger-soft)] text-[var(--status-danger)]': notice.level === 'error',
                'bg-[var(--status-warning-soft)] text-[var(--status-warning)]':
                  notice.level === 'warning',
                'bg-[var(--bg-surface)] text-[var(--text-secondary)]': notice.level === 'info',
              }"
            >
              <AlertTriangle
                v-if="notice.level !== 'info'"
                :size="13"
                aria-hidden="true"
                class="mt-0.5 shrink-0"
              />
              <span class="min-w-0 flex-1 break-words">{{ formatNoticeText(notice) }}</span>
            </div>
          </div>

          <!-- 无步骤也无思考/计划时的空态 -->
          <p
            v-if="
              loaded &&
              !timelineEntries.length &&
              !snapshot.plan.length &&
              !snapshot.thought.trim() &&
              !snapshot.notices.length
            "
            class="px-2 py-2 text-[11px] text-[var(--text-muted)]"
          >
            本次回答未调用开发工具。
          </p>
        </template>

        <!-- 改动文件汇总条（记忆态与历史摘要态均可用，点击直达右侧栏文件系统） -->
        <div
          v-if="snapshot.summary.files.length"
          data-testid="run-details-files"
          class="border-t border-[var(--border-default)]/70 pt-2"
        >
          <div class="mb-1.5 flex items-center gap-1.5 px-1 text-[11px] text-[var(--text-muted)]">
            <FileCode2 :size="12" aria-hidden="true" />
            <span>改动文件（{{ snapshot.summary.files.length }}）</span>
          </div>
          <div class="flex flex-wrap gap-1.5 px-1">
            <button
              v-for="file in snapshot.summary.files"
              :key="file.path"
              type="button"
              class="inline-flex max-w-full items-center gap-1.5 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 py-1 font-mono text-[11px] transition-colors"
              :class="
                canJump && canOpenFileInSidebar(file.path)
                  ? 'cursor-pointer hover:border-[var(--accent-primary)]/50 hover:text-[var(--accent-primary)]'
                  : 'cursor-default text-[var(--text-secondary)]'
              "
              :disabled="!canJump || !canOpenFileInSidebar(file.path)"
              :title="canJump ? `在右侧栏打开 ${file.path}` : file.path"
              @click="openFileInSidebar(file.path)"
            >
              <span class="truncate">{{ file.path }}</span>
              <span v-if="file.additions > 0" class="shrink-0 text-[var(--status-success)]"
                >+{{ file.additions }}</span
              >
              <span v-if="file.deletions > 0" class="shrink-0 text-[var(--status-danger)]"
                >-{{ file.deletions }}</span
              >
            </button>
          </div>
        </div>
      </div>
    </div>
    </Transition>

    <!-- 纯文本回退视图（兼容无 snapshot 的历史/模拟接口） -->
    <pre
      v-if="open && !snapshot && (text || loaded)"
      ref="output"
      class="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-[var(--radius-md)] bg-[var(--bg-canvas)] p-3 font-mono leading-relaxed"
      >{{ text || '没有可用的执行记录' }}</pre
    >

    <!-- 就地原生权限 / 补充输入卡片（与 ApprovalCard 统一视觉语言，始终独立常显） -->
    <div
      v-for="q of questions"
      :key="q.id"
      data-testid="run-details-question"
      class="my-2.5 space-y-2.5 rounded-[var(--radius-xl)] border border-[var(--status-warning)]/45 bg-[var(--bg-surface)] px-4 py-3 shadow-[var(--shadow-popover)]"
    >
      <div class="flex items-start gap-2.5">
        <div
          v-if="!q.text"
          class="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
        >
          <ShieldAlert :size="17" :stroke-width="1.75" aria-hidden="true" />
        </div>
        <p class="min-w-0 flex-1 whitespace-pre-wrap break-words text-sm font-semibold leading-snug text-[var(--text-primary)]">
          {{ q.title }}
        </p>
      </div>

      <div
        v-if="q.command"
        class="rounded-[var(--radius-sm)] border border-[var(--border-default)]/70 bg-[var(--bg-canvas)] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-[var(--text-primary)]"
      >
        <span class="mr-1.5 select-none text-[var(--text-muted)]">$</span>
        <span class="whitespace-pre-wrap break-words">{{ q.command }}</span>
      </div>

      <details v-if="q.detail" class="group text-[11px] text-[var(--text-secondary)]">
        <summary class="inline-flex cursor-pointer list-none items-center gap-1 select-none rounded-[var(--radius-sm)] px-1 py-0.5 transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)] [&::-webkit-details-marker]:hidden">
          <ChevronRight
            :size="12"
            :stroke-width="1.75"
            aria-hidden="true"
            class="transition-transform duration-150 ease-[var(--ease-standard)] group-open:rotate-90"
          />
          查看请求参数
        </summary>
        <pre
          class="mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-[var(--radius-sm)] border border-[var(--border-default)]/70 bg-[var(--bg-canvas)] p-2 font-mono text-[11px]"
          >{{ q.detail }}</pre
        >
      </details>

      <p
        v-if="q.warning"
        class="rounded-[var(--radius-sm)] bg-[var(--status-warning-soft)] px-2.5 py-1.5 text-[11px] text-[var(--status-warning)]"
      >
        {{ q.warning }}
      </p>

      <PulseDots v-if="pending === q.id" class="text-[var(--text-secondary)]" />

      <form v-if="q.text" class="flex gap-2" @submit.prevent="respond(q, answers[q.id] || '')">
        <input
          v-model="answers[q.id]"
          aria-label="回复 Harness"
          placeholder="输入回复内容…"
          class="curio-input h-8 min-w-0 flex-1 px-2.5 py-1 text-base sm:text-xs"
        />
        <Button type="submit" size="sm" :disabled="!!pending">提交</Button>
      </form>
      <div v-else class="flex flex-wrap justify-end gap-2">
        <Button
          v-for="item in q.options"
          :key="item.id"
          size="sm"
          :variant="
            item.kind === 'allow_once'
              ? 'default'
              : item.kind === 'reject_once' || item.kind === 'reject_always'
                ? 'destructiveOutline'
                : 'outline'
          "
          :disabled="!!pending"
          @click="respond(q, item.id)"
          >{{ item.label }}</Button
        >
      </div>
    </div>

    <ActionNotice :notice="error" />
  </div>
</template>
