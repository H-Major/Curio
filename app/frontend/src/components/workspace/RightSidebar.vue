<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { computed, defineAsyncComponent, onBeforeUnmount, ref, useId } from 'vue';
import {
  MessageSquareText,
  Files,
  Folder,
  GitBranch,
  LayoutGrid,
  Terminal,
} from 'lucide-vue-next';
import Sheet from '@/components/ui/Sheet.vue';
import SidebarResizer from '@/components/layout/SidebarResizer.vue';
import { sidebarMax, useSidebarLayout } from '@/composables/useSidebarLayout';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { bindingKey, useSourceDrafts } from '@/composables/useSourceDrafts';
import { useBranchStore, useProjectStore } from '@/stores';
import RightSidebarTabs from './RightSidebarTabs.vue';
import { useSidebarTabs, type RightTab } from '@/composables/useSidebarTabs';
import type { Project } from '@/types/api';

const props = defineProps<{
  mobile?: boolean;
  inert?: boolean;
  // 从项目管理进入其他项目或已归档的终端记录，不关联当前会话资料。
  standalone?: Project;
}>();
const emit = defineEmits<{ close: [] }>();
const sidebar = useRightSidebar()!;
const drafts = useSourceDrafts();
const branches = useBranchStore();
const projects = useProjectStore();
const Workbench = defineAsyncComponent({
  loader: () => import('@/components/development/Workbench.vue'),
  loadingComponent: ContentSkeleton,
  delay: 180,
});
const project = computed(() => props.standalone ?? sidebar.project.value);
const SideChat = defineAsyncComponent(() => import('./SideChat.vue'));
const tools = {
  side: { label: '侧边聊天', icon: MessageSquareText },
  files: { label: '文件系统', icon: Folder },
  terminal: { label: '终端', icon: Terminal },
  git: { label: 'Git', icon: GitBranch },
  materials: { label: '资料', icon: Files },
  new: { label: '新标签页', icon: LayoutGrid },
};
const scope = computed(() =>
  props.standalone
    ? 'curio.sidebar.tools.v1.' +
      JSON.stringify([projects.libraryId, bindingKey(props.standalone), props.standalone.state])
    : sidebar.scope.value,
);
const tabs = props.standalone
  ? useSidebarTabs(
      scope,
      computed<RightTab[]>(() =>
        props.standalone?.development && props.standalone.state === 'active'
          ? ['files', 'terminal', 'git']
          : ['terminal'],
      ),
    )
  : sidebar.tabs;
const { current, list } = tabs;
const choices = computed(() =>
  tabs.choices.value.filter((tool) => tool !== 'side' || sidebar.sideAllowed.value),
);
if (props.standalone && current.value.kind === 'new') tabs.open(choices.value[0]);
const strip = ref<InstanceType<typeof RightSidebarTabs>>();
const edits = computed(() =>
  [...(drafts ?? [])].filter(([, draft]) => draft.scope === scope.value),
);
const currentEdits = computed(() =>
  edits.value.filter(
    ([, draft]) => current.value.kind === 'files' && draft.tab === current.value.number,
  ),
);
const items = computed(() =>
  list.value.map(({ id, kind, number }) => ({
    id,
    icon: tools[kind].icon,
    label: tr(tools[kind].label) + (number > 1 ? ' ' + number : ''),
    side: kind === 'side',
    dirty: kind === 'files' && edits.value.some(([, draft]) => draft.tab === number),
  })),
);
function closeTab() {
  const changed = currentEdits.value;
  if (changed.some(([, draft]) => draft.saving)) return;
  if (changed.length && !window.confirm('关闭此标签页并丢弃其中尚未保存的修改？')) return;
  for (const [key] of changed) drafts?.delete(key);
  if (current.value.kind === 'side') sidebar.side.discard(current.value);
  tabs.close();
  if (!tabs.state.value.opened.length) close();
}
function choose(kind: RightTab) {
  if (kind === 'side') {
    if (branches.currentBranchId) sidebar.side.start(branches.currentBranchId);
    return;
  }
  tabs.open(kind, true);
  strip.value?.focusCurrent();
}
const { viewportWidth, overlayRight, rightWidth, rightMax, resizeRight } = useSidebarLayout();
const inline = computed(() => !props.standalone && !props.mobile && !overlayRight.value);
const expanded = computed(() => inline.value && sidebar.expanded.value);
const width = computed(() => {
  if (props.mobile) return viewportWidth.value;
  if (props.standalone) return 640;
  if (overlayRight.value) return Math.max(0, Math.min(sidebarMax, viewportWidth.value - 24));
  return rightWidth(!!project.value);
});
const sheetWidth = computed(() => (expanded.value ? '100%' : width.value + 'px'));
const id = useId();
function close() {
  if (props.standalone) emit('close');
  else sidebar.change(false);
}
function afterLeave() {
  if (inline.value && !sidebar.open.value) sidebar.resetExpanded();
}
onBeforeUnmount(() => {
  if (inline.value && !sidebar.open.value) sidebar.resetExpanded();
});
</script>

<template>
  <Sheet
    :key="scope"
    :open="!!standalone || sidebar.open.value"
    :inline="inline"
    :prevent-close="inline"
    :overlay-class="standalone ? 'z-[79]' : 'z-40'"
    :prevent-escape="!!(branches.activeAttachmentPreview || branches.activeAttachmentViewer)"
    close-label="关闭右侧栏"
    :title="standalone?.title ?? '会话右侧栏'"
    :width="sheetWidth"
    :swipe-to-close="mobile"
    :opening-progress="mobile && !standalone ? sidebar.swipe?.progress.value : null"
    :header-class="inline ? 'h-[var(--workspace-header-height)] py-0 pr-0 pl-1' : undefined"
    :class="
      mobile
        ? 'rounded-none border-0 bg-[var(--bg-sidebar)] shadow-none'
        : inline
          ? 'right-sidebar-inline rounded-none border-l-0 bg-[var(--bg-sidebar)] pt-[var(--workspace-top-inset)]'
          : 'bg-[var(--bg-sidebar)]'
    "
    @close="close"
    @after-leave="afterLeave"
  >
    <template #header>
      <SidebarResizer
        v-if="inline && sidebar.open.value && !expanded"
        right
        :width="width"
        :max="rightMax"
        @resize="resizeRight"
      />
      <div class="min-w-0 flex-1">
        <h2 v-if="standalone" class="mb-1.5 truncate px-2 text-sm font-medium">
          {{ standalone.title }}
        </h2>
        <RightSidebarTabs
          :id="id"
          ref="strip"
          :items="items"
          :selected="current.id"
          :mobile="mobile"
          :saving="currentEdits.some(([, draft]) => draft.saving)"
          @add="tabs.newTab"
          @select="tabs.select"
          @close="closeTab"
        />
      </div>
      <!-- 右上角的两个按钮各留 36 px，原有 8 px 间距分到全宽按钮两侧。 -->
      <span
        v-if="inline"
        aria-hidden="true"
        class="sticky right-0 -ml-1 h-full w-[calc(var(--right-toggle-space)+2.25rem)] shrink-0 bg-[var(--bg-sidebar)]"
      />
    </template>
    <div
      :id="id + 'panel'"
      role="tabpanel"
      :aria-labelledby="id + current.id"
      :inert="inert || undefined"
      class="flex min-h-0 flex-1 flex-col"
    >
      <div v-if="current.kind === 'new'" class="@container p-2">
        <div
          class="mx-auto flex max-w-md flex-wrap gap-1.5 @min-[320px]:gap-2"
          role="group"
          aria-label="选择工具"
        >
          <button
            v-for="kind in choices"
            :key="kind"
            type="button"
            class="flex min-w-0 flex-1 basis-16 cursor-pointer flex-col items-center justify-center gap-2 rounded-[var(--radius-md)] bg-[var(--bg-sidebar-selected)] py-3 text-xs whitespace-nowrap text-[var(--text-primary)] transition-colors hover:bg-[color-mix(in_srgb,var(--bg-sidebar-selected),var(--text-primary)_6%)] active:bg-[color-mix(in_srgb,var(--bg-sidebar-selected),var(--text-primary)_12%)] @min-[320px]:text-sm"
            @click="choose(kind)"
          >
            <component :is="tools[kind].icon" :size="20" :stroke-width="1.65" aria-hidden="true" />
            {{ tools[kind].label }}
          </button>
        </div>
      </div>
      <SideChat
        v-else-if="current.kind === 'side'"
        :key="current.id"
        :tab="current"
        :mobile="mobile"
      />
      <slot v-else-if="current.kind === 'materials'">
        <p
          class="m-3 rounded-lg border border-dashed border-[var(--border-default)] px-3 py-8 text-center text-xs text-[var(--text-muted)]"
        >
          发送后，会话中的文件会显示在这里。
        </p>
      </slot>
      <KeepAlive>
        <Workbench
          v-if="
            project &&
            current.kind !== 'new' &&
            current.kind !== 'materials' &&
            current.kind !== 'side'
          "
          :project="project"
          :active="current.kind"
          :tabs="tabs"
          :scope="scope"
          :standalone="!!standalone"
        />
      </KeepAlive>
    </div>
  </Sheet>
</template>
