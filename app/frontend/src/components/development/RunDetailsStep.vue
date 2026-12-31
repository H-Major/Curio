<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import {
  AlertCircle,
  Check,
  ChevronRight,
  Copy,
  FileCode2,
  FilePenLine,
  FileText,
  Globe,
  Loader2,
  Play,
  Search,
  Terminal,
  Wrench,
} from 'lucide-vue-next';
import {
  buildDiffPreviewLines,
  canOpenFileInSidebar,
  formatDuration,
  stepKindLabel,
} from '@/engine/runDetails';
import type { TraceStep } from '@/lib/development';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { copyToClipboard } from '@/lib/utils';

const props = defineProps<{
  step: TraceStep;
  canJump?: boolean;
  nested?: boolean;
  lazy?: boolean;
}>();

const emit = defineEmits<{
  expand: [open: boolean];
  'open-file': [path: string];
  'open-terminal': [];
}>();

const expanded = ref(false);
const copiedCmd = ref(false);
let copyTimer: ReturnType<typeof setTimeout> | undefined;

const hasDetail = computed(
  () =>
    props.lazy ||
    !!props.step.command ||
    !!props.step.output.trim() ||
    props.step.diffs.length > 0 ||
    props.step.locations.length > 0,
);

const sidebar = useRightSidebar();
function canLocate(path: string) {
  return sidebar ? !!sidebar.worktrees.locate(path) : canOpenFileInSidebar(path);
}
const primaryFile = computed(() => {
  const fromDiff = props.step.diffs[0]?.path;
  if (fromDiff && canLocate(fromDiff)) return fromDiff;
  const fromLoc = props.step.locations[0]?.path;
  if (fromLoc && canLocate(fromLoc)) return fromLoc;
  return '';
});

const durationLabel = computed(() => formatDuration(props.step.duration_ms));
const kindIcon = computed(() => {
  switch (props.step.kind) {
    case 'read':
      return FileText;
    case 'edit':
    case 'delete':
    case 'move':
      return FilePenLine;
    case 'search':
      return Search;
    case 'execute':
      return Terminal;
    case 'background':
      return Play;
    case 'fetch':
      return Globe;
    default:
      return Wrench;
  }
});

async function copyCommand() {
  if (!props.step.command) return;
  const ok = await copyToClipboard(props.step.command).catch(() => false);
  if (!ok) return;
  copiedCmd.value = true;
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => {
    copiedCmd.value = false;
  }, 1500);
}

onBeforeUnmount(() => clearTimeout(copyTimer));
</script>

<template>
  <div
    class="rounded-lg transition-colors"
    :class="[
      step.status === 'failed'
        ? 'border border-[var(--status-danger)]/30 bg-[var(--status-danger-soft)]/40'
        : nested
          ? 'bg-transparent'
          : 'hover:bg-[var(--bg-subtle)]/60',
    ]"
  >
    <div class="flex min-h-8 items-center gap-1.5 px-2 py-1">
      <button
        type="button"
        class="flex min-w-0 flex-1 items-center gap-1.5 text-left"
        :class="hasDetail ? 'cursor-pointer' : 'cursor-default'"
        :aria-expanded="hasDetail ? expanded : undefined"
        :disabled="!hasDetail"
        @click="hasDetail && emit('expand',expanded = !expanded)"
      >
        <ChevronRight
          v-if="hasDetail"
          :size="12"
          :stroke-width="2"
          aria-hidden="true"
          class="shrink-0 text-[var(--text-muted)] transition-transform duration-150 motion-reduce:transition-none"
          :class="{ 'rotate-90 text-[var(--text-secondary)]': expanded }"
        />
        <span v-else class="w-3 shrink-0" aria-hidden="true" />

        <Loader2
          v-if="step.status === 'in_progress'"
          :size="13"
          aria-hidden="true"
          class="shrink-0 text-[var(--accent-primary)] motion-safe:animate-spin"
        />
        <AlertCircle
          v-else-if="step.status === 'failed'"
          :size="13"
          aria-hidden="true"
          class="shrink-0 text-[var(--status-danger)]"
        />
        <span
          v-else-if="step.status === 'pending'"
          aria-hidden="true"
          class="mx-0.5 size-2 shrink-0 rounded-full bg-[var(--status-warning)]"
        />
        <component
          :is="kindIcon"
          v-else
          :size="13"
          :stroke-width="1.75"
          aria-hidden="true"
          class="shrink-0"
          :class="
            step.kind === 'edit' || step.kind === 'delete' || step.kind === 'move'
              ? 'text-[var(--accent-primary)]'
              : 'text-[var(--text-muted)]'
          "
        />

        <span class="shrink-0 text-[11px] text-[var(--text-muted)]">{{
          stepKindLabel(step.kind)
        }}</span>
        <span
          class="min-w-0 truncate text-[var(--text-primary)]"
          :class="{ 'font-mono text-[11px]': step.kind === 'execute' || step.kind === 'edit' || step.kind === 'read' }"
          :title="step.title"
          >{{ step.title }}</span
        >
        <span
          v-if="step.subtitle && step.subtitle !== step.title"
          class="hidden min-w-0 truncate text-[11px] text-[var(--text-muted)] sm:inline"
          :title="step.subtitle"
          >{{ step.subtitle }}</span
        >
      </button>

      <div class="flex shrink-0 items-center gap-1.5 text-[11px] tabular-nums">
        <span v-if="['cancelled','interrupted','unconfirmed'].includes(step.status)" class="text-[var(--text-muted)]">{{step.status==='cancelled'?'已取消':step.status==='interrupted'?'已中断':'结果未确认'}}</span>
        <span v-if="step.additions > 0" class="font-mono text-[var(--status-success)]"
          >+{{ step.additions }}</span
        >
        <span v-if="step.deletions > 0" class="font-mono text-[var(--status-danger)]"
          >-{{ step.deletions }}</span
        >
        <span
          v-if="step.exit_code !== null && step.exit_code !== undefined && step.exit_code !== 0"
          class="rounded bg-[var(--status-danger-soft)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--status-danger)]"
          >退出 {{ step.exit_code }}</span
        >
        <button
          v-if="canJump && step.kind === 'background'"
          type="button"
          class="cursor-pointer rounded px-1.5 py-0.5 text-[10px] text-[var(--accent-primary)] hover:bg-[var(--accent-primary-soft)]"
          @click.stop="emit('open-terminal')"
        >
          终端
        </button>
        <button
          v-else-if="canJump && primaryFile && (step.kind === 'edit' || step.kind === 'read')"
          type="button"
          class="inline-flex cursor-pointer items-center gap-0.5 rounded px-1 py-0.5 text-[10px] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          :title="`在右侧栏打开 ${primaryFile}`"
          @click.stop="emit('open-file', primaryFile)"
        >
          <FileCode2 :size="11" aria-hidden="true" />
          <span class="hidden sm:inline">打开</span>
        </button>
        <span v-if="durationLabel" class="text-[var(--text-muted)]">{{ durationLabel }}</span>
      </div>
    </div>

    <Transition name="curio-fade">
      <div
        v-if="expanded && hasDetail"
        class="space-y-2 border-t border-[var(--border-default)]/60 px-2.5 py-2"
      >
      <!-- 命令原文 + 复制 -->
      <div
        v-if="step.command"
        class="flex items-start gap-2 rounded-md bg-[var(--bg-surface)] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed"
      >
        <span class="select-none text-[var(--text-muted)]">$</span>
        <code class="min-w-0 flex-1 whitespace-pre-wrap break-words text-[var(--text-primary)]">{{
          step.command
        }}</code>
        <button
          type="button"
          class="shrink-0 cursor-pointer rounded p-1 text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          :title="copiedCmd ? '已复制命令' : '复制命令'"
          aria-label="复制命令"
          @click="copyCommand"
        >
          <Check v-if="copiedCmd" :size="12" class="text-[var(--status-success)]" />
          <Copy v-else :size="12" />
        </button>
      </div>

      <!-- 结构化文件 Diff（复用 GitDiff 语义色与软换行） -->
      <div
        v-for="(diff, idx) in step.diffs"
        :key="`${diff.path}-${idx}`"
        class="overflow-hidden rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)]"
      >
        <div
          class="flex items-center justify-between gap-2 border-b border-[var(--border-default)]/70 px-2.5 py-1 text-[11px]"
        >
          <button
            v-if="canJump && canLocate(diff.path)"
            type="button"
            class="min-w-0 truncate cursor-pointer font-mono text-[var(--accent-primary)] hover:underline"
            :title="`打开 ${diff.path}`"
            @click="emit('open-file', diff.path)"
          >
            {{ diff.path }}
          </button>
          <span v-else class="min-w-0 truncate font-mono text-[var(--text-primary)]">{{
            diff.path
          }}</span>
          <span class="shrink-0 font-mono tabular-nums">
            <span v-if="diff.created" class="mr-1.5 text-[10px] text-[var(--status-success)]"
              >新建</span
            >
            <span v-if="diff.additions > 0" class="text-[var(--status-success)]"
              >+{{ diff.additions }}</span
            >
            <span v-if="diff.deletions > 0" class="ml-1 text-[var(--status-danger)]"
              >-{{ diff.deletions }}</span
            >
          </span>
        </div>
        <div
          v-if="buildDiffPreviewLines(diff).length"
          class="max-h-48 overflow-y-auto py-1 font-mono text-[11px] leading-[19px]"
        >
          <div
            v-for="(line, lineIdx) in buildDiffPreviewLines(diff)"
            :key="lineIdx"
            class="whitespace-break-spaces wrap-anywhere px-2.5"
            :class="{
              'bg-[var(--status-success-soft)] text-[var(--status-success)]': line.kind === 'add',
              'bg-[var(--status-danger-soft)] text-[var(--status-danger)]': line.kind === 'remove',
              'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]': line.kind === 'hunk',
              'text-[var(--text-secondary)]': line.kind === 'context',
            }"
          >
            {{ line.text }}
          </div>
          <p v-if="diff.truncated" class="px-2.5 pt-1 text-[10px] text-[var(--text-muted)]">
            差异较长，仅预览部分内容
          </p>
        </div>
      </div>

      <!-- 命令/工具输出（受控截断 + 软换行） -->
      <div v-if="step.output.trim()" class="space-y-1">
        <pre
          class="max-h-48 overflow-y-auto whitespace-pre-wrap break-words rounded-md bg-[var(--bg-surface)] px-2.5 py-2 font-mono text-[11px] leading-relaxed text-[var(--text-secondary)]"
          >{{ step.output }}</pre
        >
        <p v-if="step.output_truncated" class="text-[10px] text-[var(--text-muted)]">
          {{ step.kind === 'execute' ? '输出较长，仅保留末尾部分' : '内容较长，仅显示开头预览' }}
        </p>
      </div>
      </div>
    </Transition>
  </div>
</template>
