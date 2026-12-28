<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, useId } from 'vue';
import { Files, FolderTree, GitBranch, Terminal } from 'lucide-vue-next';
import Sheet from '@/components/ui/Sheet.vue';
import SidebarResizer from '@/components/layout/SidebarResizer.vue';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import { useRightSidebar, type RightTab } from '@/composables/useRightSidebar';
import { bindingKey, useSourceDrafts } from '@/composables/useSourceDrafts';
import { useBranchStore } from '@/stores';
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
const Workbench = defineAsyncComponent({
  loader: () => import('@/components/development/Workbench.vue'),
  loadingComponent: ContentSkeleton,
  delay: 180,
});
const project = computed(() => props.standalone ?? sidebar.project.value);
const binding = computed(() => project.value && bindingKey(project.value));
const dirty = computed(() => !!binding.value && !!drafts?.has(binding.value));
const files = { id: 'files', label: '文件系统', icon: FolderTree } as const;
const terminal = { id: 'terminal', label: '终端', icon: Terminal } as const;
const git = { id: 'git', label: 'Git', icon: GitBranch } as const;
const materials = { id: 'materials', label: '资料', icon: Files } as const;
const tools = computed(() => {
  if (!project.value) return [];
  return project.value.development && project.value.state === 'active'
    ? [files, terminal, git]
    : [terminal];
});
const tabs = computed(() => (props.standalone ? tools.value : [...tools.value, materials]));
const mobileTabs = computed(() => props.mobile && tabs.value.length > 1);
const active = props.standalone ? ref<RightTab>(tabs.value[0].id) : sidebar.active;
const inline = computed(() => !props.standalone && !props.mobile);
const expanded = computed(() => inline.value && sidebar.expanded.value);
const { viewportWidth, rightWidth, rightMax, resizeRight } = useSidebarLayout();
const width = computed(() => {
  if (props.mobile) return viewportWidth.value;
  return props.standalone ? 640 : rightWidth(!!project.value);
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
function move(event: KeyboardEvent) {
  const list = tabs.value;
  const current = list.findIndex((t) => t.id === active.value);
  const index = {
    ArrowRight: (current + 1) % list.length,
    ArrowLeft: (current + list.length - 1) % list.length,
    Home: 0,
    End: list.length - 1,
  }[event.key];
  if (index === undefined) return;
  event.preventDefault();
  active.value = list[index].id;
  document.getElementById(id + active.value)?.focus();
}
</script>

<template>
  <Sheet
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
      <div class="@container min-w-0 flex-1">
        <h2 v-if="standalone" class="mb-1.5 truncate px-2 text-sm font-medium">
          {{ standalone.title }}
        </h2>
        <div
          role="tablist"
          aria-label="右侧栏选项卡"
          class="flex gap-0.5 overflow-x-auto"
          @keydown="move"
        >
          <button
            v-for="tab in tabs"
            :id="id + tab.id"
            :key="tab.id"
            role="tab"
            type="button"
            :aria-selected="tab.id === active"
            :aria-controls="id + 'panel'"
            :tabindex="tab.id === active ? 0 : -1"
            class="flex shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-[var(--radius-sm)] px-1.5 font-medium whitespace-nowrap text-[var(--text-secondary)] transition-colors duration-150 hover:bg-[var(--bg-subtle)] aria-selected:bg-[var(--accent-primary-soft)] aria-selected:text-[var(--accent-primary)] @min-[340px]:px-2.5"
            :class="[
              mobile ? 'h-9 text-sm @min-[230px]:px-2' : 'h-8 text-xs @min-[210px]:px-2',
              { '@max-[182px]:grow @max-[182px]:gap-0.5 @max-[182px]:px-px': inline && tabs.length === 4 },
              { '@max-[318px]:grow': mobileTabs },
            ]"
            @click="active = tab.id"
          >
            <component
              :is="tab.icon"
              :size="15"
              :stroke-width="1.75"
              aria-hidden="true"
              :class="{ '@max-[318px]:hidden': tabs.length === 4 || mobileTabs }"
            />
            {{ tab.label }}
            <span
              v-if="tab.id === 'files' && dirty"
              class="size-1.5 rounded-full bg-[var(--accent-primary)]"
              aria-label="有未保存的修改"
            />
          </button>
        </div>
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
      :aria-labelledby="id + active"
      :inert="inert || undefined"
      class="flex min-h-0 flex-1 flex-col"
    >
      <slot v-if="active === 'materials'">
        <p
          class="m-3 rounded-lg border border-dashed border-[var(--border-default)] px-3 py-8 text-center text-xs text-[var(--text-muted)]"
        >
          发送后，会话中的文件会显示在这里。
        </p>
      </slot>
      <KeepAlive :key="binding">
        <Workbench
          v-if="project && active !== 'materials'"
          :project="project"
          :active="active"
          :dirty="dirty"
          @rebound="standalone && close()"
        />
      </KeepAlive>
    </div>
  </Sheet>
</template>
