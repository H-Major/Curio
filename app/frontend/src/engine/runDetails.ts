import type {
  TraceDiff,
  TraceNotice,
  TraceSnapshot,
  TraceStep,
  TraceSummary,
} from '@/lib/development';
import { DEFAULT_ERROR_MESSAGES } from '@/lib/errorMessages';
import type { ApiErrorCode } from '@/types/api';

export type TimelineEntry =
  | { kind: 'step'; id: string; step: TraceStep }
  | { kind: 'read_group'; id: string; steps: TraceStep[]; label: string };

export interface LiveRow {
  id: string;
  kind: string;
  status: string;
  label: string;
  detail?: string;
  mono?: boolean;
  exitCode?: number | null;
}

export interface DiffPreviewLine {
  kind: 'add' | 'remove' | 'context' | 'hunk';
  text: string;
}

export interface SummaryPresentation {
  primary: string;
  meta: string;
  additions: number;
  deletions: number;
  failed: number;
}

const READ_KINDS = new Set(['read', 'search', 'fetch']);
const MAX_DIFF_PREVIEW_LINES = 160;
const DIFF_CONTEXT_LINES = 2;

export function formatDuration(ms?: number | null): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return '';
  if (ms < 1000) return `${Math.max(0, Math.round(ms))}ms`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec < 10 ? sec.toFixed(1) : Math.round(sec)}s`;
  const mins = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`;
}

export function stepKindLabel(kind: string): string {
  switch (kind) {
    case 'read':
      return '读取';
    case 'search':
      return '搜索';
    case 'fetch':
      return '获取';
    case 'edit':
      return '修改';
    case 'delete':
      return '删除';
    case 'move':
      return '移动';
    case 'execute':
      return '命令';
    case 'background':
      return '后台';
    case 'think':
      return '思考';
    default:
      return '工具';
  }
}

export function formatNoticeText(notice: TraceNotice): string {
  if (notice.code && notice.code in DEFAULT_ERROR_MESSAGES) {
    return DEFAULT_ERROR_MESSAGES[notice.code as ApiErrorCode];
  }
  return notice.text;
}

export function canOpenFileInSidebar(relPath?: string | null): boolean {
  if (!relPath) return false;
  const trimmed = relPath.trim();
  if (!trimmed || trimmed === '.' || trimmed.startsWith('/') || trimmed.startsWith('..')) {
    return false;
  }
  return !trimmed.includes('/../') && !trimmed.endsWith('/..');
}

export function buildSummaryPresentation(
  summary: TraceSummary | undefined,
  active: boolean,
): SummaryPresentation | null {
  if (!summary) return null;
  const dur = formatDuration(summary.duration_ms);
  const fileCount = summary.files.length;
  const metaParts: string[] = [];

  if (active) {
    const primary = summary.active_label || '正在执行…';
    if (summary.total_steps > 0) metaParts.push(`${summary.total_steps} 步`);
    if (dur) metaParts.push(dur);
    return {
      primary,
      meta: metaParts.join(' · '),
      additions: summary.additions,
      deletions: summary.deletions,
      failed: summary.failed_steps,
    };
  }

  if (summary.total_steps === 0) {
    if (summary.has_thought) {
      return {
        primary: '执行详情',
        meta: ['含思考过程', dur].filter(Boolean).join(' · '),
        additions: 0,
        deletions: 0,
        failed: 0,
      };
    }
    const fallback = [summary.directory, summary.model].filter(Boolean).join(' · ');
    return {
      primary: '执行详情',
      meta: fallback,
      additions: 0,
      deletions: 0,
      failed: 0,
    };
  }

  const headParts = [`已完成 ${summary.total_steps} 步`];
  if (fileCount > 0) headParts.push(`修改 ${fileCount} 个文件`);
  if (dur) metaParts.push(dur);
  return {
    primary: headParts.join(' · '),
    meta: metaParts.join(' · '),
    additions: summary.additions,
    deletions: summary.deletions,
    failed: summary.failed_steps,
  };
}

function summarizeReadGroup(steps: TraceStep[]): string {
  let reads = 0;
  let searches = 0;
  let fetches = 0;
  for (const s of steps) {
    if (s.kind === 'search') searches++;
    else if (s.kind === 'fetch') fetches++;
    else reads++;
  }
  const parts: string[] = [];
  if (reads > 0) parts.push(`读取 ${reads} 项`);
  if (searches > 0) parts.push(`搜索 ${searches} 次`);
  if (fetches > 0) parts.push(`获取 ${fetches} 次`);
  return `已探索：${parts.join(' · ')}`;
}

export function groupSteps(steps: TraceStep[]): TimelineEntry[] {
  const entries: TimelineEntry[] = [];
  let run: TraceStep[] = [];

  const flush = () => {
    if (!run.length) return;
    if (run.length === 1) {
      entries.push({ kind: 'step', id: run[0].id, step: run[0] });
    } else {
      entries.push({
        kind: 'read_group',
        id: `grp-${run[0].id}`,
        steps: run,
        label: summarizeReadGroup(run),
      });
    }
    run = [];
  };

  for (const step of steps) {
    const foldable =
      READ_KINDS.has(step.kind) &&
      step.status === 'completed' &&
      !step.diffs.length &&
      (!step.exit_code || step.exit_code === 0);
    if (foldable) {
      run.push(step);
    } else {
      flush();
      entries.push({ kind: 'step', id: step.id, step });
    }
  }
  flush();
  return entries;
}

export function lastOutputLine(output: string): string {
  if (!output) return '';
  const lines = output
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
  return lines.at(-1) ?? '';
}

export function selectLiveRows(snapshot: TraceSnapshot | undefined, maxRows = 4): LiveRow[] {
  if (!snapshot) return [];
  const rows: LiveRow[] = [];

  const activePlan = snapshot.plan.find((p) => p.status === 'in_progress');
  const recentSteps = snapshot.steps.slice(-maxRows);

  // Reserve a slot for a streaming command output tail line if an execute step is running with output.
  const latest = recentSteps.at(-1);
  const streamTail =
    latest &&
    (latest.kind === 'execute' || latest.kind === 'background') &&
    (latest.status === 'in_progress' || latest.status === 'failed')
      ? lastOutputLine(latest.output)
      : '';

  const stepSlots = Math.max(1, maxRows - (streamTail ? 1 : 0) - (activePlan && recentSteps.length < maxRows ? 1 : 0));
  if (activePlan && recentSteps.length < maxRows) {
    const doneCount = snapshot.plan.filter((p) => p.status === 'completed').length;
    rows.push({
      id: 'live-plan',
      kind: 'plan',
      status: 'in_progress',
      label: activePlan.content,
      detail: `${doneCount}/${snapshot.plan.length}`,
    });
  }

  for (const step of recentSteps.slice(-stepSlots)) {
    const detail =
      step.diffs.length > 0
        ? `+${step.additions} -${step.deletions}`
        : step.subtitle || formatDuration(step.duration_ms);
    rows.push({
      id: step.id,
      kind: step.kind,
      status: step.status,
      label: step.title,
      detail: detail || undefined,
      exitCode: step.exit_code,
    });
  }

  if (streamTail && rows.length < maxRows) {
    rows.push({
      id: `${latest!.id}-tail`,
      kind: 'output',
      status: latest!.status,
      label: streamTail,
      mono: true,
    });
  }

  if (!rows.length && snapshot.thought.trim()) {
    const thoughtLine = lastOutputLine(snapshot.thought);
    if (thoughtLine) {
      rows.push({
        id: 'live-thought',
        kind: 'think',
        status: 'in_progress',
        label: thoughtLine,
      });
    }
  }

  if (!rows.length && snapshot.notices.length) {
    const last = snapshot.notices.at(-1)!;
    rows.push({
      id: last.id,
      kind: 'notice',
      status: last.level === 'error' ? 'failed' : 'in_progress',
      label: formatNoticeText(last),
    });
  }

  return rows.slice(-maxRows);
}

/**
 * Build compact colored diff preview lines from either a unified patch or old/new file texts.
 * Windows unchanged context to DIFF_CONTEXT_LINES so editing 1 line in a long file stays crisp.
 */
export function buildDiffPreviewLines(diff: TraceDiff): DiffPreviewLine[] {
  if (diff.patch) {
    const parsed: DiffPreviewLine[] = [];
    for (const raw of diff.patch.split('\n')) {
      if (parsed.length >= MAX_DIFF_PREVIEW_LINES) break;
      if (raw.startsWith('Index:') || raw.startsWith('===') || raw.startsWith('--- ') || raw.startsWith('+++ ')) {
        continue;
      }
      if (raw.startsWith('@@')) parsed.push({ kind: 'hunk', text: raw });
      else if (raw.startsWith('+')) parsed.push({ kind: 'add', text: raw });
      else if (raw.startsWith('-')) parsed.push({ kind: 'remove', text: raw });
      else parsed.push({ kind: 'context', text: raw.startsWith(' ') ? raw : ` ${raw}` });
    }
    return parsed;
  }

  const newLines = (diff.new_text ?? '').split('\n');
  if (diff.created || diff.old_text === null || diff.old_text === undefined) {
    return newLines
      .slice(0, MAX_DIFF_PREVIEW_LINES)
      .map((line) => ({ kind: 'add', text: `+${line}` }));
  }

  const oldLines = diff.old_text.split('\n');
  if (oldLines.join('\n') === newLines.join('\n')) return [];

  // Trim common prefix and suffix first for O(changed) LCS speed on typical file edits.
  let prefix = 0;
  const minLen = Math.min(oldLines.length, newLines.length);
  while (prefix < minLen && oldLines[prefix] === newLines[prefix]) prefix++;

  let suffix = 0;
  while (
    suffix < minLen - prefix &&
    oldLines[oldLines.length - 1 - suffix] === newLines[newLines.length - 1 - suffix]
  ) {
    suffix++;
  }

  const midOld = oldLines.slice(prefix, oldLines.length - suffix);
  const midNew = newLines.slice(prefix, newLines.length - suffix);

  const rawOps: DiffPreviewLine[] = [];
  if (midOld.length * midNew.length <= 40000) {
    // Classic LCS DP on the trimmed middle span.
    const n = midOld.length;
    const m = midNew.length;
    const dp: number[][] = Array.from({ length: n + 1 }, () => Array<number>(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) {
      for (let j = m - 1; j >= 0; j--) {
        dp[i][j] =
          midOld[i] === midNew[j]
            ? dp[i + 1][j + 1] + 1
            : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
      if (midOld[i] === midNew[j]) {
        rawOps.push({ kind: 'context', text: ` ${midOld[i]}` });
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        rawOps.push({ kind: 'remove', text: `-${midOld[i]}` });
        i++;
      } else {
        rawOps.push({ kind: 'add', text: `+${midNew[j]}` });
        j++;
      }
    }
    while (i < n) rawOps.push({ kind: 'remove', text: `-${midOld[i++]}` });
    while (j < m) rawOps.push({ kind: 'add', text: `+${midNew[j++]}` });
  } else {
    for (const ln of midOld) rawOps.push({ kind: 'remove', text: `-${ln}` });
    for (const ln of midNew) rawOps.push({ kind: 'add', text: `+${ln}` });
  }

  // Re-attach bounded leading & trailing context lines around the changed span.
  const leadStart = Math.max(0, prefix - DIFF_CONTEXT_LINES);
  const trailEnd = Math.min(oldLines.length, oldLines.length - suffix + DIFF_CONTEXT_LINES);
  const allOps: DiffPreviewLine[] = [
    ...oldLines.slice(leadStart, prefix).map((ln) => ({ kind: 'context' as const, text: ` ${ln}` })),
    ...rawOps,
    ...oldLines
      .slice(oldLines.length - suffix, trailEnd)
      .map((ln) => ({ kind: 'context' as const, text: ` ${ln}` })),
  ];

  // Collapse long unchanged interior stretches within rawOps into hunk separators.
  const changedIndices: number[] = [];
  allOps.forEach((op, idx) => {
    if (op.kind === 'add' || op.kind === 'remove') changedIndices.push(idx);
  });
  if (!changedIndices.length) return [];

  const keep = new Set<number>();
  for (const idx of changedIndices) {
    for (
      let k = Math.max(0, idx - DIFF_CONTEXT_LINES);
      k <= Math.min(allOps.length - 1, idx + DIFF_CONTEXT_LINES);
      k++
    ) {
      keep.add(k);
    }
  }

  const out: DiffPreviewLine[] = [];
  let prev = -1;
  for (let i = 0; i < allOps.length && out.length < MAX_DIFF_PREVIEW_LINES; i++) {
    if (!keep.has(i)) continue;
    if (prev >= 0 && i > prev + 1) {
      out.push({ kind: 'hunk', text: '@@ … @@' });
    } else if (prev === -1 && leadStart > 0) {
      out.push({ kind: 'hunk', text: `@@ 第 ${leadStart + 1} 行起 @@` });
    }
    out.push(allOps[i]);
    prev = i;
  }
  return out.slice(0, MAX_DIFF_PREVIEW_LINES);
}
