<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { AlertCircle, Loader2 } from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import AnchorBranchesPopover from '@/components/workspace/AnchorBranchesPopover.vue';
import ChildBranchDrawer from '@/components/workspace/ChildBranchDrawer.vue';
import Composer from '@/components/workspace/Composer.vue';
import HistoricalBanner from '@/components/workspace/HistoricalBanner.vue';
import MessageList from '@/components/workspace/MessageList.vue';
import SelectionPopover from '@/components/workspace/SelectionPopover.vue';
import SourceAnchorBar from '@/components/workspace/SourceAnchorBar.vue';
import WorkspaceHeader from '@/components/workspace/WorkspaceHeader.vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useTreeStore } from '@/stores';
import type { AnchorInput, AnchorRecord, BranchSourceInfo } from '@/types/api';

const props = defineProps<{
  treeId: string;
  branchId: string;
}>();

const router = useRouter();
const treeStore = useTreeStore();
const branchStore = useBranchStore();

const workspaceActions = inject<{
  isMobile: { value: boolean };
  isSidebarCollapsed: { value: boolean };
  openSidebar: () => void;
}>('workspaceActions');

const loadError = ref<string | null>(null);
const anchorPopover = ref<{
  anchors: AnchorRecord[];
  rect: { top: number; left: number; width: number; height: number };
} | null>(null);

const currentBranch = computed(() => branchStore.branchesById[props.branchId] ?? null);
const ancestorPath = computed(() => treeStore.getAncestorPath(props.branchId));
const historicalView = computed(() => branchStore.historicalViewByBranch[props.branchId] ?? null);
const isHistorical = computed(() => Boolean(historicalView.value?.is_historical));

async function syncRouteTarget(treeId: string, branchId: string) {
  loadError.value = null;
  anchorPopover.value = null;
  branchStore.clearActiveSelection();

  try {
    if (treeStore.currentTreeId !== treeId || !treeStore.treeDetailsById[treeId]) {
      await treeStore.loadTree(treeId);
    }
    if (!treeStore.hasBranch(branchId)) {
      const fallbackRoot = treeStore.treeDetailsById[treeId]?.root_branch_id;
      if (fallbackRoot && fallbackRoot !== branchId) {
        await router.replace({
          name: 'branch',
          params: { treeId, branchId: fallbackRoot },
        });
        return;
      }
      await router.replace({ name: 'home' });
      return;
    }
    treeStore.expandAncestors(branchId);
    await branchStore.loadBranch(branchId);
  } catch (err) {
    loadError.value = err instanceof Error ? err.message : '加载分支失败';
    // 若树或分支不存在则回退到首页
    if (treeStore.trees.length > 0) {
      const first = treeStore.trees[0];
      if (first.id !== treeId) {
        await router.replace({
          name: 'branch',
          params: { treeId: first.id, branchId: first.root_branch_id },
        });
        return;
      }
    }
  }
}

watch(
  () => [props.treeId, props.branchId] as const,
  ([tId, bId]) => {
    void syncRouteTarget(tId, bId);
  },
  { immediate: true },
);

function navigateBranch(targetBranchId: string) {
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  void router.push({
    name: 'branch',
    params: { treeId: props.treeId, branchId: targetBranchId },
  });
}

async function handleJumpToParent(source: BranchSourceInfo) {
  anchorPopover.value = null;
  branchStore.clearActiveSelection();
  try {
    await branchStore.openVersionView(source.anchor.message_version_id, source.anchor);
    await router.push({
      name: 'branch',
      params: { treeId: props.treeId, branchId: source.parent_branch_id },
    });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '跳回父分支失败', { variant: 'danger' });
  }
}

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
  branchStore.setActiveSelection({
    branchId: props.branchId,
    anchor: payload.anchor,
    rect: payload.rect,
  });
}

function handleOpenCreateDrawer() {
  const sel = branchStore.activeSelection;
  if (!sel) return;
  branchStore.openChildDrawer(props.branchId, sel.anchor);
  window.getSelection()?.removeAllRanges();
}

function handleChildBranchCreated(result: { treeId: string; branchId: string; runId: string | null }) {
  pushToast('已创建子分支并开始回答首问', { variant: 'success' });
  void router.push({
    name: 'branch',
    params: { treeId: result.treeId || props.treeId, branchId: result.branchId },
  });
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <!-- 顶部面包屑导航 -->
    <WorkspaceHeader
      :ancestor-path="ancestorPath"
      :is-mobile="workspaceActions?.isMobile.value ?? false"
      :is-sidebar-collapsed="workspaceActions?.isSidebarCollapsed.value ?? false"
      @open-sidebar="workspaceActions?.openSidebar()"
      @select-branch="navigateBranch"
    />

    <!-- 子分支来源锚点栏 -->
    <SourceAnchorBar
      v-if="currentBranch?.source"
      :source="currentBranch.source"
      @jump-parent="handleJumpToParent"
    />

    <!-- 历史只读版本提示条 -->
    <HistoricalBanner
      v-if="isHistorical && historicalView"
      :version-index="historicalView.version.version_index"
      @return-current="branchStore.exitHistoricalView(branchId)"
    />

    <!-- 加载与错误兜底 -->
    <div
      v-if="branchStore.isLoadingBranch && !currentBranch"
      class="flex flex-1 items-center justify-center gap-2 text-xs text-[var(--text-secondary)]"
    >
      <Loader2 :size="16" class="animate-spin text-[var(--accent-primary)]" />
      正在加载对话脉络…
    </div>

    <div
      v-else-if="loadError && !currentBranch"
      class="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center"
    >
      <AlertCircle :size="24" class="text-[var(--status-danger)]" />
      <p class="text-sm text-[var(--text-primary)]">{{ loadError }}</p>
      <Button size="sm" variant="outline" @click="syncRouteTarget(treeId, branchId)">
        重新加载
      </Button>
    </div>

    <!-- 主对话流与底部输入区 -->
    <template v-else-if="currentBranch">
      <MessageList
        :branch="currentBranch"
        :historical-view="historicalView"
        @jump-child="navigateBranch"
        @open-anchor-popover="anchorPopover = $event"
        @valid-selection="handleValidSelection"
        @switch-version="handleSwitchVersion"
        @regenerate="handleRegenerate"
        @retry="handleRetryRun"
      />

      <!-- 历史只读态隐藏输入框，返回当前路径自动恢复草稿 -->
      <Composer v-if="!isHistorical" :branch-id="branchId" />
    </template>

    <!-- 划词正上方浮条（靠近顶部自动翻转下方） -->
    <SelectionPopover
      v-if="branchStore.activeSelection && branchStore.activeSelection.branchId === branchId && !isHistorical"
      :selection="branchStore.activeSelection"
      @create-child="handleOpenCreateDrawer"
      @dismiss="branchStore.clearActiveSelection()"
    />

    <!-- 重叠锚点多子分支选择浮层 -->
    <AnchorBranchesPopover
      v-if="anchorPopover"
      :anchors="anchorPopover.anchors"
      :rect="anchorPopover.rect"
      @select-branch="navigateBranch"
      @close="anchorPopover = null"
    />

    <!-- 右侧新建子分支抽屉（含 preparing 冻结态） -->
    <ChildBranchDrawer @created="handleChildBranchCreated" />
  </div>
</template>
