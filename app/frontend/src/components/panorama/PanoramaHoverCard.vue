<script setup lang="ts">
import { computed } from 'vue';
import { Loader2, MessageSquare } from 'lucide-vue-next';
import Badge from '@/components/ui/Badge.vue';
import { formatExcerpt } from '@/lib/branchPreview';
import { clamp } from '@/lib/utils';
import type { BranchNodeSummary, BranchPreview, VisibleRunStatus } from '@/types/api';

const props = defineProps<{
  node: BranchNodeSummary;
  preview: BranchPreview | null;
  loading: boolean;
  anchorRect: { left: number; right: number; top: number; bottom: number };
}>();

const CARD_WIDTH = 312;
const CARD_ESTIMATED_HEIGHT = 210;
const PADDING = 12;

const cardStyle = computed(() => {
  if (typeof window === 'undefined') {
    return { left: '16px', top: '16px' };
  }
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  let left = props.anchorRect.right + 12;
  if (left + CARD_WIDTH > vw - PADDING) {
    left = Math.max(PADDING, props.anchorRect.left - CARD_WIDTH - 12);
  }
  const top = clamp(
    props.anchorRect.top - 8,
    PADDING,
    Math.max(PADDING, vh - CARD_ESTIMATED_HEIGHT - PADDING),
  );
  return {
    left: `${Math.round(left)}px`,
    top: `${Math.round(top)}px`,
  };
});

function statusMeta(status: VisibleRunStatus | null | undefined): {
  label: string;
  variant: 'accent' | 'warning' | 'danger' | 'neutral';
} | null {
  if (!status || status === 'completed') return null;
  if (status === 'queued') return { label: '排队中', variant: 'accent' };
  if (status === 'running') return { label: '生成中', variant: 'accent' };
  if (status === 'cancelling') return { label: '取消中', variant: 'warning' };
  if (status === 'cancelled') return { label: '已取消', variant: 'warning' };
  if (status === 'interrupted') return { label: '已中断', variant: 'danger' };
  if (status === 'failed') return { label: '生成失败', variant: 'danger' };
  return null;
}

const firstTurn = computed(() => props.preview?.first_turn ?? null);
const turnStatus = computed(() => statusMeta(firstTurn.value?.visible_status));
</script>

<template>
  <div
    data-testid="panorama-hover-card"
    role="tooltip"
    :style="cardStyle"
    class="pointer-events-none fixed z-[70] w-[312px] rounded-[var(--radius-lg)] border border-[var(--border-default)] bg-[var(--bg-surface)]/98 p-3 shadow-[var(--shadow-popover)] backdrop-blur-md"
  >
    <!-- 完整标题 -->
    <div class="flex items-start justify-between gap-2">
      <p class="text-xs font-semibold leading-snug text-[var(--text-primary)] break-words">
        {{ node.title }}
      </p>
      <Badge v-if="node.active_run?.has_pending_approval" variant="warning" class="shrink-0">
        待审批
      </Badge>
      <Badge v-else-if="turnStatus" :variant="turnStatus.variant" class="shrink-0">
        {{ turnStatus.label }}
      </Badge>
    </div>

    <div class="mt-2 border-t border-[var(--border-default)]/70 pt-2">
      <div
        v-if="loading && !preview"
        class="flex items-center gap-1.5 py-1 text-[11px] text-[var(--text-muted)]"
      >
        <Loader2 :size="12" class="animate-spin text-[var(--accent-primary)]" />
        正在加载首问与回答预览…
      </div>

      <div
        v-else-if="!firstTurn"
        class="flex items-center gap-1.5 py-1 text-[11px] text-[var(--text-muted)]"
      >
        <MessageSquare :size="12" :stroke-width="1.75" />
        该节点暂无问答记录
      </div>

      <div v-else class="space-y-1.5 text-xs">
        <div>
          <span class="text-[10px] font-medium text-[var(--text-muted)]">首问</span>
          <p class="mt-0.5 line-clamp-2 leading-relaxed text-[var(--text-primary)]">
            {{ formatExcerpt(firstTurn.question) }}
          </p>
        </div>

        <div>
          <span class="text-[10px] font-medium text-[var(--text-muted)]">回答预览</span>
          <p
            v-if="firstTurn.answer"
            class="mt-0.5 line-clamp-3 leading-relaxed text-[var(--text-secondary)]"
          >
            {{ formatExcerpt(firstTurn.answer) }}
          </p>
          <p v-else class="mt-0.5 text-[11px] text-[var(--text-muted)]">
            {{
              firstTurn.visible_status === 'queued' || firstTurn.visible_status === 'running'
                ? '正在生成回答中…'
                : '暂无回答正文'
            }}
          </p>
        </div>
      </div>
    </div>
  </div>
</template>
