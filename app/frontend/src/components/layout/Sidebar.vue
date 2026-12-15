<script setup lang="ts">
import { computed } from 'vue';
import { CheckCircle2, Settings } from 'lucide-vue-next';
import Alert from '@/components/ui/Alert.vue';
import Button from '@/components/ui/Button.vue';
import ModelEffortPicker from '@/components/workspace/ModelEffortPicker.vue';
import UsageBar from '@/components/workspace/UsageBar.vue';
import { pushToast } from '@/lib/toast';
import { useRunStore, useSettingsStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';
import BranchTree from './BranchTree.vue';
import TreeSelector from './TreeSelector.vue';

defineProps<{
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  'select-tree': [treeId: string, rootBranchId: string];
  'create-tree': [];
  'rename-tree': [treeId: string, title: string];
  'export-tree': [treeId: string];
  'delete-tree': [treeId: string, title: string, branchCount: number];
  'select-branch': [branchId: string];
  'rename-branch': [branch: BranchNodeSummary];
  'delete-branch': [branch: BranchNodeSummary];
  'open-panorama': [];
  'open-settings': [];
}>();

const runStore = useRunStore();
const settingsStore = useSettingsStore();

const wsStatusLabel = computed(() => {
  if (runStore.wsState === 'connected') return '实时连接正常';
  if (runStore.wsState === 'reconnecting' || runStore.wsState === 'connecting') return '正在重连…';
  return '离线';
});

async function handleConfirmFirstUse() {
  try {
    await settingsStore.confirmFirstUse();
    pushToast('已确认默认模型与思考强度', { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '确认默认组合失败', { variant: 'danger' });
  }
}
</script>

<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <TreeSelector
      @select-tree="(treeId, rootId) => emit('select-tree', treeId, rootId)"
      @create-tree="emit('create-tree')"
      @rename-tree="(treeId, title) => emit('rename-tree', treeId, title)"
      @export-tree="emit('export-tree', $event)"
      @delete-tree="(treeId, title, count) => emit('delete-tree', treeId, title, count)"
      @open-panorama="emit('open-panorama')"
    />

    <BranchTree
      :active-branch-id="activeBranchId"
      @select="emit('select-branch', $event)"
      @rename="emit('rename-branch', $event)"
      @delete="emit('delete-branch', $event)"
    />

    <!-- 侧栏底部功能区：从上到下依次为 剩余额度 / 模型思考设置 / 设置 -->
    <div
      data-testid="sidebar-bottom-panel"
      class="shrink-0 space-y-2 border-t border-[var(--border-default)]/80 px-2.5 pt-2.5 pb-2"
    >
      <!-- 1. 5h 与 Week 剩余额度 -->
      <div
        data-testid="sidebar-usage-section"
        class="rounded-[var(--radius-md)] border border-[var(--border-default)]/70 bg-[var(--bg-canvas)]/70 px-2.5 py-2"
      >
        <UsageBar :show-context="false" stacked />
      </div>

      <!-- 2. 模型及思考强度设置 -->
      <div data-testid="sidebar-model-effort-section" class="space-y-1.5">
        <Alert
          v-if="settingsStore.needsFirstUseConfirmation && settingsStore.capabilities?.auth_status !== 'unauthenticated'"
          variant="info"
          class="flex-col items-stretch gap-1.5 px-2.5 py-2"
        >
          <div class="flex items-start gap-1.5 text-[11px] leading-snug">
            <CheckCircle2 :size="13" :stroke-width="1.75" class="mt-0.5 shrink-0 text-[var(--accent-primary)]" />
            <span class="min-w-0 text-[var(--text-secondary)]">
              首次使用请确认：{{ settingsStore.effectiveModelLabel }} · {{ settingsStore.effectiveEffortLabel }}
            </span>
          </div>
          <Button size="xs" class="w-full" @click="handleConfirmFirstUse">
            确认当前组合
          </Button>
        </Alert>

        <ModelEffortPicker
          :model="settingsStore.globalSettings.model"
          :effort="settingsStore.globalSettings.effort"
          stacked
          menu-side="top"
          @update:model="settingsStore.selectGlobalModel($event)"
          @update:effort="settingsStore.selectGlobalEffort($event)"
        />
      </div>

      <!-- 3. 设置入口 -->
      <div data-testid="sidebar-settings-section" class="pt-0.5">
        <button
          type="button"
          class="flex w-full cursor-pointer items-center justify-between rounded-[var(--radius-md)] px-2 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          @click="emit('open-settings')"
        >
          <span class="flex shrink-0 items-center gap-2 whitespace-nowrap">
            <Settings :size="15" :stroke-width="1.75" />
            设置
          </span>
          <span
            class="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[11px] text-[var(--text-muted)]"
            :title="wsStatusLabel"
          >
            <span
              class="inline-block h-2 w-2 rounded-full"
              :class="{
                'bg-[var(--status-success)]': runStore.wsState === 'connected',
                'bg-[var(--status-warning)] curio-status-pulse':
                  runStore.wsState === 'connecting' || runStore.wsState === 'reconnecting',
                'bg-[var(--status-danger)]': runStore.wsState === 'disconnected',
              }"
            />
            <span>{{ runStore.wsState === 'connected' ? '在线' : wsStatusLabel }}</span>
          </span>
        </button>
      </div>
    </div>
  </div>
</template>
