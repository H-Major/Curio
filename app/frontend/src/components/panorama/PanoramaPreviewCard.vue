<script setup lang="ts">
import { computed } from 'vue';
import { ArrowUpRight, Loader2, MessageSquare, Quote, X } from 'lucide-vue-next';
import Badge from '@/components/ui/Badge.vue';
import Button from '@/components/ui/Button.vue';
import { formatExcerpt } from '@/lib/branchPreview';
import type { BranchNodeSummary, BranchPreview, VisibleRunStatus } from '@/types/api';

const props = defineProps<{
  node: BranchNodeSummary;
  ancestorPath: BranchNodeSummary[];
  preview: BranchPreview | null;
  loading: boolean;
  isCurrentBranch: boolean;
}>();

const emit = defineEmits<{
  enter: [branchId: string];
  close: [];
}>();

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

const latestTurn = computed(() => props.preview?.latest_turn ?? null);
const firstTurn = computed(() => props.preview?.first_turn ?? null);
const hasDistinctFirstAndLatest = computed(
  () =>
    Boolean(
      firstTurn.value &&
        latestTurn.value &&
        firstTurn.value.question_message_id !== latestTurn.value.question_message_id,
    ),
);

const nodeStatus = computed(() => {
  if (props.node.active_run?.has_pending_approval) {
    return { label: '等待审批', variant: 'warning' as const };
  }
  return statusMeta(props.node.active_run?.visible_status ?? props.node.last_visible_status);
});
</script>

<template>
  <aside
    data-testid="panorama-preview-card"
    aria-label="节点轻量预览"
    class="pointer-events-auto fixed right-4 bottom-16 z-[65] flex max-h-[min(520px,calc(100vh-140px))] w-[min(360px,calc(100vw-32px))] flex-col overflow-hidden rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)]/96 shadow-[var(--shadow-modal)] backdrop-blur-md sm:top-16 sm:bottom-auto"
    @mousedown.stop
    @wheel.stop
  >
    <!-- 顶部标题与关闭 -->
    <div class="flex items-start justify-between gap-2 border-b border-[var(--border-default)] px-4 py-3">
      <div class="min-w-0 flex-1">
        <div class="flex flex-wrap items-center gap-1.5">
          <Badge v-if="isCurrentBranch" variant="accent">当前所在</Badge>
          <Badge v-if="nodeStatus" :variant="nodeStatus.variant">
            {{ nodeStatus.label }}
          </Badge>
          <span class="text-[11px] text-[var(--text-muted)]">第 {{ node.depth + 1 }} 层</span>
        </div>
        <h3 class="mt-1 text-sm font-semibold leading-snug text-[var(--text-primary)] break-words">
          {{ node.title }}
        </h3>
        <p
          v-if="ancestorPath.length > 1"
          class="mt-1 truncate text-[11px] text-[var(--text-muted)]"
          :title="ancestorPath.map((n) => n.title).join(' / ')"
        >
          {{ ancestorPath.map((n) => n.title).join(' / ') }}
        </p>
      </div>
      <button
        type="button"
        data-testid="panorama-preview-close"
        aria-label="关闭节点预览"
        class="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
        @click="emit('close')"
      >
        <X :size="15" :stroke-width="1.75" />
      </button>
    </div>

    <!-- 中部：来源引文 + 最近问答摘要 -->
    <div class="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3 text-xs">
      <div
        v-if="loading && !preview"
        class="flex items-center gap-2 py-6 text-[var(--text-muted)]"
      >
        <Loader2 :size="14" class="animate-spin text-[var(--accent-primary)]" />
        正在加载节点预览…
      </div>

      <template v-else>
        <!-- 来源引文（非根分支） -->
        <div v-if="preview?.source_quote" class="space-y-1">
          <div class="flex items-center gap-1 text-[11px] font-medium text-[var(--text-muted)]">
            <Quote :size="12" :stroke-width="1.75" />
            来源引文
          </div>
          <blockquote
            class="rounded-[var(--radius-md)] border-l-2 border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-2 leading-relaxed text-[var(--text-secondary)] break-words"
          >
            {{ formatExcerpt(preview.source_quote) }}
          </blockquote>
        </div>

        <!-- 无问答 -->
        <div
          v-if="!latestTurn"
          class="flex items-center gap-2 rounded-[var(--radius-md)] border border-dashed border-[var(--border-default)] px-3 py-4 text-[var(--text-muted)]"
        >
          <MessageSquare :size="14" :stroke-width="1.75" />
          该节点还没有问答记录，进入后可直接开始提问。
        </div>

        <!-- 最近问答（若有多轮则清晰标明最近一轮） -->
        <div v-else class="space-y-2.5">
          <div v-if="hasDistinctFirstAndLatest && firstTurn" class="space-y-1">
            <div class="text-[11px] font-medium text-[var(--text-muted)]">首轮提问</div>
            <p class="line-clamp-2 rounded-[var(--radius-sm)] bg-[var(--bg-canvas)] px-2.5 py-1.5 leading-relaxed text-[var(--text-secondary)]">
              {{ formatExcerpt(firstTurn.question) }}
            </p>
          </div>

          <div class="space-y-1.5">
            <div class="flex items-center justify-between">
              <span class="text-[11px] font-medium text-[var(--text-muted)]">
                {{ hasDistinctFirstAndLatest ? '最近一轮问答' : '当前问答' }}
              </span>
              <Badge
                v-if="statusMeta(latestTurn.visible_status)"
                :variant="statusMeta(latestTurn.visible_status)!.variant"
              >
                {{ statusMeta(latestTurn.visible_status)!.label }}
              </Badge>
            </div>
            <div
              class="rounded-[var(--radius-md)] border border-[var(--accent-primary)]/30 bg-[var(--bg-user-bubble)] px-2.5 py-2 leading-relaxed text-[var(--text-primary)]"
            >
              {{ formatExcerpt(latestTurn.question) }}
            </div>
            <div
              v-if="latestTurn.answer"
              class="rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-2.5 py-2 leading-relaxed text-[var(--text-secondary)]"
            >
              {{ formatExcerpt(latestTurn.answer) }}
            </div>
            <p v-else class="text-[11px] text-[var(--text-muted)]">
              {{
                latestTurn.visible_status === 'queued' || latestTurn.visible_status === 'running'
                  ? 'AI 正在生成回答…'
                  : '暂无回答正文'
              }}
            </p>
          </div>
        </div>
      </template>
    </div>

    <!-- 底部主操作 -->
    <div class="flex items-center justify-between gap-2 border-t border-[var(--border-default)] bg-[var(--bg-sidebar)]/50 px-4 py-2.5">
      <span class="text-[11px] text-[var(--text-muted)]">双击节点也可直接进入</span>
      <Button
        size="sm"
        data-testid="panorama-enter-branch"
        @click="emit('enter', node.id)"
      >
        进入对话
        <ArrowUpRight :size="14" :stroke-width="1.75" />
      </Button>
    </div>
  </aside>
</template>
