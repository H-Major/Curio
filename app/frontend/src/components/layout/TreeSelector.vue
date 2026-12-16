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

    <!-- 第二行：新建与学习树操作 -->
    <div data-testid="tree-actions-row" class="flex items-center gap-1.5">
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
    </div>
  </div>
</template>
