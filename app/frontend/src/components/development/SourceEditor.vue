<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, shallowRef, watch } from 'vue';
import { ChevronRight, FileCode2, RefreshCw } from 'lucide-vue-next';
import PulseDots from '@/components/ui/PulseDots.vue';
import SidebarResizer from '@/components/layout/SidebarResizer.vue';
import { tabView, type SidebarTab } from '@/composables/useSidebarTabs';
import { useSourceEditor } from '@/composables/useSourceDrafts';
import { useLatestRead } from '@/composables/useLatestRead';
import { useRightSidebar } from '@/composables/useRightSidebar';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { buildGitTreeIndex } from '@/engine/gitPanel';
import { fileTreeWidthKey, useDevicePreferences } from '@/lib/devicePreferences';
import { interruptedRead } from '@/lib/readRecovery';
import { clamp } from '@/lib/utils';
import ActionNotice from './ActionNotice.vue';
import { useDevelopment,problem, type GitTreeStatus, type Source} from '@/lib/development';
const {files} = useDevelopment();
import { ApiError } from '@/lib/errorMessages';
import type { Project } from '@/types/api';
import Button from '@/components/ui/Button.vue';
import { useSettingsStore } from '@/stores/settings';
import FileDocument from './FileDocument.vue';
import FileTree from './FileTree.vue';

const FILE_TREE_DEFAULT = 192;
const FILE_TREE_MIN = 140;
const FILE_TREE_MAX = 480;
const EDITOR_MIN = 200;

const props = defineProps<{ project: Project; tab?: SidebarTab; scope?: string }>();
const emit = defineEmits<{ refresh: [] }>();
const { isMobile } = useSidebarLayout();
const settings = useSettingsStore();
const rightSidebar = useRightSidebar();
const device = useDevicePreferences();
const rootEl = ref<HTMLElement>();
const containerWidth = ref(0);
function storedTreeWidth() {
  const raw = device.preference(fileTreeWidthKey);
  return raw?.trim() && Number.isFinite(Number(raw)) ? Number(raw) : undefined;
}
const preferredTreeWidth = ref(storedTreeWidth());
const treeMax = computed(() =>
  Math.max(
    FILE_TREE_MIN,
    Math.min(
      FILE_TREE_MAX,
      containerWidth.value > 0 ? Math.floor(containerWidth.value - EDITOR_MIN) : FILE_TREE_MAX,
    ),
  ),
);
const treeWidth = computed(() =>
  clamp(preferredTreeWidth.value ?? FILE_TREE_DEFAULT, FILE_TREE_MIN, treeMax.value),
);
function resizeTree(value: number, persist = false) {
  preferredTreeWidth.value = clamp(Math.round(value), FILE_TREE_MIN, treeMax.value);
  if (persist) device.write(fileTreeWidthKey, String(preferredTreeWidth.value));
}
let sizeObserver: ResizeObserver | undefined;
onMounted(() => {
  if (rootEl.value && typeof ResizeObserver !== 'undefined') {
    containerWidth.value = rootEl.value.getBoundingClientRect().width;
    sizeObserver = new ResizeObserver(([entry]) => {
      containerWidth.value = entry?.contentRect.width ?? 0;
    });
    sizeObserver.observe(rootEl.value);
  }
});
onBeforeUnmount(() => sizeObserver?.disconnect());
const { path, source, draft, conflict, error, saving, remember } = useSourceEditor(props.project, props.tab?.number, props.scope);
const memory = props.tab && tabView(props.tab, props.project.development?.view_id);
const showingTree = ref(!source.value || !!memory?.tree);
watch(showingTree, (shown) => { if (memory) memory.tree = shown; });
const dirty = computed(() => !!source.value && draft.value !== source.value.text);

const { reading, read, cancel } = useLatestRead();
const busy = computed(() => reading.value || saving.value);
function readSource(name: string) {
  return read((signal) => files<Source>(props.project, 'read', { path: name }, signal));
}
const version = ref(0);
const scrolling = ref(false);
let hideTimer: number | undefined;
function clearScrollTimer() {
  window.clearTimeout(hideTimer);
  hideTimer = undefined;
}
function onTreeScroll() {
  if (isMobile.value) return;
  scrolling.value = true;
  clearScrollTimer();
  hideTimer = window.setTimeout(() => {
    scrolling.value = false;
  }, 400);
}
onDeactivated(() => {
  clearScrollTimer();
  scrolling.value = false;
});
onBeforeUnmount(clearScrollTimer);
const gitStatus = shallowRef<GitTreeStatus>();
const gitLoaded = ref(false);
const gitTree = computed(() =>
  gitStatus.value?.repository
    ? buildGitTreeIndex(gitStatus.value.changes, gitStatus.value.ignored)
    : undefined,
);
const { read: readGit } = useLatestRead();
async function loadGitStatus() {
  try {
    const result = await readGit((signal) =>
      files<GitTreeStatus | { unchanged: true }>(
        props.project,
        'tree_status',
        { revision: gitStatus.value?.revision ?? '' },
        signal,
      ),
    );
    if (!result) return;
    gitLoaded.value = true;
    if ('unchanged' in result) return;
    gitStatus.value = result;
  } catch {
    // 非 Git 目录或后台读取不可用时静默保持默认文件树颜色。
  }
}
function refreshTree() {
  emit('refresh');
  version.value++;
  void loadGitStatus();
}
function consumePendingFile() {
  const req = rightSidebar?.pendingFile.value;
  if (props.scope && props.scope !== rightSidebar?.scope.value) return;
  if (!req || req.tab !== (props.tab?.number ?? 1) || req.view !== props.project.development?.view_id) return;
  if (rightSidebar?.project.value?.development?.id !== props.project.development?.id) return;
  rightSidebar.clearPendingFile(req.seq);
  void open(req.path);
  return true;
}
watch(() => rightSidebar?.pendingFile.value?.seq, consumePendingFile);
onMounted(() => {
  void loadGitStatus();
  if (!consumePendingFile() && !source.value && memory?.path) void open(memory.path, memory.tree);
});
onActivated(() => {
  if (gitLoaded.value) {
    version.value++;
    void loadGitStatus();
  }
  consumePendingFile();
});
async function open(name: string, tree = false) {
  if (source.value && name === path.value && dirty.value) {
    showingTree.value = false;
    return;
  }
  if (saving.value || (dirty.value && !window.confirm('放弃当前文件尚未保存的修改？'))) return;
  error.value = undefined;
  try {
    const result = await readSource(name);
    if (!result) return;
    if (memory) {
      if (name !== memory.path) memory.preview = undefined;
      memory.path = name;
      memory.tree = tree;
    }
    path.value = name;
    draft.value = result.text;
    source.value = result;
    conflict.value = undefined;
    showingTree.value = tree;
  } catch (e) {
    error.value = problem(e);
    if (props.project.development?.view_id) emit('refresh');
  }
}
async function save() {
  if (!dirty.value || !source.value || busy.value || conflict.value) return;
  saving.value = true;
  error.value = undefined;
  const text = draft.value;
  try {
    const result = await files<{ revision: string }>(props.project, 'save', {
      path: path.value,
      text,
      revision: source.value.revision,
    });
    source.value = { text, revision: result.revision };
    conflict.value = undefined;
    void loadGitStatus();
  } catch (e) {
    if (props.project.development?.view_id) emit('refresh');
    const uncertain = interruptedRead(e);
    if (uncertain || (e instanceof ApiError && e.code === 'SOURCE_CHANGED')) {
      try {
        const disk = await readSource(path.value);
        if (!disk) return;
        if (uncertain && disk.text.replace(/\r\n/g, '\n') === text.replace(/\r\n/g, '\n')) {
          source.value = { text, revision: disk.revision };
          void loadGitStatus();
          return;
        }
        if (disk.revision !== source.value.revision) conflict.value = disk;
      } catch (failure) {
        error.value = problem(failure);
        return;
      }
    }
    error.value = problem(e, '尚未确认保存结果，编辑内容已保留，请核对磁盘版本。');
  } finally {
    saving.value = false;
    // 收到回执时侧栏可能已收起，原组件的 watch 已停止。
    remember();
  }
}
function reconcile(load: boolean) {
  if (!conflict.value) return;
  if (load) draft.value = conflict.value.text;
  source.value = conflict.value;
  conflict.value = undefined;
  error.value = undefined;
}
</script>

<template>
  <div ref="rootEl" class="@container flex h-full min-h-0 flex-col">
    <ActionNotice :notice="error" class="mb-2" />
    <div class="flex min-h-0 flex-1 gap-3">
      <div
        :class="{ '@max-xl:hidden': !showingTree }"
        :style="{ '--file-tree-width': `${treeWidth}px` }"
        class="relative flex min-h-0 w-full shrink-0 flex-col @xl:w-[var(--file-tree-width)] @xl:border-r @xl:border-[var(--border-default)] @xl:pr-0.5"
      >
        <SidebarResizer
          relative
          class="hidden @xl:block"
          :width="treeWidth"
          :min="FILE_TREE_MIN"
          :max="treeMax"
          label="调整项目文件栏宽度"
          test-id="file-tree-resizer"
          @resize="resizeTree"
        />
        <div
          class="file-tree-scroll min-h-0 flex-1 overflow-auto @xl:pr-1.5"
          :class="{ scrolling, 'is-mobile': isMobile }"
          @scroll.passive="onTreeScroll"
        >
          <div class="mb-2 flex items-center justify-between">
            <span
              class="flex items-center gap-2 text-xs text-[var(--text-secondary)]"
              :aria-busy="reading"
              >{{ tr('项目文件') }}
              <PulseDots v-if="reading" />
            </span>
            <div class="flex items-center">
              <Button
                variant="ghost"
                size="iconSm"
                class="size-9 rounded-full"
                title="刷新文件树"
                aria-label="刷新文件树"
                @click="refreshTree"
              >
                <RefreshCw :size="17" :stroke-width="1.75" aria-hidden="true" />
              </Button>
              <Button
                v-if="source"
                variant="ghost"
                size="iconSm"
                class="size-9 rounded-full @xl:hidden"
                title="返回编辑器"
                aria-label="返回编辑器"
                @click="showingTree = false"
              >
                <ChevronRight :size="20" :stroke-width="1.75" aria-hidden="true" />
              </Button>
            </div>
          </div>
          <FileTree
            :folders="memory?.folders"
            :version="version"
            :project="project"
            path=""
            :current="path"
            :git-tree="gitTree"
            @select="open"
          />
        </div>
      </div>
      <div :class="{ '@max-xl:hidden': showingTree }" class="flex min-w-0 flex-1 flex-col">
        <FileDocument
          v-if="source"
          :key="path"
          v-model="draft"
          :initial-preview="memory?.preview"
          :path="path"
          :dirty="dirty"
          :busy="busy"
          :saving="saving"
          :conflict="!!conflict"
          :theme="settings.resolvedTheme"
          :markdown-theme="settings.localPrefs.markdownTheme"
          @preview="(preview) => { if (memory) memory.preview = preview; }"
          @update:model-value="!saving && cancel()"
          @back="showingTree = true"
          @reload="open(path)"
          @save="save"
        >
          <div v-if="conflict" class="mb-2 text-xs">
            <p>磁盘上的最新内容</p>
            <pre
              class="my-1 max-h-36 overflow-auto whitespace-break-spaces wrap-anywhere bg-[var(--bg-subtle)] p-2"
              >{{ conflict.text }}</pre>
            <Button size="xs" variant="outline" @click="reconcile(true)">载入磁盘版本</Button>
            <Button size="xs" variant="outline" @click="reconcile(false)"
              >保留编辑，继续合并</Button
            >
          </div>
        </FileDocument>
        <div
          v-else-if="reading"
          role="status"
          aria-label="正在打开文件"
          class="m-auto text-[var(--accent-primary)]"
        >
          <PulseDots />
        </div>
        <div
          v-else
          class="m-auto flex flex-col items-center gap-3 text-sm text-[var(--text-muted)]"
        >
          <FileCode2 :size="32" :stroke-width="1.5" />选择文件查看或编辑
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 与左侧栏列表保持同一滚动条策略：窄幅、距分割线约 2 px、滚动时显示。 */
.file-tree-scroll::-webkit-scrollbar {
  width: 3.5px;
}

.file-tree-scroll:not(.scrolling)::-webkit-scrollbar-thumb,
.file-tree-scroll::-webkit-scrollbar-corner {
  background: transparent;
}

@supports not selector(::-webkit-scrollbar) {
  .file-tree-scroll {
    scrollbar-width: thin;
  }
  .file-tree-scroll:not(.scrolling) {
    scrollbar-color: transparent transparent;
  }
}

.file-tree-scroll.is-mobile {
  scrollbar-width: none;
}

.file-tree-scroll.is-mobile::-webkit-scrollbar {
  display: none;
}
</style>
