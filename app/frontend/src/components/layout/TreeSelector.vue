<script setup lang="ts">
import { ref } from 'vue';
import {
  Folder,
  Plus,
  ChevronDown,
  MoreHorizontal,
  GripVertical,
  Check,
  Archive,
  Download,
  Pencil,
  ArrowUp,
  ArrowDown,
} from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import { useProjectStore } from '@/stores';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { useSort } from '@/composables/useSort';

const emit = defineEmits<{ 'create-tree': [] }>();
const store = useProjectStore(),
  actions = useCatalogActions(),
  sort = useSort('projects');
const expanded = ref('');
</script>
<template>
  <div class="space-y-1 border-b border-[var(--border-default)] px-3 pt-2.5 pb-1.5">
    <div data-testid="tree-switcher-row" class="flex min-w-0 items-center">
      <DropdownMenu wrapper-class="min-w-0 flex-1" class="w-full" align="left">
        <template #trigger>
          <button
            type="button"
            class="flex h-8 w-full min-w-0 items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
            aria-label="切换项目"
            :title="store.current?.title"
            @click="expanded = ''"
          >
            <Folder :size="15" class="shrink-0 text-[var(--accent-primary)]" />
            <span class="flex-1 truncate text-left">{{ store.current?.title ?? '选择项目' }}</span>
            <ChevronDown :size="14" class="shrink-0 text-[var(--text-muted)]" />
          </button>
        </template>
        <template #default="{ close }">
          <button
            type="button"
            role="menuitem"
            class="flex w-full items-center gap-2 rounded px-2 py-2 text-xs font-medium text-[var(--accent-primary)] hover:bg-[var(--bg-subtle)]"
            @click="
              actions?.project('create');
              close();
            "
          >
            <Plus :size="14" />添加项目
          </button>
          <div
            class="max-h-[55vh] overflow-auto border-t border-[var(--border-default)] pt-1 text-xs"
          >
            <div
              v-for="(p, i) in store.projects"
              :key="p.id"
              @keydown.esc.stop="expanded ? (expanded = '') : close()"
            >
              <div
                class="group flex items-center gap-0.5 rounded px-1 hover:bg-[var(--bg-subtle)]"
                :class="[
                  sort.border(p.id),
                  {
                    'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]':
                      p.id === store.currentId,
                  },
                ]"
                @dragover="sort.over(p.id, $event)"
                @drop.prevent="sort.drop(p.id)"
              >
                <span
                  draggable="true"
                  class="cursor-grab py-2 text-[var(--text-muted)] opacity-50 hover:opacity-100"
                  title="拖动排序"
                  @dragstart="sort.start(p.id, $event)"
                  @dragend="sort.clear"
                  ><GripVertical :size="13"
                /></span>
                <button
                  class="flex min-w-0 flex-1 items-center gap-1 py-2 text-left"
                  role="menuitem"
                  :title="p.title"
                  @click="
                    actions?.selectProject(p.id);
                    close();
                  "
                >
                  <span class="truncate">{{ p.title }}</span
                  ><Check v-if="p.id === store.currentId" :size="13" class="shrink-0" />
                </button>
                <button
                  :aria-label="p.title + ' 的项目操作'"
                  :aria-expanded="expanded === p.id"
                  class="shrink-0 rounded p-1.5 hover:bg-[var(--bg-surface)]"
                  @click.stop="expanded = expanded === p.id ? '' : p.id"
                >
                  <MoreHorizontal :size="15" />
                </button>
              </div>
              <div
                v-if="expanded === p.id"
                class="mb-1 ml-3 border-l border-[var(--border-default)] pl-1 text-[var(--text-secondary)] [&_button]:flex [&_button]:w-full [&_button]:items-center [&_button]:gap-2 [&_button]:rounded [&_button]:px-2 [&_button]:py-2 [&_button:disabled]:opacity-45 [&_button:hover]:bg-[var(--bg-subtle)]"
              >
                <button
                  @click="
                    actions?.project('rename', p);
                    close();
                  "
                >
                  <Pencil :size="13" />重命名项目
                </button>
                <button
                  @click="
                    actions?.project('export', p);
                    close();
                  "
                >
                  <Download :size="13" />导出项目
                </button>
                <div class="flex">
                  <button :disabled="!i" @click="sort.step(p.id, -1)">
                    <ArrowUp :size="13" />上移
                  </button>
                  <button :disabled="i === store.projects.length - 1" @click="sort.step(p.id, 1)">
                    <ArrowDown :size="13" />下移
                  </button>
                </div>
                <button
                  class="text-[var(--status-danger)]"
                  :disabled="store.projects.length === 1"
                  @click="
                    actions?.project('archive', p);
                    close();
                  "
                >
                  <Archive :size="13" />归档项目
                </button>
                <p
                  v-if="store.projects.length === 1"
                  class="px-2 pb-1 text-[11px] text-[var(--text-muted)]"
                >
                  请先新建或恢复其他项目
                </p>
              </div>
            </div>
          </div>
        </template>
      </DropdownMenu>
    </div>
    <div data-testid="tree-actions-row" class="flex items-center">
      <Button
        variant="ghost"
        size="iconSm"
        class="shrink-0"
        aria-label="新建对话树"
        title="新建对话树"
        :disabled="!store.current"
        @click="emit('create-tree')"
        ><Plus :size="16"
      /></Button>
    </div>
  </div>
</template>
