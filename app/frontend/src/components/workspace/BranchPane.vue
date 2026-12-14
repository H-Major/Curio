<script setup lang="ts">
import { computed } from 'vue';
import { AlertCircle, ArrowUpRight, Loader2 } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore } from '@/stores';
import type { AnchorInput, AnchorRecord, BranchSourceInfo } from '@/types/api';
import Composer from './Composer.vue';
import HistoricalBanner from './HistoricalBanner.vue';
import MessageList from './MessageList.vue';
import SourceAnchorBar from './SourceAnchorBar.vue';

const props = withDefaults(
  defineProps<{
    branchId: string;
    role: 'single' | 'parent' | 'current';
    loadError?: string | null;
    showLocateInParent?: boolean;
  }>(),
  {
    loadError: null,
    showLocateInParent: false,
  },
);

const emit = defineEmits<{
  'jump-child': [branchId: string];
  'jump-parent': [source: BranchSourceInfo];
  'locate-parent': [source: BranchSourceInfo];
  'focus-branch': [branchId: string];
  'open-anchor-popover': [
    payload: {
      anchors: AnchorRecord[];
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  'valid-selection': [
    payload: {
      branchId: string;
      anchor: AnchorInput;
      rect: { top: number; left: number; width: number; height: number };
    },
  ];
  reload: [branchId: string];
  'focus-model-picker': [];
}>();

const branchStore = useBranchStore();

const branch = computed(() => branchStore.branchesById[props.branchId] ?? null);
const isLoading = computed(() => branchStore.isBranchLoading(props.branchId));
const historicalView = computed(() => branchStore.historicalViewByBranch[props.branchId] ?? null);
const isHistorical = computed(() => Boolean(historicalView.value?.is_historical));
const isDualPane = computed(() => props.role !== 'single');
const paneRole = computed<'primary' | 'parent'>(() =>
  props.role === 'parent' ? 'parent' : 'primary',
);

async function handleSwitchVersion(versionId: string) {
  try {
    await branchStore.openVersionView(versionId);
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '加载版本失败', { variant: 'danger' });
  }
}

async function handleRegenerate(payload: {
  messageId: string;
  answerVersionId: string;
  model: string | null;
  effort: string | null;
}) {
  try {
    await branchStore.regenerateTurn(
      props.branchId,
      payload.messageId,
      payload.answerVersionId,
      { model: payload.model, effort: payload.effort },
    );
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '重新生成失败', { variant: 'danger' });
  }
}

async function handleRetryRun(runId: string) {
  try {
    await branchStore.retryRun(props.branchId, runId);
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '原样重试失败', { variant: 'danger' });
  }
}

function handleValidSelection(payload: {
  anchor: AnchorInput;
  rect: { top: number; left: number; width: number; height: number };
}) {
  emit('valid-selection', {
    branchId: props.branchId,
    anchor: payload.anchor,
    rect: payload.rect,
  });
}
</script>

<template>
  <section
    class="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
    :class="role === 'parent' ? 'bg-[var(--bg-sidebar)]/35' : 'bg-[var(--bg-canvas)]'"
    :aria-label="
      role === 'parent' ? '上一层对话面板' : role === 'current' ? '当前层对话面板' : '当前对话工作区'
    "
    :data-testid="`branch-pane-${role}`"
    :data-branch-id="branchId"
  >
    <!-- 双层视图下的层级标识条 -->
    <div
      v-if="isDualPane"
      class="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-[var(--border-default)] bg-[var(--bg-sidebar)]/55 px-3"
    >
      <div class="flex min-w-0 items-center gap-2">
        <span
          class="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium"
          :class="
            role === 'current'
              ? 'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]'
              : 'bg-[var(--bg-subtle)] text-[var(--text-secondary)]'
          "
        >
          {{ role === 'parent' ? '上一层' : '当前层' }}
        </span>
        <span
          class="truncate text-xs font-medium text-[var(--text-primary)]"
          :title="branch?.title ?? ''"
        >
          {{ branch?.title ?? '加载中…' }}
        </span>
      </div>
      <Button
        v-if="role === 'parent'"
        variant="ghost"
        size="xs"
        class="shrink-0"
        data-testid="focus-parent-branch"
        title="切换到该分支作为当前对话"
        @click="emit('focus-branch', branchId)"
      >
        <ArrowUpRight :size="13" :stroke-width="1.75" />
        进入此层
      </Button>
    </div>

    <!-- 子分支来源锚点栏 -->
    <SourceAnchorBar
      v-if="branch?.source"
      :source="branch.source"
      :show-locate-in-parent="showLocateInParent"
      @jump-parent="emit('jump-parent', $event)"
      @locate-parent="emit('locate-parent', $event)"
    />

    <!-- 历史只读版本提示条 -->
    <HistoricalBanner
      v-if="isHistorical && historicalView"
      :version-index="historicalView.version.version_index"
      @return-current="branchStore.exitHistoricalView(branchId)"
    />

    <!-- 加载与错误兜底 -->
    <div
      v-if="isLoading && !branch"
      class="flex flex-1 items-center justify-center gap-2 text-xs text-[var(--text-secondary)]"
    >
      <Loader2 :size="16" class="animate-spin text-[var(--accent-primary)]" />
      正在加载对话脉络…
    </div>

    <div
      v-else-if="loadError && !branch"
      class="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center"
    >
      <AlertCircle :size="24" class="text-[var(--status-danger)]" />
      <p class="text-sm text-[var(--text-primary)]">{{ loadError }}</p>
      <Button size="sm" variant="outline" @click="emit('reload', branchId)">
        重新加载
      </Button>
    </div>

    <!-- 对话流与底部输入区 -->
    <template v-else-if="branch">
      <MessageList
        :branch="branch"
        :historical-view="historicalView"
        :compact="isDualPane"
        :pane-role="paneRole"
        @jump-child="emit('jump-child', $event)"
        @open-anchor-popover="emit('open-anchor-popover', $event)"
        @valid-selection="handleValidSelection"
        @switch-version="handleSwitchVersion"
        @regenerate="handleRegenerate"
        @retry="handleRetryRun"
      />

      <!-- 历史只读态隐藏输入框，返回当前路径自动恢复草稿 -->
      <Composer
        v-if="!isHistorical"
        :branch-id="branchId"
        :compact="isDualPane"
        @focus-model-picker="emit('focus-model-picker')"
      />
    </template>
  </section>
</template>
