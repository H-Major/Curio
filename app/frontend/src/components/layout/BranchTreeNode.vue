<script setup lang="ts">
import { useRowOwner, useWorkspaceActivity } from '@/remote/deviceDirectory';
const owner = useRowOwner();
const workspace = owner ? undefined : useWorkspaceActivity();
import DeviceTitle from './DeviceTitle.vue';
import { computed, useTemplateRef, watch } from 'vue';
import { ChevronRight, Flag } from 'lucide-vue-next';
import { useNavigation } from '@/composables/workspaceNavigation';
import { folderColor } from '@/lib/accentTheme';
import { CHATS } from '@/engine/catalog';
import ChildDraftRow from './ChildDraftRow.vue';
import BranchRow from './BranchRow.vue';
import SidebarTitle from './SidebarTitle.vue';
import ModelIcon from '@/components/ui/ModelIcon.vue';
import { modelName } from '@/composables/useModelChoices';
import { pushToast } from '@/lib/toast';
import { ApiError } from '@/api/errors';
import Tooltip from '@/components/ui/Tooltip.vue';
import { SESSION_DRAG_TYPE } from '@/composables/useAttachmentDrop';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { useSidebarRead } from '@/composables/useSidebarRead';
import { useBranchStore, useTreeStore, useProjectStore, useSettingsStore } from '@/stores';
import type { BranchNodeSummary } from '@/types/api';

const props = defineProps<{
  node: BranchNodeSummary;
  depth: number;
  flat?: boolean;
  activeBranchId: string | null;
}>();

const emit = defineEmits<{
  select: [branchId: string];
  rename: [branch: BranchNodeSummary];
  delete: [branch: BranchNodeSummary];
}>();

const treeStore = useTreeStore(owner?.source.pinia);
const navigation = useNavigation();
const { isMobile } = useSidebarLayout();
const target = computed(() => navigation?.opening.value);
const branches = useBranchStore(owner?.source.pinia);
const projects = useProjectStore(owner?.source.pinia);
const settings = useSettingsStore(owner?.source.pinia);
const sessionIcon = useTemplateRef<HTMLElement>('sessionIcon');
const titleButton = useTemplateRef<HTMLButtonElement>('titleButton');
const savingTodo = computed(() => treeStore.pendingTodos.has(props.node.id));
const todo = computed(() => treeStore.pendingTodos.get(props.node.id) ?? !!props.node.todo);

async function setTodo(value: boolean, event?: MouseEvent) {
  if (savingTodo.value) return;
  if (event?.currentTarget === document.activeElement) {
    titleButton.value?.focus({ preventScroll: true });
  }
  try {
    await treeStore.setBranchTodo(props.node, value);
  } catch (error) {
    pushToast(value ? '设为待办失败' : '取消待办失败', {
      variant: 'danger',
      description: error instanceof ApiError ? error.message : undefined,
    });
  }
}
const selection = computed(() => {
  const node = props.node;
  const id = node.id;
  const draft = branches.questionDraftsByBranch[id];
  const live = branches.composerSelections[id];
  if (live) return live;
  if (draft?.target) return draft.target;
  if (node.draft_harness_id && !draft?.hasUnsyncedText && branches.draftReads[id]?.status !== 'ready')
    return { harnessId: node.draft_harness_id, model: node.sidebar_model };
  if (branches.branchesById[id]) return branches.combo(id);
  return { harnessId: node.harness_id, model: node.sidebar_model };
});
const catalog = computed(() => settings.registered.get(selection.value.harnessId ?? ''));
const model = computed(() => {
  const { harnessId, model: id } = selection.value;
  const entry = catalog.value?.models.find((m) => m.id === id);
  if (entry) return entry;
  // An inactive device can publish its sidebar before loading the model catalog.
  const node = props.node;
  const info = node.sidebar_model_info;
  if (
    info &&
    id &&
    id === node.sidebar_model &&
    harnessId === (node.draft_harness_id ?? node.harness_id)
  ) {
    return { native_id: info.native_id, label: info.label ?? info.native_id };
  }
});
watch(
  [catalog, () => selection.value.model, model],
  ([entry, id]) => {
    if (entry && id && !model.value) settings.requestSidebarModel(entry, id);
  },
  { immediate: true },
);
const chat = computed(
  () => !props.depth && treeStore.summaries[props.node.tree_id]?.project_id === CHATS,
);
const drafts = computed(() => branches.childRows(props.node.id, props.node.tree_id));

const children = computed(() => {
  // The last real child may have been deleted while this root was folded.
  if (!props.depth && treeStore.summaries[props.node.tree_id]?.branch_count === 1) return [];
  return treeStore.childrenMap[props.node.id] ?? [];
});
const hasChildren = computed(
  () =>
    !props.flat &&
    (drafts.value.length > 0 ||
      children.value.length > 0 ||
      (!props.depth &&
        (projects.draftRoots[props.node.tree_id] ||
          treeStore.summaries[props.node.tree_id]?.branch_count > 1))),
);
const expanded = computed(() =>
  owner ? owner.source.expanded.has(props.node.id) : treeStore.isExpanded(props.node.id),
);
const isActive = computed(
  () => !branches.activeSession && !branches.childSession && props.activeBranchId === props.node.id,
);
const { row, failed, retry } = useSidebarRead(
  () => {
    if ((owner && owner.machine.light !== '已连接') || props.flat || props.depth) return '';
    const tid = props.node.tree_id;
    const root = treeStore.summaries[tid];
    if (!root) return '';
    // Legacy servers lack the sparse hint. Only visible singletons need a fallback read.
    const fallback = root.branch_count === 1 && projects.draftRoots[tid] === undefined;
    if (!fallback && !(expanded.value && hasChildren.value)) return '';
    return [tid, root.revision, projects.rowEpoch[root.project_id] ?? 0].join('/');
  },
  async () => {
    const tid = props.node.tree_id;
    const root = treeStore.summaries[tid];
    const stale = (treeStore.treeDetailsById[tid]?.revision ?? 0) < root.revision;
    const [indexed] = await Promise.all([
      branches.loadChildIndex(tid),
      expanded.value && stale && root.branch_count > 1 ? treeStore.loadTree(tid) : undefined,
    ]);
    if (!indexed) throw new Error('子分支草稿列表加载失败');
  },
);

function effectiveUnread(node: BranchNodeSummary): 'danger' | 'completed' | null {
  if (!node.unread) return null;
  if ((node.event_version ?? 0) <= branches.localRead(node.id)) return null;
  return node.unread;
}

const ownUnread = computed(() => effectiveUnread(props.node));

const collapsedDescendantUnread = computed<'danger' | 'completed' | null>(() => {
  if (props.flat || !hasChildren.value || expanded.value) return null;
  const tid = props.node.tree_id;
  const detail = treeStore.treeDetailsById[tid];
  const rootSummary = treeStore.summaries[tid];
  const canWalkLoaded = Boolean(
    detail && (props.depth > 0 || !rootSummary || detail.revision >= rootSummary.revision),
  );
  if (canWalkLoaded) {
    let foundCompleted = false;
    const queue = [...(treeStore.childrenMap[props.node.id] ?? [])];
    const visited = new Set<string>([props.node.id]);
    while (queue.length > 0) {
      const cur = queue.shift()!;
      if (visited.has(cur.id)) continue;
      visited.add(cur.id);
      const u = effectiveUnread(cur);
      if (u === 'danger') return 'danger';
      if (u === 'completed') foundCompleted = true;
      for (const next of treeStore.childrenMap[cur.id] ?? []) queue.push(next);
    }
    return foundCompleted ? 'completed' : null;
  }
  if (!props.depth && rootSummary) {
    if ((rootSummary.unread_descendant_danger ?? 0) > 0) return 'danger';
    if ((rootSummary.unread_descendant_completed ?? 0) > 0) return 'completed';
  }
  return null;
});

const deviceChat = computed(() =>
  owner && chat.value && !props.depth ? owner.machine : undefined,
);
const activity = computed(() => {
  const live = (owner?.machine.activity ?? workspace?.value)?.running;
  const active = live?.[props.node.id];
  return {
    pending_approval: live
      ? !!active?.pending_approval
      : !!props.node.active_run?.has_pending_approval,
    generating: live ? !!active : !!props.node.active_run,
    unread_failed: ownUnread.value === 'danger' || collapsedDescendantUnread.value === 'danger',
    unread_completed:
      ownUnread.value === 'completed' || collapsedDescendantUnread.value === 'completed',
  };
});
const statusIndicator = computed(() => {
  const a = activity.value;
  if (a.pending_approval) return 'approval';
  if (a.generating) return 'running';
  if (a.unread_failed) return 'danger';
  if (a.unread_completed) return 'unread';
  return null;
});
const statusLabel = computed(() => {
  if (statusIndicator.value === 'approval') return '等待操作确认';
  if (statusIndicator.value === 'running') return '正在生成';
  if (statusIndicator.value === 'danger') {
    if (ownUnread.value === 'danger') {
      return props.node.last_visible_status === 'interrupted'
        ? '回答已中断（未读）'
        : '回答失败（未读）';
    }
    return '下级分支有未读失败';
  }
  if (statusIndicator.value === 'unread') {
    return ownUnread.value === 'completed' ? '有未读回答' : '下级分支有未读回答';
  }
  return '';
});

function toggleExpand() {
  if (owner) {
    const items = owner.source.expanded;
    if (expanded.value) items.delete(props.node.id);
    else items.add(props.node.id);
  } else treeStore.toggleExpand(props.node.id);
}

function selectNode() {
  if (branches.activeSession || (isActive.value && isMobile.value)) {
    emit('select', props.node.id);
    return;
  }
  if (isActive.value && navigation?.blocked.value) {
    navigation.cancel();
    return;
  }
  if (hasChildren.value && (isActive.value || !expanded.value)) toggleExpand();
  if (!isActive.value) emit('select', props.node.id);
}
function dragSession(event: DragEvent) {
  if (!event.dataTransfer) return;
  event.dataTransfer.effectAllowed = 'copy';
  event.dataTransfer.setData(SESSION_DRAG_TYPE, JSON.stringify([projects.libraryId, props.node.id]));
  if (!event.dataTransfer.setDragImage) return;

  const projectId = treeStore.summaries[props.node.tree_id]?.project_id;
  const project = projects.projects.find((p) => p.id === projectId);
  const preview = document.createElement('span');
  preview.className = 'session-drag-preview';
  preview.setAttribute('aria-hidden', 'true');
  const title = document.createElement('span');
  title.className = 'session-drag-preview-title';
  title.textContent = props.node.title;
  if (sessionIcon.value) preview.append(sessionIcon.value.cloneNode(true));
  preview.append(title);
  const colors = folderColor(project?.icon_color);
  if (colors) {
    for (const [name, value] of Object.entries(colors)) preview.style.setProperty(name, value);
  }
  // 浏览器在 dragstart 结束时截取预览，下一帧即可移除临时元素。
  document.body.append(preview);
  requestAnimationFrame(() => preview.remove());
  event.dataTransfer.setDragImage(preview, 8, preview.offsetHeight / 2);
}
</script>

<template>
  <div ref="row" class="select-none">
    <BranchRow
      :id="'branch-row-' + (owner ? owner.source.generation + '-' : '') + node.id"
      :data-branch-id="node.id"
      :node="node"
      :active="isActive"
      :todo="todo"
      :saving-todo="savingTodo"
      :style="{ paddingLeft: `calc(var(--row-pad) + var(--project-indent, 0px) + ${depth * 16}px)` }"
      @click="selectNode"
      @set-todo="setTodo"
      @rename="emit('rename', $event)"
      @delete="emit('delete', $event)"
    >
      <span v-if="depth && !hasChildren" class="mr-0.5 w-5 shrink-0" aria-hidden="true" />

      <button
        v-if="todo"
        type="button"
        class="grid h-full w-6 shrink-0 cursor-pointer place-items-center rounded-full text-[var(--status-danger)] hover:bg-[var(--bg-subtle)]"
        aria-label="取消待办"
        title="取消待办"
        :aria-disabled="savingTodo"
        @click.stop="setTodo(false, $event)"
      >
        <Flag :size="14" :stroke-width="1.75" fill="currentColor" aria-hidden="true" />
      </button>

      <!-- 标题不参与整行的最小宽度计算，只有层级缩进过深时才横向滚动。 -->
      <button
        ref="titleButton"
        type="button"
        class="flex min-w-[72px] flex-1 items-center gap-2 pr-2 text-left [contain:inline-size]"
        draggable="true"
        :aria-current="isActive ? 'page' : undefined"
        :aria-expanded="chat && hasChildren && !isMobile ? expanded : undefined"
        @dragstart="dragSession"
      >
        <span ref="sessionIcon" class="inline-grid size-[18px] shrink-0 place-items-center">
          <ModelIcon :model="model ?? selection.model" :size="17" />
        </span>
        <span v-if="model" class="sr-only">{{ modelName(model) }} ·</span>
        <DeviceTitle
          v-if="deviceChat"
          :title="node.title"
          :machine="deviceChat"
          :activity="activity"
        />
        <Tooltip
          v-else
          :text="node.title"
          :disabled="isMobile"
          position="right"
          anchor-selector=".sidebar-row"
          content-class="text-sm"
          class="min-w-0 flex-1"
        >
          <SidebarTitle>{{ node.title }}</SidebarTitle>
        </Tooltip>

        <span
          v-if="!deviceChat && target?.branchId === node.id && !target.draft"
          aria-label="正在打开"
          class="size-2 shrink-0 rounded-full bg-[var(--text-muted)] motion-safe:animate-pulse"
        />
        <!-- 标题间距 8 + 4，行尾内边距或按钮间距 4 + 8，圆环两侧各留 12px。 -->
        <span
          v-if="!deviceChat && statusIndicator"
          class="shrink-0 rounded-full"
          :class="{
            'sidebar-spinner ml-1 size-3 text-[var(--text-muted)] motion-safe:animate-spin':
              statusIndicator === 'running',
            'size-[7px]': statusIndicator !== 'running',
            'bg-[var(--status-warning)]': statusIndicator === 'approval',
            'bg-[var(--status-danger)]': statusIndicator === 'danger',
            'bg-[var(--status-success)]': statusIndicator === 'unread',
          }"
          :data-status-indicator="statusIndicator"
          :title="statusLabel"
          :aria-label="statusLabel"
        />
      </button>
      <button
        v-if="hasChildren && (!chat || isMobile)"
        type="button"
        class="inline-flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] transition-colors hover:bg-[var(--border-default)]/50 hover:text-[var(--text-primary)]"
        :class="{ 'order-first mr-0.5': depth }"
        :aria-label="expanded ? '折叠下级分支' : '展开下级分支'"
        :aria-expanded="expanded"
        @click.stop="toggleExpand"
      >
        <ChevronRight
          :size="16"
          :stroke-width="1.75"
          class="transition-transform duration-150 ease-[var(--ease-standard)]"
          :class="{ 'rotate-90': expanded }"
        />
      </button>
    </BranchRow>
    <button
      v-if="failed"
      type="button"
      class="min-h-9 pl-6 text-[var(--text-secondary)] hover:underline"
      @click="retry"
    >
      加载分支失败，重试
    </button>
    <!-- 递归渲染子分支（不设缩进上限） -->
    <div v-if="hasChildren && expanded" class="mt-0.5 space-y-0.5">
      <ChildDraftRow
        v-for="(draft, i) in drafts"
        :key="draft.key"
        :draft="draft"
        :tree-id="node.tree_id"
        :parent-id="node.id"
        :index="drafts.length > 1 ? i + 1 : undefined"
        :depth="depth + 1"
      />
      <BranchTreeNode
        v-for="child in children"
        :key="child.id"
        :node="child"
        :depth="depth + 1"
        :active-branch-id="activeBranchId"
        @select="emit('select', $event)"
        @rename="emit('rename', $event)"
        @delete="emit('delete', $event)"
      />
    </div>
  </div>
</template>

<style scoped>
:global(.session-drag-preview) {
  --tint: var(--folder-light, var(--text-muted));
  position: fixed;
  top: 0;
  left: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  pointer-events: none;
  max-width: min(20rem, 80vw);
  padding: 10px 18px;
  border-radius: 16px;
  background: linear-gradient(
    105deg,
    color-mix(in srgb, var(--tint) 35%, var(--bg-surface) 50%),
    color-mix(in srgb, var(--tint) 15%, var(--bg-surface) 55%)
  );
  mask:
    linear-gradient(to right, transparent, black 18px, black calc(100% - 18px), transparent),
    linear-gradient(transparent, black 10px, black calc(100% - 10px), transparent);
  mask-composite: intersect;
  color: var(--text-primary);
  font-size: 14px;
  line-height: 20px;
  font-weight: 500;
}
:global(.dark .session-drag-preview) {
  --tint: var(--folder-dark, var(--text-muted));
}
:global(.session-drag-preview-title) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sidebar-spinner {
  background: conic-gradient(color-mix(in srgb, currentColor 25%, transparent), currentColor);
  mask-image: radial-gradient(closest-side, transparent 65%, black 80% 90%, transparent);
}
</style>
