<script setup lang="ts">
import { computed, onActivated, onMounted, ref, shallowRef, watch } from 'vue';
import { ChevronLeft, FileCode2, Save, RefreshCw } from 'lucide-vue-next';
import PulseDots from '@/components/ui/PulseDots.vue';
import { useSourceEditor } from '@/composables/useSourceDrafts';
import { useLatestRead } from '@/composables/useLatestRead';
import { useSidebarLayout } from '@/composables/useSidebarLayout';
import { buildGitTreeIndex } from '@/engine/gitPanel';
import { interruptedRead } from '@/lib/readRecovery';
import ActionNotice from './ActionNotice.vue';
import { files, problem, type GitTreeStatus, type Source } from '@/lib/development';
import { ApiError } from '@/lib/errorMessages';
import type { Project } from '@/types/api';
import Button from '@/components/ui/Button.vue';
import FileTree from './FileTree.vue';

const props = defineProps<{ project: Project }>();
const emit = defineEmits<{ dirty: [dirty: boolean] }>();
const { isMobile } = useSidebarLayout();
const { path, source, draft, conflict, error, saving, remember } = useSourceEditor(props.project);
const showingTree = ref(!source.value);
const dirty = computed(() => !!source.value && draft.value !== source.value.text);
watch(dirty, (v) => emit('dirty', v), { flush: 'sync' });
const { reading, read, cancel } = useLatestRead();
const busy = computed(() => reading.value || saving.value);
function readSource(name: string) {
  return read((signal) => files<Source>(props.project, 'read', { path: name }, signal));
}
const version = ref(0);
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
  version.value++;
  void loadGitStatus();
}
onMounted(() => void loadGitStatus());
onActivated(() => {
  if (gitLoaded.value) void loadGitStatus();
});
async function open(name: string) {
  if (saving.value || (dirty.value && !window.confirm('放弃当前文件尚未保存的修改？'))) return;
  error.value = undefined;
  try {
    const result = await readSource(name);
    if (!result) return;
    path.value = name;
    draft.value = result.text;
    source.value = result;
    conflict.value = undefined;
    showingTree.value = false;
  } catch (e) {
    error.value = problem(e);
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
  <div class="@container flex h-full min-h-0 flex-col">
    <ActionNotice :notice="error" class="mb-2" />
    <div class="flex min-h-0 flex-1 gap-3">
      <div
        :class="{ '@max-xl:hidden': !showingTree }"
        class="w-full shrink-0 overflow-auto @xl:w-48 @xl:border-r @xl:border-[var(--border-default)] @xl:pr-2"
      >
        <div class="mb-2 flex items-center justify-between">
          <span
            class="flex items-center gap-2 text-xs text-[var(--text-secondary)]"
            :aria-busy="reading"
            >项目文件
            <PulseDots v-if="reading" />
          </span>
          <Button variant="ghost" size="iconSm" title="刷新文件树" @click="refreshTree"
            ><RefreshCw :size="14"
          /></Button>
        </div>
        <FileTree
          :version="version"
          :project="project"
          path=""
          :current="path"
          :git-tree="gitTree"
          @select="open"
        />
        <Button
          v-if="source"
          size="sm"
          variant="outline"
          class="mt-3 @xl:hidden"
          @click="showingTree = false"
          >返回编辑器</Button
        >
      </div>
      <div :class="{ '@max-xl:hidden': showingTree }" class="flex min-w-0 flex-1 flex-col">
        <template v-if="source">
          <div class="mb-2 flex items-center gap-2">
            <button class="@xl:hidden" aria-label="文件树" @click="showingTree = true">
              <ChevronLeft :size="18" />
            </button>
            <span class="flex-1 truncate font-mono text-xs" :title="path"
              >{{ dirty ? '● ' : '' }}{{ path }}</span
            >
            <Button
              variant="ghost"
              size="iconSm"
              title="重新读取"
              :disabled="busy"
              @click="open(path)"
              ><RefreshCw :size="14"
            /></Button>
            <Button size="sm" :disabled="!dirty || busy || !!conflict" @click="save"
              ><PulseDots v-if="saving" /><Save v-else :size="14" />保存</Button
            >
          </div>
          <div v-if="conflict" class="mb-2 text-xs">
            <p>磁盘上的最新内容</p>
            <pre
              class="my-1 max-h-36 overflow-auto bg-[var(--bg-subtle)] p-2 max-[960px]:whitespace-break-spaces max-[960px]:wrap-anywhere"
              >{{ conflict.text }}</pre>
            <Button size="xs" variant="outline" @click="reconcile(true)">载入磁盘版本</Button>
            <Button size="xs" variant="outline" @click="reconcile(false)"
              >保留编辑，继续合并</Button
            >
          </div>
          <textarea
            v-model="draft"
            :aria-label="path"
            spellcheck="false"
            autocorrect="off"
            autocapitalize="off"
            :wrap="isMobile ? 'soft' : 'off'"
            class="min-h-0 w-full flex-1 resize-none rounded-lg bg-[var(--bg-canvas)] p-3 font-mono text-base leading-6 outline-none focus:ring-1 focus:ring-[var(--accent-primary)] sm:text-sm"
            @input="!saving && cancel()"
            @keydown.ctrl.s.prevent="save"
            @keydown.meta.s.prevent="save"
          />
        </template>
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
