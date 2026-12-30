<script setup lang="ts">
import { useLayer } from '@/remote/controller';
const machineLayer=useLayer();
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  Archive,
  ChevronDown,
  ChevronRight,
  Download,
  Palette,
  FolderCode,
  Terminal,
  MoreHorizontal,
  Pencil,
  Plus,
  SquarePen,
} from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import { CHATS } from '@/engine/catalog';
import { useBranchStore, useProjectStore, useTreeStore } from '@/stores';
import { vNodeMenu } from '@/composables/nodeMenu';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { provideSidebarReads } from '@/composables/useSidebarRead';
import { useNavigation } from '@/composables/workspaceNavigation';
import type { BranchNodeSummary, Project } from '@/types/api';
import SidebarListActions from './SidebarListActions.vue';
import SidebarMenu from './SidebarMenu.vue';
import ProjectFolder from './ProjectFolder.vue';
import ProjectColorMenu from './ProjectColorMenu.vue';
import SidebarTitle from './SidebarTitle.vue';
import BranchTree from './BranchTree.vue';

const props = defineProps<{ activeBranchId: string | null }>();
const emit = defineEmits<{
  'create-tree': [pid: string];
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();
provideSidebarReads();
const projects = useProjectStore();
const navigation = useNavigation();
const waitingForDirectory = computed(
  () => !projects.libraryId && navigation?.opening.value && !navigation.error.value,
);
const identity = useAuthStore();
const trees = useTreeStore();
const branches = useBranchStore();
const actions = useCatalogActions();
const outer = computed(() => projects.sidebar.outer);
const visible = computed(() =>
  outer.value.open ? projects.projects.slice(0, outer.value.limit) : [],
);
const outerUnread = computed<'danger' | 'completed' | null>(() => {
  if (outer.value.open) return null;
  let hasCompleted = false;
  for (const p of projects.projects) {
    if ((p.unread_danger_count ?? 0) > 0) return 'danger';
    if ((p.unread_completed_count ?? 0) > 0) hasCompleted = true;
  }
  return hasCompleted ? 'completed' : null;
});
function projectUnread(p: Project): 'danger' | 'completed' | null {
  if (projects.sidebar.projects[p.id]?.open) return null;
  if ((p.unread_danger_count ?? 0) > 0) return 'danger';
  if ((p.unread_completed_count ?? 0) > 0) return 'completed';
  return null;
}
const menu = ref<{ id: string; x: number; y: number; colors?: boolean }>();
const target = computed(() => visible.value.find((p) => p.id === menu.value?.id));
const viewport = ref<HTMLElement>();
const scrolling = ref(false);
let hideTimer: number | undefined;
function onScroll() {
  if (viewport.value?.closest('[data-sidebar-drawer]')) return;
  scrolling.value = true;
  window.clearTimeout(hideTimer);
  hideTimer = window.setTimeout(() => {
    scrolling.value = false;
  }, 400);
}
onBeforeUnmount(() => window.clearTimeout(hideTimer));

const pending = computed(() => {
  const session = branches.activeSession;
  return session && !session.error && session.state !== 'merge' ? session.project : undefined;
});
const newChatActive = computed(() =>
  branches.activeSession
    ? branches.activeSession.project === CHATS
    : projects.currentId === CHATS &&
      (!trees.currentTreeId || trees.currentTreeId === projects.chatDraftId),
);
function openMenu(project: Project, event: MouseEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  menu.value = { id: project.id, x: event.clientX || rect.left, y: event.clientY || rect.bottom };
}
function selectColor(color: string) {
  if (target.value) void projects.setIconColor(target.value, color);
  menu.value = undefined;
}
watch(target, (p) => {
  if (!p) menu.value = undefined;
});

// A deep link can resolve before its batch of flat rows arrives.
watch(
  () => projects.locating,
  (next, previous) => {
    if (
      !next &&
      !projects.treeMode &&
      previous === (branches.childSession?.draftId ?? props.activeBranchId)
    )
      viewport.value
        ?.querySelector('[aria-current="page"]')
        ?.scrollIntoView?.({ block: 'nearest' });
  },
  { flush: 'post' },
);

// Follow a promoted selection only when the reader has not scrolled away from it.
watch(
  () => {
    const pid = projects.currentId;
    const top = projects.treeMode ? null : projects.flatPages[pid]?.rows[0];
    return [
      projects.projects[0]?.id,
      projects.order[pid]?.[0],
      top?.draft_id ?? top?.branch_id,
    ] as const;
  },
  async ([pid, tid, item], [oldPid, oldTid, oldItem]) => {
    const pane = viewport.value;
    if (
      !pane ||
      !(
        (pid !== oldPid && pid === projects.currentId) ||
        (projects.treeMode && tid !== oldTid && tid === trees.currentTreeId) ||
        (item &&
          item !== oldItem &&
          item === (branches.childSession?.draftId ?? props.activeBranchId))
      )
    )
      return;
    const selected = pane.querySelector<HTMLElement>('[aria-current="page"]');
    if (!selected) return;
    const row = selected.closest<HTMLElement>('[id^="branch-row-"]') ?? selected;
    const view = pane.getBoundingClientRect();
    const before = row.getBoundingClientRect();
    if (before.bottom <= view.top || before.top >= view.bottom) return;
    await nextTick();
    if (!pane.contains(row) || !selected.hasAttribute('aria-current')) return;
    const offset = row.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    if (offset < 0) pane.scrollTop += offset;
  },
);
</script>

<template>
  <div class="sidebar-navigation flex min-h-0 flex-1 flex-col pt-1 text-sm">
    <button
      id="new-chat"
      type="button"
      class="sidebar-new-chat mb-2 flex h-9 shrink-0 items-center gap-2 rounded-[var(--radius-md)] px-1.5 text-left font-medium"
      :class="
        newChatActive
          ? 'bg-[var(--bg-sidebar-selected)] text-[var(--text-primary)]'
          : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)]'
      "
      :aria-current="newChatActive ? 'page' : undefined"
      :disabled="!projects.libraryId"
      @click="emit('create-tree', CHATS)"
    >
      <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />
      新聊天
      <span
        v-if="pending === CHATS"
        aria-label="正在打开"
        class="ml-auto size-2 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
      />
    </button>
    <div
      class="sidebar-row flex h-9 shrink-0 items-center rounded-[var(--radius-md)] text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
    >
      <button
        id="projects-heading"
        type="button"
        class="flex h-full flex-1 items-center gap-1 pl-1.5 font-medium"
        :aria-expanded="outer.open"
        @click="projects.toggleList()"
      >
        <span class="text-[var(--text-muted)]">项目</span>
        <component :is="outer.open ? ChevronDown : ChevronRight" :size="16" aria-hidden="true" />
        <span
          v-if="outerUnread"
          class="ml-1 inline-block h-[7px] w-[7px] shrink-0 rounded-full"
          :class="
            outerUnread === 'danger' ? 'bg-[var(--status-danger)]' : 'bg-[var(--status-success)]'
          "
          :data-status-indicator="outerUnread === 'danger' ? 'danger' : 'unread'"
          :title="outerUnread === 'danger' ? '项目中有未读失败' : '项目中有未读回答'"
          :aria-label="outerUnread === 'danger' ? '项目中有未读失败' : '项目中有未读回答'"
        />
      </button>
      <button
        type="button"
        class="sidebar-action"
        title="新建项目"
        aria-label="新建项目"
        :disabled="!projects.libraryId"
        @click="actions?.project('create')"
      >
        <Plus :size="18" />
      </button>
    </div>
    <div
      ref="viewport"
      class="branch-tree min-h-0 flex-1 space-y-0.5 overflow-auto pb-4"
      :class="{ scrolling }"
      aria-label="项目和聊天"
      @scroll.passive="onScroll"
    >
      <section v-for="p in visible" :key="p.id" :data-project-id="p.id">
        <div
          v-node-menu
          class="sidebar-row flex h-9 min-w-0 select-none items-center rounded-[var(--radius-md)] text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)]"
          @contextmenu.stop.prevent="openMenu(p, $event)"
        >
          <button
            :id="'project-' + p.id"
            type="button"
            :title="p.title"
            class="flex h-full min-w-0 flex-1 items-center gap-2 px-1.5 text-left"
            :class="{
              'font-semibold text-[var(--text-primary)]':
                (branches.activeSession?.project ?? projects.currentId) === p.id,
            }"
            :aria-expanded="!!projects.sidebar.projects[p.id]?.open"
            @click="projects.toggleList(p.id)"
          >
            <ProjectFolder
              :project="p"
              :open="projects.sidebar.projects[p.id]?.open"
              :class="{ 'animate-pulse': projects.savingColors.has(p.id) }"
            />
            <SidebarTitle>{{ p.title }}</SidebarTitle>
            <span
              v-if="pending === p.id"
              aria-label="正在打开"
              class="size-2 shrink-0 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
            />
            <span
              v-if="projectUnread(p)"
              class="inline-block h-[7px] w-[7px] shrink-0 rounded-full"
              :class="
                projectUnread(p) === 'danger'
                  ? 'bg-[var(--status-danger)]'
                  : 'bg-[var(--status-success)]'
              "
              :data-status-indicator="projectUnread(p) === 'danger' ? 'danger' : 'unread'"
              :title="projectUnread(p) === 'danger' ? '项目内有未读失败' : '项目内有未读回答'"
              :aria-label="projectUnread(p) === 'danger' ? '项目内有未读失败' : '项目内有未读回答'"
            />
          </button>
          <button
            type="button"
            class="sidebar-action"
            :aria-label="p.title + ' 的项目操作'"
            aria-haspopup="menu"
            :aria-expanded="menu?.id === p.id"
            @click="openMenu(p, $event)"
          >
            <MoreHorizontal :size="17" />
          </button>
          <button
            type="button"
            class="sidebar-action"
            :aria-label="'在' + p.title + '中新建会话'"
            title="新建会话"
            @click="emit('create-tree', p.id)"
          >
            <Plus :size="17" />
          </button>
        </div>
        <BranchTree
          v-if="projects.sidebar.projects[p.id]?.open"
          :project="p"
          :active-branch-id="activeBranchId"
          @select="emit('select', $event)"
          @rename="emit('rename', $event)"
          @delete="emit('delete', $event)"
        />
      </section>
      <SidebarListActions v-if="outer.open" :state="outer" :count="projects.projects.length" />
      <section aria-labelledby="chats-heading" class="pt-2">
        <h2
          id="chats-heading"
          tabindex="-1"
          class="flex h-9 items-center pl-1.5 font-medium text-[var(--text-muted)]"
        >
          聊天
        </h2>
        <BranchTree
          v-if="waitingForDirectory || projects.hasChats || projects.order[CHATS]?.length"
          :active-branch-id="activeBranchId"
          @select="emit('select', $event)"
          @rename="emit('rename', $event)"
          @delete="emit('delete', $event)"
        />
      </section>
    </div>
    <Teleport :to="machineLayer">
      <SidebarMenu
        v-if="menu?.colors && target?.icon_color"
        data-sidebar-region
        :x="menu.x"
        :y="menu.y"
        class="text-sm"
        @close="menu = undefined"
      >
        <ProjectColorMenu
          :color="target.icon_color"
          @back="menu.colors = false"
          @select="selectColor"
        />
      </SidebarMenu>
      <SidebarMenu
        v-else-if="menu && target"
        :key="menu.id"
        data-sidebar-region
        :x="menu.x"
        :y="menu.y"
        class="text-sm"
        @close="menu = undefined"
      >
        <button role="menuitem" @click="actions?.project('rename', target)">
          <Pencil :size="15" />重命名项目
        </button>
        <button
          v-if="target.icon_color"
          role="menuitem"
          aria-haspopup="menu"
          :disabled="projects.savingColors.has(target.id)"
          @click.stop="menu.colors = true"
          @keydown.right.prevent="menu.colors = true"
        >
          <Palette :size="15" />更改图标颜色<ChevronRight class="ml-auto" :size="14" />
        </button>
        <template
          v-if="identity.view?.state === 'authenticated' && identity.view.user.role === 'admin'"
        >
          <button
            v-if="target.development || target.has_terminals"
            role="menuitem"
            @click="actions?.project('tools', target)"
          >
            <Terminal :size="15" />开发工具
          </button>
          <button role="menuitem" @click="actions?.project('directory', target)">
            <FolderCode :size="15" />工作目录
          </button>
        </template>
        <button role="menuitem" @click="actions?.project('export', target)">
          <Download :size="15" />导出项目
        </button>
        <button
          role="menuitem"
          class="text-[var(--status-danger)]"
          :disabled="projects.projects.length === 1"
          @click="actions?.project('archive', target)"
        >
          <Archive :size="15" />归档项目
        </button>
        <p
          v-if="projects.projects.length === 1"
          class="px-2 pb-1 text-[13px] text-[var(--text-muted)]"
        >
          至少需要保留一个项目，请先新建或恢复其他项目
        </p>
      </SidebarMenu>
    </Teleport>
  </div>
</template>

<style scoped>
.sidebar-navigation {
  container-type: inline-size;
  padding-inline: var(--row-inset);
}

/* 滚动条靠近分割线，行宽仍与「新聊天」一致。 */
.branch-tree {
  margin-right: calc(2px - var(--row-inset));
  mask-image: linear-gradient(
    to bottom,
    transparent,
    rgb(0 0 0 / 80%) 8px,
    black 16px,
    black calc(100% - var(--sidebar-clearance, 16px)),
    rgb(0 0 0 / 80%) calc(100% - var(--sidebar-clearance, 16px) / 2),
    transparent
  );
}

.branch-tree > * {
  max-width: 100cqi;
}

.branch-tree::-webkit-scrollbar {
  width: 3.5px;
}

.branch-tree:not(.scrolling)::-webkit-scrollbar-thumb,
.branch-tree::-webkit-scrollbar-corner {
  background: transparent;
}

@supports not selector(::-webkit-scrollbar) {
  .branch-tree {
    scrollbar-width: thin;
  }
  .branch-tree:not(.scrolling) {
    scrollbar-color: transparent transparent;
  }
}

[data-sidebar-drawer] .branch-tree {
  scrollbar-width: none;
}

[data-sidebar-drawer] .branch-tree::-webkit-scrollbar {
  display: none;
}
</style>
