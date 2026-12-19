<script setup lang="ts">
import { ref } from 'vue';
import {
  Folder,
  Plus,
  ChevronDown,
  MoreHorizontal,
  Check,
  Archive,
  Download,
  Pencil,
  ArrowUp,
  ArrowDown,
} from 'lucide-vue-next';
import Button from '@/components/ui/Button.vue';
import DropdownMenu from '@/components/ui/DropdownMenu.vue';
import { useProjectStore, useBranchStore } from '@/stores';
import { useNavigation } from '@/composables/workspaceNavigation';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { useProjectSort } from '@/composables/useProjectSort';

const emit = defineEmits<{ 'create-tree': [] }>();
const store = useProjectStore();
const branches = useBranchStore();
const navigation = useNavigation();
const actions = useCatalogActions();
const { step, saving } = useProjectSort();
const expanded = ref('');
</script>
<template>
  <div class="px-3 pt-2.5 pb-1.5">
    <div data-testid="tree-switcher-row" class="flex min-w-0 items-center gap-1.5">
      <DropdownMenu wrapper-class="min-w-0 flex-1" class="w-full" align="left">
        <template #trigger>
          <button
            type="button"
            class="flex h-8 w-full min-w-0 items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-default)] bg-[var(--bg-surface)] px-2.5 text-sm font-medium text-[var(--text-primary)] hover:bg-[var(--bg-subtle)]"
            aria-label="切换项目"
            :title="store.current?.title"
            @click="expanded = ''"
          >
            <Folder :size="17" class="shrink-0 text-[var(--accent-primary)]" />
            <span class="flex-1 truncate text-left">{{ store.current?.title ?? '选择项目' }}</span>
            <span
              v-if="navigation?.opening.value?.projectId"
              aria-label="正在打开项目"
              class="size-2 shrink-0 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
            />
            <ChevronDown :size="16" class="shrink-0 text-[var(--text-muted)]" />
          </button>
        </template>
        <template #default="{ close }">
          <button
            type="button"
            role="menuitem"
            class="flex w-full items-center gap-2 rounded px-2 py-2 font-medium text-[var(--accent-primary)] hover:bg-[var(--bg-subtle)]"
            @click="
              actions?.project('create');
              close();
            "
          >
            <Plus :size="16" />添加项目
          </button>
          <div class="max-h-[55vh] overflow-auto border-t border-[var(--border-default)] pt-1">
            <div
              v-for="(p, i) in store.projects"
              :key="p.id"
              @keydown.esc.stop="expanded ? (expanded = '') : close()"
            >
              <div
                class="flex items-center gap-0.5 rounded pr-1 pl-2 hover:bg-[var(--bg-subtle)]"
                :class="{
                  'bg-[var(--accent-primary-soft)] text-[var(--accent-primary)]':
                    p.id === store.currentId,
                }"
                @contextmenu.prevent.stop="expanded = p.id"
              >
                <button
                  class="flex min-w-0 flex-1 items-center gap-1 py-2 text-left"
                  role="menuitem"
                  :title="p.title"
                  @click="
                    actions?.selectProject(p.id);
                    close();
                  "
                >
                  <span class="truncate">{{ p.title }}</span>
                  <Check v-if="p.id === store.currentId" :size="15" class="shrink-0" />
                </button>
                <button
                  :aria-label="p.title + ' 的项目操作'"
                  :aria-expanded="expanded === p.id"
                  class="shrink-0 rounded p-1.5 hover:bg-[var(--bg-surface)]"
                  @click.stop="expanded = expanded === p.id ? '' : p.id"
                >
                  <MoreHorizontal :size="17" />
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
                  <Pencil :size="15" />重命名项目
                </button>
                <button
                  @click="
                    actions?.project('export', p);
                    close();
                  "
                >
                  <Download :size="15" />导出项目
                </button>
                <div class="flex">
                  <button :disabled="saving || !i" @click="step(p.id, -1)">
                    <ArrowUp :size="15" />上移
                  </button>
                  <button
                    :disabled="saving || i === store.projects.length - 1"
                    @click="step(p.id, 1)"
                  >
                    <ArrowDown :size="15" />下移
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
                  <Archive :size="15" />归档项目
                </button>
                <p
                  v-if="store.projects.length === 1"
                  class="pb-1 pl-1 text-[13px] text-[var(--text-muted)]"
                >
                  请先新建或恢复其他项目
                </p>
              </div>
            </div>
          </div>
        </template>
      </DropdownMenu>
      <Button
        variant="ghost"
        size="icon"
        class="shrink-0"
        aria-label="新建对话树"
        title="新建对话树"
        :disabled="!store.current"
        @click="emit('create-tree')"
      >
        <span
          v-if="
            branches.activeSession &&
            ['opening', 'opened', 'checking', 'appending'].includes(branches.activeSession.state)
          "
          class="size-3 rounded-full border-2 border-current border-r-transparent motion-safe:animate-spin"
          aria-label="正在打开"
        />
        <Plus v-else :size="18" />
      </Button>
    </div>
  </div>
</template>
