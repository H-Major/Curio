<script setup lang="ts">
import {
  computed,
  defineAsyncComponent,
  onActivated,
  onDeactivated,
  onMounted,
  onUnmounted,
  ref,
} from 'vue';
import { FolderOpen } from 'lucide-vue-next';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import type { Project } from '@/types/api';
import type { RightTab, useSidebarTabs } from '@/composables/useSidebarTabs';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { useWorktreeViews } from '@/composables/useWorktreeViews';
import { bindingKey, editorKey, useSourceDrafts } from '@/composables/useSourceDrafts';
import { useCatalogActions } from '@/composables/useCatalogActions';
import { directoryKey } from '@/lib/development';

const props = defineProps<{
  project: Project;
  active: Exclude<RightTab, 'materials' | 'side'>;
  standalone?: boolean;
  scope: string;
  tabs: ReturnType<typeof useSidebarTabs>;
}>();
const sidebar = useRightSidebar();
const actions = useCatalogActions();
const drafts = useSourceDrafts();
const tools =
  !props.standalone && sidebar
    ? sidebar.worktrees
    : useWorktreeViews(
        computed(() => props.project),
        props.tabs.worktree,
      );
const { current, trees, refresh, revision, unavailable } = tools;
// 等登记列表确认已保存的查看位置，避免短暂打开主目录下的同名文件。
const restoring = ref(!!props.tabs.worktree.value && !current.value);
if (restoring.value) {
  void Promise.resolve(refresh()).finally(() => {
    restoring.value = false;
  });
}
const view = computed(() => tools.viewing.value ?? props.project);
const panelsInUse = computed(() =>
  props.tabs.state.value.opened.filter((tab) => tab.kind !== 'materials' && tab.kind !== 'side'),
);
const dirty = computed(
  () => !!drafts && [...drafts.values()].some((draft) => draft.view === editorKey(view.value)),
);
const base = computed(() => props.project.development?.path ?? '');
const roots = computed(() =>
  trees.value.filter((t) => directoryKey(t.path) !== directoryKey(base.value)),
);
const expandedScope = computed(() => !!current.value && !tools.at(base.value));
const orphaned = computed(() => {
  if (!drafts) return [];
  if (unavailable.value)
    return [...drafts].filter(([, draft]) => draft.binding === bindingKey(props.project));
  if (!trees.value.length) return [];
  const available = new Set([
    editorKey(props.project),
    ...trees.value.flatMap((t) => (t.view_id ? [editorKey(props.project, t.view_id)] : [])),
  ]);
  return [...drafts].filter(
    ([, draft]) => draft.binding === bindingKey(props.project) && !available.has(draft.view),
  );
});
function discard(id: string) {
  const draft = drafts?.get(id);
  if (draft && window.confirm('丢弃这份尚未保存的修改？')) {
    draft.draft = draft.source?.text ?? '';
    drafts?.delete(id);
  }
}
function download(path: string, text: string) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  link.download = path.split('/').at(-1) || 'draft.txt';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

const loading = { loadingComponent: ContentSkeleton, delay: 180 };
const panels = {
  files: defineAsyncComponent({ ...loading, loader: () => import('./SourceEditor.vue') }),
  terminal: defineAsyncComponent({ ...loading, loader: () => import('./TerminalPanel.vue') }),
  git: defineAsyncComponent({ ...loading, loader: () => import('./GitPanel.vue') }),
};
const notice = ref('');
function select(path: string) {
  notice.value = tools.select(path) ? '' : '工作树不可用，请重新选择。';
  void refresh();
}
function resume() {
  window.addEventListener('focus', refresh);
  // The initial Git overview already includes the bound project's views.
  if (props.active !== 'git' || current.value || unavailable.value) void refresh();
}
function pause() {
  window.removeEventListener('focus', refresh);
}
onMounted(resume);
onActivated(resume);
onDeactivated(pause);
onUnmounted(pause);
</script>
<template>
  <ContentSkeleton v-if="restoring" />
  <div v-else class="flex h-full min-h-0 flex-col gap-2 p-3">
    <template v-if="base && project.state === 'active'">
      <div class="flex min-w-0 items-center gap-2 text-xs text-[var(--text-secondary)]">
        <FolderOpen :size="14" class="shrink-0" />
        <select
          v-if="roots.length"
          class="curio-select h-8 min-w-0 flex-1 truncate px-2 text-xs"
          aria-label="查看工作树"
          :title="view.development?.path"
          :value="current?.path ?? base"
          @focus="refresh()"
          @change="select(($event.target as HTMLSelectElement).value)"
        >
          <option :value="base">项目目录 · {{ base }}</option>
          <option
            v-for="tree in roots"
            :key="tree.path"
            :value="tree.path"
            :disabled="!tree.view_id"
          >
            {{ tree.branch || tree.head.slice(0, 7) || '分离 HEAD' }} · {{ tree.path
            }}{{ !tree.view_id ? '（不可用）' : tree.locked ? '（已锁定）' : '' }}
          </option>
        </select>
        <span v-else dir="rtl" class="truncate text-left" :title="base"
          ><bdi dir="ltr">{{ base }}</bdi></span
        >
      </div>
      <div v-if="current" class="break-all text-xs text-[var(--text-secondary)]">
        {{ expandedScope ? '查看整棵工作树（已扩大范围）' : '查看工作树' }} · {{ current.path }}
        <div v-if="current.included && current.head">
          项目 HEAD 已包含 {{ current.head.slice(0, 7) }}
        </div>
      </div>
      <button
        v-if="unavailable"
        class="text-left text-xs text-[var(--accent-primary)]"
        @click="actions?.project('directory', project)"
      >
        项目目录不可用，重新定位
      </button>
      <span v-if="notice" role="status" class="text-xs">{{ notice }}</span>
      <div v-if="orphaned.length" class="max-h-[35%] overflow-y-auto text-xs">
        <details v-for="[id, draft] in orphaned" :key="id">
          <summary class="cursor-pointer break-all">
            原目录不可用 · {{ draft.directory }} / {{ draft.path }}
          </summary>
          <textarea
            readonly
            class="w-full font-mono"
            aria-label="未保存的修改"
            :value="draft.draft"
          />
          <button class="mr-3" @click="download(draft.path, draft.draft)">下载草稿</button>
          <button :disabled="draft.saving" @click="discard(id)">丢弃修改</button>
        </details>
      </div>
    </template>
    <div class="min-h-0 flex-1">
      <KeepAlive v-for="tab in panelsInUse" :key="tab.id" :max="12">
        <component
          :is="panels[active]"
          v-if="tab.id === tabs.current.value.id"
          v-bind="active === 'files' ? { scope } : {}"
          :key="active === 'terminal' ? 'terminal' : active + editorKey(view)"
          :tab="tab"
          :project="view"
          :dirty="dirty"
          :revision="revision"
          @refresh="refresh()"
          @discovered="tools.fromPanel"
          @worktree="select"
        />
      </KeepAlive>
    </div>
  </div>
</template>
