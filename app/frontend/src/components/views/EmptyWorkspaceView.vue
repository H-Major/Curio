<script setup lang="ts">
import { inject } from 'vue';
import { FolderTree, Plus, Sparkles } from 'lucide-vue-next';
import SidebarTrigger from '@/components/layout/SidebarTrigger.vue';
import Button from '@/components/ui/Button.vue';
import { useNavigation } from '@/composables/workspaceNavigation';
import { useTreeStore } from '@/stores';

const treeStore = useTreeStore();
const navigation = useNavigation();

const workspaceActions = inject<{
  isMobile: { value: boolean };
  isSidebarCollapsed: { value: boolean };
  openSidebar: () => void;
  openCreateTree: () => void;
  navigateToBranch: (treeId: string, branchId: string) => void;
}>('workspaceActions');
</script>

<template>
  <div class="flex h-full flex-col">
    <header
      class="flex h-[var(--workspace-header-height)] shrink-0 items-center gap-2 bg-[var(--bg-canvas)] px-3 sm:px-4"
    >
      <SidebarTrigger
        v-if="workspaceActions?.isMobile.value || workspaceActions?.isSidebarCollapsed.value"
        :mobile="workspaceActions.isMobile.value"
        class="focus-visible:outline-[var(--text-secondary)]"
        @click="workspaceActions.openSidebar()"
      />
      <span class="sidebar-heading text-sm font-medium text-[var(--text-secondary)]">CurioTree</span>
    </header>

    <div :inert="navigation?.blocked.value" class="flex flex-1 items-center justify-center p-6">
      <div
        class="w-full max-w-md rounded-[var(--radius-xl)] border border-[var(--border-default)] bg-[var(--bg-surface)] p-7 text-center shadow-[var(--shadow-bubble)]"
      >
        <div
          class="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]"
        >
          <Sparkles :size="22" :stroke-width="1.75" />
        </div>
        <h1 class="text-lg font-semibold text-[var(--text-primary)]">
          欢迎来到 CurioTree（好奇树）
        </h1>
        <p class="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
          点击左上角 ＋ 开始新对话。你可以按项目分类管理多个对话，随时切换主题。
        </p>

        <div class="mt-6 flex flex-col gap-2.5">
          <Button class="w-full" @click="workspaceActions?.openCreateTree()">
            <Plus :size="16" :stroke-width="1.75" />
            新建对话
          </Button>

          <div v-if="treeStore.trees.length > 0" class="pt-2 text-left">
            <p class="mb-1.5 text-[11px] font-medium text-[var(--text-muted)]">或继续已有对话</p>
            <div class="space-y-1">
              <button
                v-for="tree in treeStore.trees.slice(0, 4)"
                :key="tree.id"
                type="button"
                class="flex w-full items-center justify-between rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
                @click="workspaceActions?.navigateToBranch(tree.id, tree.root_branch_id)"
              >
                <span class="flex min-w-0 items-center gap-2">
                  <FolderTree
                    :size="14"
                    :stroke-width="1.75"
                    class="shrink-0 text-[var(--accent-primary)]"
                  />
                  <span class="truncate font-medium">{{ tree.title }}</span>
                </span>
                <span class="shrink-0 text-[11px] text-[var(--text-muted)]">
                  {{ tree.branch_count > 1 ? '含 ' + (tree.branch_count - 1) + ' 个分支' : '主对话' }}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
