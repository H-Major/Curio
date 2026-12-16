<script setup lang="ts">
import CodexLogin from '@/components/CodexLogin.vue';
import { computed, onBeforeUnmount, onMounted, provide, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import AppShell from '@/components/layout/AppShell.vue';
import Sidebar from '@/components/layout/Sidebar.vue';
import ConfirmDialog from '@/components/modals/ConfirmDialog.vue';
import RenameDialog from '@/components/modals/RenameDialog.vue';
import HarnessPicker from '@/components/workspace/HarnessPicker.vue';
import SettingsModal from '@/components/modals/SettingsModal.vue';
import ToastContainer from '@/components/modals/ToastContainer.vue';
import PanoramaOverlay from '@/components/panorama/PanoramaOverlay.vue';
import { pushToast } from '@/lib/toast';
import { useBranchStore, useRunStore, useSettingsStore, useTreeStore, useUsageStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

const route = useRoute();
const router = useRouter();

const settingsStore = useSettingsStore();
const treeStore = useTreeStore();
const branchStore = useBranchStore();
const runStore = useRunStore();
const usageStore = useUsageStore();

const appShellRef = ref<InstanceType<typeof AppShell> | null>(null);
const mobileDrawerOpen = ref(false);
const settingsOpen = ref(false);
const panoramaOpen = ref(false);

// 新建/重命名弹窗状态
const newTreeHarnessId = ref('');
const renameModal = ref<{
  open: boolean;
  mode: 'create-tree' | 'rename-tree' | 'rename-branch';
  targetId: string;
  title: string;
  initialValue: string;
  loading: boolean;
}>({
  open: false,
  mode: 'create-tree',
  targetId: '',
  title: '',
  initialValue: '',
  loading: false,
});

// 级联删除分支 / 删除学习树二次确认弹窗状态
const deleteConfirm = ref<{
  open: boolean;
  mode: 'tree' | 'branch';
  targetId: string;
  targetTitle: string;
  affectedCount: number;
  loading: boolean;
}>({
  open: false,
  mode: 'branch',
  targetId: '',
  targetTitle: '',
  affectedCount: 0,
  loading: false,
});

const activeTreeId = computed<string | null>(() =>
  typeof route.params.treeId === 'string' ? route.params.treeId : null,
);

const activeBranchId = computed<string | null>(() =>
  typeof route.params.branchId === 'string' ? route.params.branchId : null,
);

const isMobileRef = computed(() => appShellRef.value?.isMobile ?? false);
const isSidebarCollapsedRef = computed(() => appShellRef.value?.isCollapsed ?? false);

function openSidebar() {
  appShellRef.value?.expandSidebar();
}

function navigateToBranch(treeId: string, branchId: string) {
  mobileDrawerOpen.value = false;
  void router.push({ name: 'branch', params: { treeId, branchId } });
}

function openCreateTreeModal() {
  newTreeHarnessId.value =
    settingsStore.globalSettings.last_root_harness_id ?? settingsStore.activeHarnessId;
  renameModal.value = {
    open: true,
    mode: 'create-tree',
    targetId: '',
    title: '新建学习树',
    initialValue: '',
    loading: false,
  };
}

function openRenameTreeModal(treeId: string, currentTitle: string) {
  renameModal.value = {
    open: true,
    mode: 'rename-tree',
    targetId: treeId,
    title: '重命名学习树',
    initialValue: currentTitle,
    loading: false,
  };
}

function openRenameBranchModal(branch: BranchNodeSummary) {
  renameModal.value = {
    open: true,
    mode: 'rename-branch',
    targetId: branch.id,
    title: '重命名分支',
    initialValue: branch.title,
    loading: false,
  };
}

async function handleRenameOrCreateSubmit(name: string) {
  renameModal.value.loading = true;
  try {
    if (renameModal.value.mode === 'create-tree') {
      const created = await treeStore.createTree(name, newTreeHarnessId.value);
      settingsStore.globalSettings.last_root_harness_id =
        created.root_branch.harness_id ?? newTreeHarnessId.value;
      renameModal.value.open = false;
      pushToast(`已创建学习树「${created.tree.title}」`, { variant: 'success' });
      navigateToBranch(created.tree.id, created.root_branch.id);
    } else if (renameModal.value.mode === 'rename-tree') {
      await treeStore.renameTree(renameModal.value.targetId, name);
      renameModal.value.open = false;
      pushToast('学习树已重命名', { variant: 'success' });
    } else {
      await treeStore.renameBranch(renameModal.value.targetId, name);
      await branchStore.refreshBranchIfLoaded(renameModal.value.targetId);
      renameModal.value.open = false;
      pushToast('分支已重命名', { variant: 'success' });
    }
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '操作失败，请重试', { variant: 'danger' });
  } finally {
    renameModal.value.loading = false;
  }
}

async function handleExportTree(treeId: string) {
  try {
    const payload = await treeStore.exportTree(treeId);
    const json = JSON.stringify(payload, null, 2);
    const blob = new Blob([json], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    const safeTitle = payload.tree.title.replace(/[\\/:*?"<>|]/g, '_');
    link.href = url;
    link.download = `curiotree-${safeTitle}-${payload.tree.id}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    pushToast(`已导出「${payload.tree.title}」JSON 文件`, { variant: 'success' });
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '导出单树 JSON 失败', { variant: 'danger' });
  }
}

function openDeleteTreeConfirm(treeId: string, title: string, branchCount: number) {
  deleteConfirm.value = {
    open: true,
    mode: 'tree',
    targetId: treeId,
    targetTitle: title,
    affectedCount: branchCount,
    loading: false,
  };
}

function openDeleteBranchConfirm(branch: BranchNodeSummary) {
  const descendantCount = treeStore.getDescendantCount(branch.id);
  deleteConfirm.value = {
    open: true,
    mode: 'branch',
    targetId: branch.id,
    targetTitle: branch.title,
    affectedCount: descendantCount,
    loading: false,
  };
}

async function handleConfirmDelete() {
  deleteConfirm.value.loading = true;
  try {
    if (deleteConfirm.value.mode === 'tree') {
      const targetTreeId = deleteConfirm.value.targetId;
      const oldBranches = treeStore.treeDetailsById[targetTreeId]?.branches.map((b) => b.id) ?? [];
      await treeStore.deleteTree(targetTreeId);
      runStore.markBranchesDeleted(oldBranches);
      branchStore.removeDeletedBranches(oldBranches);
      usageStore.removeBranchContext(oldBranches);
      deleteConfirm.value.open = false;
      pushToast(`已删除学习树「${deleteConfirm.value.targetTitle}」`, { variant: 'success' });

      const nextTree = treeStore.trees[0];
      if (nextTree) {
        await router.replace({
          name: 'branch',
          params: { treeId: nextTree.id, branchId: nextTree.root_branch_id },
        });
      } else {
        await router.replace({ name: 'home' });
      }
    } else {
      const { treeId, parentBranchId, deletedIds } = await treeStore.deleteBranch(
        deleteConfirm.value.targetId,
      );
      runStore.markBranchesDeleted(deletedIds);
      branchStore.removeDeletedBranches(deletedIds);
      usageStore.removeBranchContext(deletedIds);
      if (parentBranchId) {
        await branchStore.refreshBranchIfLoaded(parentBranchId);
      }
      deleteConfirm.value.open = false;
      pushToast(`已删除分支「${deleteConfirm.value.targetTitle}」及关联子树`, {
        variant: 'success',
      });

      // 若当前视图在被删子树内，自动切回被删节点的直接父分支
      if (activeBranchId.value && deletedIds.includes(activeBranchId.value)) {
        if (parentBranchId) {
          await router.replace({
            name: 'branch',
            params: { treeId, branchId: parentBranchId },
          });
        } else {
          await router.replace({ name: 'home' });
        }
      }
    }
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '删除失败，请刷新后确认', { variant: 'danger' });
  } finally {
    deleteConfirm.value.loading = false;
  }
}

/**
 * 恢复备份成功后：清空全部 Pinia 缓存、重建 WS 连接、拉取新树列表并重定向路由
 */
async function handleBackupRestored() {
  treeStore.resetAll();
  branchStore.resetAll();
  usageStore.resetAll();
  runStore.resetAllAndReconnect();

  const trees = await treeStore.fetchTrees();
  pushToast('已成功恢复备份并重置本地状态', { variant: 'success' });

  if (trees.length > 0) {
    await treeStore.loadTree(trees[0].id);
    await router.replace({
      name: 'branch',
      params: { treeId: trees[0].id, branchId: trees[0].root_branch_id },
    });
  } else {
    await router.replace({ name: 'home' });
  }
}

provide('workspaceActions', {
  isMobile: isMobileRef,
  isSidebarCollapsed: isSidebarCollapsedRef,
  openSidebar,
  openPanorama: () => {
    if (activeTreeId.value) panoramaOpen.value = true;
  },
  closeMobileSidebar: () => {
    mobileDrawerOpen.value = false;
  },
  openCreateTree: openCreateTreeModal,
  navigateToBranch,
});

async function bootstrapApp() {
  settingsStore.applyLocalPrefsToDom();
  runStore.setBranchRefreshHook((bid) => branchStore.refreshBranchIfLoaded(bid));
  runStore.initWs();

  try {
    await Promise.all([settingsStore.init(), treeStore.fetchTrees()]);
    if (route.name === 'home' && treeStore.trees.length > 0) {
      const first = treeStore.trees[0];
      await router.replace({
        name: 'branch',
        params: { treeId: first.id, branchId: first.root_branch_id },
      });
    }
  } catch (err) {
    pushToast(err instanceof Error ? err.message : '初始化应用数据失败', { variant: 'danger' });
  }
}

onMounted(() => {
  void bootstrapApp();
});

onBeforeUnmount(() => {
  runStore.disposeWs();
});
</script>

<template>
  <AppShell ref="appShellRef" v-model:mobile-drawer-open="mobileDrawerOpen">
    <template #sidebar="{ closeMobile }">
      <Sidebar
        :active-branch-id="activeBranchId"
        @select-tree="
          (treeId, rootId) => {
            navigateToBranch(treeId, rootId);
            closeMobile();
          }
        "
        @create-tree="openCreateTreeModal"
        @rename-tree="openRenameTreeModal"
        @export-tree="handleExportTree"
        @delete-tree="openDeleteTreeConfirm"
        @select-branch="
          (branchId) => {
            if (treeStore.currentTreeId) {
              navigateToBranch(treeStore.currentTreeId, branchId);
              closeMobile();
            }
          }
        "
        @rename-branch="openRenameBranchModal"
        @delete-branch="openDeleteBranchConfirm"
        @open-settings="
          settingsOpen = true;
          closeMobile();
        "
      />
    </template>

    <template #main>
      <CodexLogin v-if="!settingsOpen" />
      <div class="min-h-0 flex-1"><RouterView /></div>
    </template>
  </AppShell>

  <!-- 全景图全屏覆盖浮层（横向暖纸感树形导览、预览、折叠搜索与右键管理） -->
  <PanoramaOverlay
    v-model:open="panoramaOpen"
    :tree-id="activeTreeId"
    :active-branch-id="activeBranchId"
    @select-branch="
      (branchId) => {
        if (activeTreeId) {
          navigateToBranch(activeTreeId, branchId);
        }
      }
    "
    @rename-branch="openRenameBranchModal"
    @delete-branch="openDeleteBranchConfirm"
  />

  <!-- 设置弹窗（居中 Dialog，关闭后停留在当前对话） -->
  <SettingsModal
    v-model:open="settingsOpen"
    @restored-backup="handleBackupRestored"
  />

  <!-- 新建 / 重命名弹窗 -->
  <RenameDialog
    v-model:open="renameModal.open"
    :title="renameModal.title"
    :initial-value="renameModal.initialValue"
    :submit-label="renameModal.mode === 'create-tree' ? '创建' : '保存'"
    :placeholder="renameModal.mode === 'create-tree' ? '例如：深入理解分布式系统' : '请输入新名称'"
    :loading="renameModal.loading"
    @submit="handleRenameOrCreateSubmit"
  >
    <div v-if="renameModal.mode === 'create-tree'" class="flex items-center gap-2">
      <span class="text-xs font-medium text-[var(--text-secondary)]">Harness</span>
      <HarnessPicker v-model="newTreeHarnessId" :disabled="renameModal.loading" />
    </div>
  </RenameDialog>

  <!-- 删除确认弹窗（清晰标明受影响后代分支数量 / 整树删除范围） -->
  <ConfirmDialog
    v-model:open="deleteConfirm.open"
    :title="deleteConfirm.mode === 'tree' ? '确认删除学习树' : '确认删除分支子树'"
    :description="
      deleteConfirm.mode === 'tree'
        ? `确定要永久删除学习树「${deleteConfirm.targetTitle}」吗？该操作会删除根分支及全部后代分支与对话历史。`
        : deleteConfirm.affectedCount > 0
          ? `分支「${deleteConfirm.targetTitle}」包含 ${deleteConfirm.affectedCount} 个后代分支，确认后将级联删除整棵子树（共 ${deleteConfirm.affectedCount + 1} 个分支）并取消其中所有未结束任务。`
          : `确定要删除分支「${deleteConfirm.targetTitle}」吗？该分支上的对话记录及父分支对应高亮将被一并移除。`
    "
    :detail="
      deleteConfirm.mode === 'tree'
        ? `受影响节点数：共 ${deleteConfirm.affectedCount} 个分支。删除后不可直接撤销（可通过数据备份恢复）。`
        : deleteConfirm.affectedCount > 0
          ? `受影响后代分支数量：${deleteConfirm.affectedCount} 个。若当前正位于被删子树中，将自动切回其直接父分支。`
          : '若当前正位于该分支中，删除后将自动切回其直接父分支。'
    "
    :confirm-label="deleteConfirm.mode === 'tree' ? '确认删除整棵树' : '确认级联删除'"
    :danger="true"
    :loading="deleteConfirm.loading"
    @confirm="handleConfirmDelete"
  />

  <ToastContainer />
</template>
