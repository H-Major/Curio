import { formatDuration } from '@/engine/runDetails';
import type { Head, Item, Status } from '@/types/timeline';

export type ExecutionStatusIcon =
  | 'dot'
  | 'spinner'
  | 'clock'
  | 'globe'
  | 'file'
  | 'check'
  | 'error'
  | 'cancelled'
  | 'interrupted'
  | 'terminal';

export type ExecutionStatusTone = 'muted' | 'secondary' | 'danger' | 'warning';
export type ExecutionStatusMotion = 'none' | 'pulse' | 'spin' | 'wave';

export interface ExecutionStatusHeader {
  icon: ExecutionStatusIcon;
  label: string;
  tone: ExecutionStatusTone;
  motion: ExecutionStatusMotion;
  live: boolean;
  meta: string[];
  showPreview?: boolean;
}

export interface ResolvedTurnStatus {
  icon: ExecutionStatusIcon;
  label: string;
  tone: ExecutionStatusTone;
  motion: ExecutionStatusMotion;
  live: boolean;
  showElapsed: boolean;
}

export interface TurnStatusInput {
  effectiveStatus: Status;
  isStreamingRun: boolean;
  head?: Head | null;
  hasActiveTool: boolean;
  toolActivity?: 'search' | 'attachment' | null;
}

/**
 * Resolve a single turn status icon, label, tone, and motion following the
 * strict priority table defined in the unified execution status spec.
 */
export function resolveTurnStatus(input: TurnStatusInput): ResolvedTurnStatus {
  const { effectiveStatus, isStreamingRun, head, hasActiveTool, toolActivity } = input;

  if (effectiveStatus === 'queued') {
    return {
      icon: 'dot',
      label: '排队中',
      tone: 'muted',
      motion: 'pulse',
      live: true,
      showElapsed: false,
    };
  }
  if (effectiveStatus === 'cancelling') {
    return {
      icon: 'spinner',
      label: '取消中',
      tone: 'muted',
      motion: 'spin',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && head?.phase === 'waiting_user') {
    return {
      icon: 'clock',
      label: '等待答复',
      tone: 'muted',
      motion: 'none',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && head?.phase === 'settling') {
    return {
      icon: 'spinner',
      label: '正在核实任务结果',
      tone: 'muted',
      motion: 'spin',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && head?.phase === 'collecting') {
    return {
      icon: 'spinner',
      label: '正在整理交付文件',
      tone: 'muted',
      motion: 'spin',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && head?.phase === 'ended') {
    return {
      icon: 'spinner',
      label: '正在同步回答',
      tone: 'muted',
      motion: 'spin',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && hasActiveTool) {
    return {
      icon: 'spinner',
      label: '执行中',
      tone: 'muted',
      motion: 'spin',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && toolActivity === 'search') {
    return {
      icon: 'globe',
      label: '网页搜索中',
      tone: 'muted',
      motion: 'pulse',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun && toolActivity === 'attachment') {
    return {
      icon: 'file',
      label: '读取附件中',
      tone: 'muted',
      motion: 'pulse',
      live: true,
      showElapsed: true,
    };
  }
  if (isStreamingRun) {
    return {
      icon: 'spinner',
      label: '正在思考',
      tone: 'muted',
      motion: 'wave',
      live: true,
      showElapsed: true,
    };
  }
  if (effectiveStatus === 'failed') {
    return {
      icon: 'error',
      label: '生成失败',
      tone: 'danger',
      motion: 'none',
      live: false,
      showElapsed: true,
    };
  }
  if (effectiveStatus === 'cancelled') {
    return {
      icon: 'cancelled',
      label: '已取消',
      tone: 'warning',
      motion: 'none',
      live: false,
      showElapsed: true,
    };
  }
  if (effectiveStatus === 'interrupted') {
    return {
      icon: 'interrupted',
      label: '已中断',
      tone: 'danger',
      motion: 'none',
      live: false,
      showElapsed: true,
    };
  }
  return {
    icon: 'check',
    label: '已完成',
    tone: 'secondary',
    motion: 'none',
    live: false,
    showElapsed: true,
  };
}

export function formatStatusDuration(ms: number | null | undefined, streaming: boolean): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return '';
  if (streaming && ms < 1000) return '0s';
  if (!streaming && ms === 0) return '';
  return formatDuration(ms);
}

export function buildStatusMeta(options: {
  steps?: number;
  durationText?: string;
  backgroundCount?: number;
}): string[] {
  const meta: string[] = [];
  if (options.steps && options.steps > 0) meta.push(`${options.steps} 步`);
  if (options.durationText) meta.push(options.durationText);
  if (options.backgroundCount && options.backgroundCount > 0) {
    meta.push(`后台运行 ${options.backgroundCount} 项`);
  }
  return meta;
}

export function hasActiveToolInItems(items: Item[], ended: boolean): boolean {
  if (ended) return false;
  return items.some(
    (item) =>
      item.kind === 'tool' && (item.body.state === 'in_progress' || item.body.state === 'pending'),
  );
}

export function hasTrailingTextAfterOffset(rawText: string, offset: number): boolean {
  if (!rawText) return false;
  const tail = offset <= 0 ? rawText : Array.from(rawText).slice(offset).join('');
  return tail.trim().length > 0;
}
