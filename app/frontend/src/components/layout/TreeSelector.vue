<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { useLayer, useControls } from '@/remote/controller';
const machineLayer = useLayer();
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import {
  Archive,
  ChevronDown,
  ChevronRight,
  Download,
  Import,
  Palette,
  FolderCode,
  Terminal,
  MoreHorizontal,
  Pencil,
  Plus,
  SquarePen,
} from 'lucide-vue-next';
import { useAuthStore } from '@/stores/auth';
import StatusLight from '@/remote/StatusLight.vue';
import { CHATS } from '@/engine/catalog';
import { useBranchStore, useProjectStore, useTreeStore } from '@/stores';
import { vNodeMenu } from '@/composables/nodeMenu';
import { useProjectDrag } from '@/composables/useProjectDrag';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { provideSidebarReads } from '@/composables/useSidebarRead';
import { useNavigation } from '@/composables/workspaceNavigation';
import type { BranchNodeSummary, Project } from '@/types/api';
import SidebarListActions from './SidebarListActions.vue';
import SidebarMenu from './SidebarMenu.vue';
import ProjectCollapse from './ProjectCollapse.vue';
import ProjectFolder from './ProjectFolder.vue';
import ProjectColorMenu from './ProjectColorMenu.vue';
import ProjectTitle from './ProjectTitle.vue';
import BranchTree from './BranchTree.vue';
import DeviceRows from './DeviceRows.vue';
import { mergedChats, mergedProjects, type Owner } from '@/remote/deviceDirectory';
import { machineActive } from '@/remote/scope';
import type { CatalogActions } from '@/composables/useCatalogActions';

const props = defineProps<{ activeBranchId: string | null }>();
const emit = defineEmits<{
  'create-tree': [pid: string];
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary, event: MouseEvent];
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
const controls = useControls();
const directory = controls?.directory;
const active = machineActive();
const all = computed(() => (directory?.enabled.value ? directory : undefined));
const owners = computed(() => (all.value && active.value ? all.value.owners.value : []));
const outer = computed(() => all.value?.view.outer ?? projects.sidebar.outer);
const merged = computed(() => mergedProjects(owners.value, all.value?.view.projectOrder));
const entries = computed<{ project: Project; owner?: Owner }[]>(() =>
  all.value ? merged.value : projects.projects.map((project) => ({ project })),
);
const visible = computed(() => (outer.value.open ? entries.value.slice(0, outer.value.limit) : []));
const chats = computed(() => mergedChats(owners.value, all.value?.view.treeMode ?? false));
// Only fetch the next flat page from a source whose last loaded item
// still falls within the visible prefix. Never load conversations to sort.
watch(
  [chats, () => all.value?.view.chats.limit],
  ([merged, limit]) => {
    if (!limit || all.value?.view.treeMode) return;
    for (const owner of owners.value) {
      const { projects, limits } = owner.source;
      const page = projects.flatPages[CHATS];
      if (!page || page.rows.length >= page.total || limits[CHATS] >= limit) continue;
      if (
        merged.rows.slice(0, limit).filter((r) => r.owner.key === owner.key).length >=
          page.rows.length &&
        owner.machine.light === '已连接'
      )
        limits[CHATS] = Math.min(limit, Math.max(limits[CHATS], page.rows.length + 10));
    }
  },
  { immediate: true },
);
// Preserve the first visible row while another machine's directory arrives.
watch([entries, () => chats.value.rows], async () => {
  const pane = viewport.value;
  if (!all.value || !active.value || !pane || pane.scrollTop <= 0) return;
  const top = pane.getBoundingClientRect().top;
  const anchor = Array.from(
    pane.querySelectorAll<HTMLElement>('[data-project-id],[data-chat-key]'),
  ).find((el) => el.getBoundingClientRect().bottom > top);
  if (!anchor) return;
  const before = anchor.getBoundingClientRect().top;
  await nextTick();
  if (pane.contains(anchor) && active.value && all.value)
    pane.scrollTop += anchor.getBoundingClientRect().top - before;
});
const offline = ref('');
const outage = computed(() =>
  owners.value.filter((o) => o.machine.light !== '已连接').map((o) => o.key),
);
watch(outage, () => {
  if (!outage.value.some((k) => offline.value.startsWith(k))) offline.value = '';
});
function guard(owner: Owner | undefined, id: string, event: Event) {
  if (!owner || directory?.valid(owner)) return;
  offline.value = owner.key + id;
  event.preventDefault();
  event.stopPropagation();
}
function opened(p: Project, owner?: Owner) {
  return owner ? owner.source.open.has(p.id) : !!projects.sidebar.projects[p.id]?.open;
}
function toggle(p: Project, owner?: Owner) {
  if (!owner) return projects.toggleList(p.id);
  const { open } = owner.source;
  if (open.has(p.id)) open.delete(p.id);
  else open.add(p.id);
}
function create(p: Project, owner?: Owner) {
  if (owner) directory?.run(owner, (s) => s.createTree(p.id));
  else emit('create-tree', p.id);
}
const outerUnread = computed<'danger' | 'completed' | null>(() => {
  if (outer.value.open) return null;
  let hasCompleted = false;
  for (const { project: p } of entries.value) {
    if ((p.unread_danger_count ?? 0) > 0) return 'danger';
    if ((p.unread_completed_count ?? 0) > 0) hasCompleted = true;
  }
  return hasCompleted ? 'completed' : null;
});
const menu = ref<{ ownerKey?: string; id: string; x: number; y: number; colors?: boolean }>();
const entry = computed(() =>
  visible.value.find(
    ({ project, owner }) => project.id === menu.value?.id && owner?.key === menu.value?.ownerKey,
  ),
);
const target = computed(() => entry.value?.project);
const menuStore = computed(() => entry.value?.owner?.source.projects ?? projects);
const menuAdmin = computed(
  () =>
    entry.value?.owner?.source.admin.value ??
    (identity.view?.state === 'authenticated' && identity.view.user.role === 'admin'),
);
function projectAction(action: Parameters<CatalogActions['project']>[0], event?: MouseEvent) {
  const { owner, project } = entry.value ?? {};
  if (!project) return;
  if (owner) directory?.run(owner, (s) => s.actions.project(action, project, event));
  else actions?.project(action, project, event);
}
const viewport = ref<HTMLElement>();
const { drag, start, update, allowClick } = useProjectDrag(
  viewport,
  () =>
    JSON.stringify([
      active.value,
      projects.libraryId,
      visible.value.map(({ project, owner }) => [owner?.key, project.id]),
    ]),
  (from, to) => {
    if (!all.value) return void projects.moveProject(from, to);
    const order = merged.value.slice(0, visible.value.length).map((row) => row.orderKey);
    order.splice(to, 0, ...order.splice(from, 1));
    all.value.view.projectOrder = order;
  },
);
const canDrag = computed(() => visible.value.length > 1 && (!!all.value || !projects.savingOrder));
const dragged = computed(() => drag.value && visible.value[drag.value.from]?.project);
const scrolling = ref(false);
let hideTimer: number | undefined;
let singleScroll = 0;
watch(
  [active, all, viewport],
  async ([shown, mode, pane]) => {
    if (!shown || !pane) return;
    await nextTick();
    if (pane === viewport.value && active.value) pane.scrollTop = mode?.view.scroll ?? singleScroll;
  },
  { flush: 'post' },
);
function onScroll() {
  update();
  if (active.value && viewport.value) {
    if (all.value) all.value.view.scroll = viewport.value.scrollTop;
    else singleScroll = viewport.value.scrollTop;
  }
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
function openMenu(project: Project, event: MouseEvent, owner?: Owner) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect();
  menu.value = {
    ownerKey: owner?.key,
    id: project.id,
    x: event.clientX || rect.left,
    y: event.clientY || rect.bottom,
  };
}
function selectColor(color: string) {
  const owner = entry.value?.owner;
  if (target.value && (!owner || directory?.valid(owner)))
    void menuStore.value.setIconColor(target.value, color);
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
      class="sidebar-new-chat mb-2 flex h-9 shrink-0 items-center gap-2 rounded-full px-[var(--row-pad)] text-left font-medium"
      :class="
        newChatActive
          ? 'bg-[var(--bg-sidebar-selected)] text-[var(--text-primary)]'
          : 'text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)]'
      "
      :aria-busy="pending === CHATS"
      :aria-current="newChatActive ? 'page' : undefined"
      :disabled="!projects.libraryId"
      @click="all ? all.choose($event, 'chat') : emit('create-tree', CHATS)"
    >
      <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />
      {{ tr('新聊天') }}
    </button>
    <div
      class="sidebar-row flex h-9 shrink-0 items-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
    >
      <button
        id="projects-heading"
        type="button"
        class="flex h-full flex-1 items-center gap-1 pl-[var(--row-pad)] font-medium"
        :aria-expanded="outer.open"
        @click="all ? (outer.open = !outer.open) : projects.toggleList()"
      >
        <span class="text-[var(--text-muted)]">{{ tr('项目') }}</span>
        <component :is="outer.open ? ChevronDown : ChevronRight" :size="16" aria-hidden="true" />
        <StatusLight
          v-if="outerUnread"
          class="ml-1"
          :activity="{
            unread_failed: outerUnread === 'danger',
            unread_completed: outerUnread === 'completed',
          }"
          :task-label="outerUnread === 'danger' ? '项目中有未读失败' : '项目中有未读回答'"
        />
      </button>
      <button
        type="button"
        class="sidebar-action"
        title="新建项目"
        aria-label="新建项目"
        :disabled="!projects.libraryId"
        @click="all ? all.choose($event, 'project') : actions?.project('create')"
      >
        <Plus :size="18" aria-hidden="true" />
      </button>
    </div>
    <div
      ref="viewport"
      class="branch-tree min-h-0 flex-1 space-y-0.5 overflow-auto pb-4"
      :class="{ scrolling, 'project-dragging': drag }"
      aria-label="项目和聊天"
      @scroll.passive="onScroll"
    >
      <template v-if="all">
        <p
          v-for="m in all.machines.value.filter((m) => m.legacy)"
          :key="m.id"
          class="p-2 text-xs text-[var(--text-secondary)]"
        >
          {{ m.name }} 需切换到单机查看
        </p>
      </template>
      <ProjectCollapse :open="outer.open">
        <section
          v-for="({ project: p, owner }, index) in visible"
          :key="(owner?.key ?? '') + p.id"
          :data-project-id="p.id"
          class="project-block"
          :class="{
            'drag-source': drag?.from === index,
            'insert-before': drag?.gap === index,
            'insert-after': drag?.gap === visible.length && index === visible.length - 1,
          }"
          @click.capture="guard(owner, p.id, $event)"
          @contextmenu.capture="guard(owner, p.id, $event)"
        >
          <div
            v-node-menu
            class="sidebar-row flex h-9 min-w-0 select-none items-center rounded-full text-[var(--sidebar-node-text)] hover:bg-[var(--bg-subtle)]"
            @contextmenu.stop.prevent="openMenu(p, $event, owner)"
          >
            <button
              :id="'project-' + (owner ? owner.source.generation + '-' : '') + p.id"
              type="button"
              :title="p.title"
              class="flex h-full min-w-0 flex-1 items-center gap-2 px-[var(--row-pad)] text-left"
              :class="{
                'font-semibold text-[var(--text-primary)]':
                  (!owner || owner.machine.id === controls?.machineId) &&
                  (branches.activeSession?.project ?? projects.currentId) === p.id,
              }"
              :aria-busy="!owner && pending === p.id"
              :aria-expanded="opened(p, owner)"
              @pointerdown="start($event, index, canDrag)"
              @click="allowClick($event) && toggle(p, owner)"
            >
              <ProjectFolder
                :project="p"
                :open="opened(p, owner)"
                :data-no-sidebar-swipe="canDrag ? '' : undefined"
                :class="{
                  'animate-pulse': (owner?.source.projects ?? projects).savingColors.has(p.id),
                }"
              />
              <ProjectTitle :project="p" :owner="owner" />
            </button>
            <button
              type="button"
              class="sidebar-action"
              :aria-label="p.title + ' 的项目操作'"
              aria-haspopup="menu"
              :aria-expanded="target === p"
              @click="openMenu(p, $event, owner)"
            >
              <MoreHorizontal :size="17" />
            </button>
            <button
              type="button"
              class="sidebar-action sidebar-project-create"
              :aria-label="'在' + p.title + '中新建会话'"
              title="新建会话"
              @click="create(p, owner)"
            >
              <SquarePen :size="18" :stroke-width="1.7" aria-hidden="true" />
            </button>
          </div>
          <p
            v-if="owner && offline === owner.key + p.id"
            role="status"
            class="pl-2 text-xs text-[var(--text-secondary)]"
          >
            {{ owner.machine.name }} · {{ owner.machine.light }}
          </p>
          <ProjectCollapse :open="opened(p, owner)">
            <DeviceRows
              v-if="owner"
              :owner="owner"
              :project="p"
              :active-branch-id="activeBranchId"
            />
            <BranchTree
              v-else
              :project="p"
              :active-branch-id="activeBranchId"
              @select="emit('select', $event)"
              @rename="emit('rename', $event)"
              @delete="(node, event) => emit('delete', node, event)"
            />
          </ProjectCollapse>
        </section>
        <SidebarListActions
          :state="outer"
          :count="entries.length"
          :resize="all?.resize"
        />
      </ProjectCollapse>
      <section aria-labelledby="chats-heading" class="pt-2">
        <h2
          id="chats-heading"
          tabindex="-1"
          class="flex h-9 items-center pl-[var(--row-pad)] font-medium text-[var(--text-muted)]"
        >
          {{ tr('聊天') }}
        </h2>
        <template v-if="all">
          <div
            v-for="{ owner, row } in chats.rows.slice(0, all.view.chats.limit)"
            :key="owner.key + row.key"
            :data-chat-key="row.key"
            @click.capture="guard(owner, row.key, $event)"
            @contextmenu.capture="guard(owner, row.key, $event)"
          >
            <DeviceRows :owner="owner" :chat="row" :active-branch-id="activeBranchId" />
            <p
              v-if="offline === owner.key + row.key"
              role="status"
              class="pl-2 text-xs text-[var(--text-secondary)]"
            >
              {{ owner.machine.name }} · {{ owner.machine.light }}
            </p>
          </div>
          <SidebarListActions
            chats
            :state="all.view.chats"
            :count="chats.total"
            :resize="(more) => directory!.resize(more, CHATS)"
          />
        </template>
        <BranchTree
          v-else-if="waitingForDirectory || projects.hasChats || projects.order[CHATS]?.length"
          :active-branch-id="activeBranchId"
          @select="emit('select', $event)"
          @rename="emit('rename', $event)"
          @delete="(node, event) => emit('delete', node, event)"
        />
      </section>
    </div>
    <Teleport :to="machineLayer">
      <div
        v-if="drag && dragged"
        aria-hidden="true"
        class="pointer-events-none fixed z-[100] flex max-w-56 items-center gap-2 rounded-full bg-[var(--bg-surface)] px-3 py-2 text-sm text-[var(--text-primary)] shadow-md"
        :style="{ left: drag.x + 'px', top: drag.y + 'px', transform: 'translate(12px, calc(-100% - 20px))' }"
      >
        <ProjectFolder :project="dragged" />
        <span class="truncate">{{ dragged.title }}</span>
      </div>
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
        <button role="menuitem" @click="projectAction('rename')">
          <Pencil :size="15" />重命名项目
        </button>
        <button
          v-if="target.icon_color"
          role="menuitem"
          aria-haspopup="menu"
          :disabled="menuStore.savingColors.has(target.id)"
          @click.stop="menu.colors = true"
          @keydown.right.prevent="menu.colors = true"
        >
          <Palette :size="15" />更改图标颜色<ChevronRight class="ml-auto" :size="14" />
        </button>
        <template v-if="menuAdmin">
          <button
            v-if="target.development || target.has_terminals"
            role="menuitem"
            @click="projectAction('tools')"
          >
            <Terminal :size="15" />开发工具
          </button>
          <button v-if="target.development" role="menuitem" @click="projectAction('import-sessions')">
            <Import :size="15" />导入会话
          </button>
          <button role="menuitem" @click="projectAction('directory')">
            <FolderCode :size="15" />工作目录
          </button>
        </template>
        <button role="menuitem" @click="projectAction('export')">
          <Download :size="15" />导出项目
        </button>
        <button
          role="menuitem"
          class="text-[var(--status-danger)]"
          :disabled="menuStore.projects.length === 1"
          @click="projectAction('archive', $event)"
        >
          <Archive :size="15" />归档项目
        </button>
        <p
          v-if="menuStore.projects.length === 1"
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

.project-block {
  position: relative;
}

.project-block .project-folder[data-no-sidebar-swipe] {
  touch-action: none;
}

.project-dragging {
  mask-image: none;
  cursor: grabbing;
}

.project-dragging :deep(button) {
  cursor: grabbing;
}

.drag-source > .sidebar-row {
  opacity: 0.45;
}

/* h-9 pills have a half-height radius. Center the line in the space-y-0.5 gap. */
.insert-before::before,
.insert-after::after {
  content: '';
  position: absolute;
  pointer-events: none;
  inset-inline: 1.125rem;
  height: 2px;
  background: var(--sidebar-drop-indicator);
  z-index: 1;
}

.insert-before::before {
  top: calc(-0.0625rem - 1px);
}

.insert-before:first-child::before {
  top: 0;
}

.insert-after::after {
  bottom: 0;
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
