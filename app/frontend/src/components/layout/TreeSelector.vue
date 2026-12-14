<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  ChevronDown,
  Download,
  FolderTree,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import { useTreeStore } from '@/stores';

const emit = defineEmits<{
  'select-tree': [treeId: string, rootBranchId: string];
  'create-tree': [];
  'rename-tree': [treeId: string, currentTitle: string];
  'export-tree': [treeId: string];
  'delete-tree': [treeId: string, title: string, branchCount: number];
  'open-panorama': [];
}>();

const treeStore = useTreeStore();
const switcherRef = ref<InstanceType<typeof DropdownMenu> | null>(null);

const currentSummary = computed(() => {
  if (!treeStore.currentTreeId) return null;
  return treeStore.trees.find((t) => t.id === treeStore.currentTreeId) ?? null;
});
</script>

<template>
  <div class="space-y-1.5 border-b border-[var(--border-default)] px-3 py-2.5">
    <!-- 第一行：学习树选择器占满整行 -->
    <div data-testid="tree-switcher-row" class="flex min-w-0 items-center">
      <DropdownMenu ref="switcherRef" wrapper-class="min-w-0 flex-1" class="w-60" align="left">
        <template #trigger>
          <button
            type="button"
            class="flex h-8 w-full min-w-0 items-center justify-between gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 text-left text-xs font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
            aria-label="切换学习树"
          >
            <span class="flex min-w-0 items-center gap-1.5">
              <FolderTree :size="15" :stroke-width="1.75" class="shrink-0 text-[var(--accent-primary)]" />
              <span class="truncate">
                {{ currentSummary?.title ?? '选择学习树' }}
              </span>
            </span>
            <ChevronDown :size="14" :stroke-width="1.75" class="shrink-0 text-[var(--text-muted)]" />
          </button>
        </template>

        <template #default="{ close }">
          <div class="max-h-60 overflow-y-auto py-0.5">
            <div
              v-if="treeStore.trees.length === 0"
              class="px-2.5 py-2 text-xs text-[var(--text-muted)]"
            >
              暂无学习树
            </div>
            <button
              v-for="tree in treeStore.trees"
              :key="tree.id"
              type="button"
              role="menuitem"
              class="flex w-full items-center justify-between gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-[var(--bg-subtle)]"
              :class="
                tree.id === treeStore.currentTreeId
                  ? 'bg-[var(--accent-primary-soft)] font-medium text-[var(--accent-primary)]'
                  : 'text-[var(--text-primary)]'
              "
              @click="
                emit('select-tree', tree.id, tree.root_branch_id);
                close();
              "
            >
              <span class="truncate">{{ tree.title }}</span>
              <span class="shrink-0 text-[11px] text-[var(--text-muted)]">
                {{ tree.branch_count }}
              </span>
            </button>
          </div>
          <div class="my-1 h-px bg-[var(--border-default)]" />
          <button
            type="button"
            role="menuitem"
            class="flex w-full items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-xs font-medium text-[var(--accent-primary)] hover:bg-[var(--bg-subtle)]"
            @click="
              emit('create-tree');
              close();
            "
          >
            <Plus :size="14" :stroke-width="1.75" />
            新建学习树
          </button>
        </template>
      </DropdownMenu>
    </div>

    <!-- 第二行：左侧放置新建（+）与操作菜单（…），最右侧放置 1.5 宽高比主题色全景图按钮 -->
    <div data-testid="tree-actions-row" class="flex items-center justify-between gap-1.5">
      <div class="flex items-center gap-1.5">
        <Button
          variant="ghost"
          size="iconSm"
          class="shrink-0"
          title="新建学习树"
          aria-label="新建学习树"
          @click="emit('create-tree')"
        >
          <Plus :size="15" :stroke-width="1.75" />
        </Button>

        <DropdownMenu v-if="currentSummary" wrapper-class="shrink-0" align="left" class="w-44">
          <template #trigger>
            <Button
              variant="ghost"
              size="iconSm"
              class="shrink-0"
              title="学习树操作"
              aria-label="学习树操作"
            >
              <MoreHorizontal :size="15" :stroke-width="1.75" />
            </Button>
          </template>
          <template #default="{ close }">
            <button
              type="button"
              role="menuitem"
              class="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
              @click="
                emit('rename-tree', currentSummary.id, currentSummary.title);
                close();
              "
            >
              <Pencil :size="14" :stroke-width="1.75" />
              重命名学习树
            </button>
            <button
              type="button"
              role="menuitem"
              class="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
              @click="
                emit('export-tree', currentSummary.id);
                close();
              "
            >
              <Download :size="14" :stroke-width="1.75" />
              导出单树 JSON
            </button>
            <div class="my-1 h-px bg-[var(--border-default)]" />
            <button
              type="button"
              role="menuitem"
              class="flex w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-xs text-[var(--status-danger)] hover:bg-[var(--status-danger-soft)]"
              @click="
                emit('delete-tree', currentSummary.id, currentSummary.title, currentSummary.branch_count);
                close();
              "
            >
              <Trash2 :size="14" :stroke-width="1.75" />
              删除学习树
            </button>
          </template>
        </DropdownMenu>
      </div>

      <!-- 全景图按钮（宽高比 1.5：42×28px，浅色底 + 浅主题色横向树形全景图标） -->
      <button
        type="button"
        data-testid="open-panorama-button"
        :disabled="!currentSummary"
        :title="currentSummary ? '打开当前学习树全景图' : '请先选择或创建学习树'"
        aria-label="全景图"
        class="inline-flex h-7 w-[42px] shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] bg-[var(--bg-subtle)] text-[var(--accent-primary)]/70 transition-colors hover:bg-[var(--border-default)] hover:text-[var(--accent-primary)] disabled:cursor-not-allowed disabled:opacity-45"
        @click="currentSummary && emit('open-panorama')"
      >
        <svg
          width="21"
          height="14"
          viewBox="0 0 24 16"
          fill="none"
          aria-hidden="true"
          class="shrink-0"
        >
          <path
            d="M3.5 8H7.5M7.5 8C9.2 8 9.2 4.5 11.2 4.5M7.5 8C9.2 8 9.2 11.5 11.2 11.5M12.5 4.5H15.2M15.2 4.5C16.7 4.5 16.7 2.8 18.8 2.8M15.2 4.5C16.7 4.5 16.7 6.5 18.8 6.5M12.5 11.5H15.2M15.2 11.5C16.7 11.5 16.7 9.8 18.8 9.8M15.2 11.5C16.7 11.5 16.7 13.5 18.8 13.5"
            stroke="currentColor"
            stroke-width="1.35"
            stroke-linecap="round"
            stroke-linejoin="round"
          />
          <circle cx="3.2" cy="8" r="1.5" fill="currentColor" />
          <circle cx="11.8" cy="4.5" r="1.35" fill="currentColor" />
          <circle cx="11.8" cy="11.5" r="1.35" fill="currentColor" />
          <circle cx="19.6" cy="2.8" r="1.15" fill="currentColor" />
          <circle cx="19.6" cy="6.5" r="1.15" fill="currentColor" />
          <circle cx="19.6" cy="9.8" r="1.15" fill="currentColor" />
          <circle cx="19.6" cy="13.5" r="1.15" fill="currentColor" />
        </svg>
      </button>
    </div>
  </div>
</template>
