<script setup lang="ts">
import { useDisplayText } from '@/lib/displayText';
const tr = useDisplayText();
import { computed, nextTick, onActivated, onMounted, ref, shallowRef, watch } from 'vue';
import {
  GitBranch,
  RefreshCw,
  Cloud,
  ChevronRight,
  Check,
  Plus,
  ArrowUp,
  ArrowDown,
} from 'lucide-vue-next';
import AttachmentTypeIcon from '@/components/attachments/AttachmentTypeIcon.vue';
import { groupChanges, type GitFile, type GitScope } from '@/engine/gitPanel';
import GitDiff from './GitDiff.vue';
import GitHistory from './GitHistory.vue';
import GitRows from './GitRows.vue';
import Button from '@/components/ui/Button.vue';
import { tabView, type SidebarTab } from '@/composables/useSidebarTabs';
import type { Project } from '@/types/api';
import { useLatestRead } from '@/composables/useLatestRead';
import { ApiError } from '@/lib/errorMessages';
import { interruptedRead } from '@/lib/readRecovery';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import ActionNotice from './ActionNotice.vue';
import { useDevelopment,directoryKey, problem, type Notice, type Repository} from '@/lib/development';
const {files} = useDevelopment();

const props = defineProps<{ project: Project; dirty: boolean; revision?: number; tab?: SidebarTab }>();
const emit = defineEmits<{
  worktree: [path: string];
  refresh: [];
  discovered: [views: Repository['worktrees']];
}>();
const repo = shallowRef<Repository>();
const groups = computed(() => groupChanges(repo.value?.changes ?? []));
const memory = props.tab && tabView(props.tab, props.project.development?.view_id);
const folded = ref(new Set<string>(memory?.folded));
const treesOpen = ref(memory?.treesOpen ?? true);
const upstreamLabel = computed(() => {
  if (!repo.value) return '';
  const { upstream, branch } = repo.value;
  const slash = upstream.indexOf('/');
  return slash > 0 && upstream.slice(slash + 1) === branch ? upstream.slice(0, slash) : upstream;
});
// 项目可以绑定到仓库子目录。只合并实际所在的工作树，不能按分支名或提交判断。
const currentTree = computed(() => {
  const path = props.project.development?.path;
  if (!path || !repo.value) return;
  const key = directoryKey(path);
  let current: Repository['worktrees'][number] | undefined;
  for (const tree of repo.value.worktrees) {
    const root = directoryKey(tree.path);
    if (root === key) return tree;
    if (key.startsWith(root + '/') && tree.path.length > (current?.path.length ?? 0))
      current = tree;
  }
  return current;
});
const otherTrees = computed(() =>
  repo.value?.worktrees.filter((tree) => tree !== currentTree.value),
);

const creating = ref(false);
const overview = ref<HTMLElement>();
const branchName = ref<HTMLInputElement>();
function toggleTrees() {
  treesOpen.value = !treesOpen.value;
  if (memory) memory.treesOpen = treesOpen.value;
  if (treesOpen.value && overview.value) overview.value.scrollTop = 0;
}
async function toggleCreate() {
  creating.value = !creating.value;
  if (!creating.value) return;
  await nextTick();
  if (overview.value) overview.value.scrollTop = 0;
  branchName.value?.focus({ preventScroll: true });
}
const file = shallowRef<GitFile>();
let lastFile: HTMLElement | null = null;
function openFile(item: GitFile, event: MouseEvent) {
  lastFile = event.currentTarget as HTMLElement;
  file.value = item;
  if (memory) { memory.path = item.path; memory.gitScope = item.scope; }
}
function back() {
  file.value = undefined;
  if (memory) memory.path = undefined;
  void nextTick(() => lastFile?.focus({ preventScroll: true }));
}
function toggle(scope: GitScope) {
  if (folded.value.has(scope)) folded.value.delete(scope);
  else folded.value.add(scope);
  if (memory) memory.folded = [...folded.value];
}
const colors: Record<string, string> = {
  '!': 'danger',
  D: 'danger',
  A: 'success',
  U: 'success',
  M: 'warning',
  T: 'warning',
};
const pending = ref(false),
  error = ref<Notice>(),
  branch = ref(''),
  name = ref(''),
  path = ref('');
const { read } = useLatestRead();
async function status(current?: Repository) {
  const result = await read((signal) =>
    files<Repository | { unchanged: true }>(
      props.project,
      'status',
      { panel: true, revision: current?.revision },
      signal,
    ),
  );
  return result && 'unchanged' in result ? current : result;
}
async function load(action: 'status' | 'switch' | 'worktree' = 'status') {
  if (pending.value) return;
  const revision = props.revision;
  pending.value = true;
  error.value = undefined;
  try {
    const selected = action === 'switch' ? branch.value : name.value;
    const destination = path.value;
    let result: Repository | undefined;
    if (action === 'status') result = await status(repo.value);
    else {
      try {
        result = await files<Repository>(props.project, action, {
          panel: true,
          branch: selected,
          ...(action === 'worktree' && { path: destination }),
        });
      } catch (e) {
        if (!interruptedRead(e)) throw e;
        result = await status();
        const confirmed =
          action === 'switch'
            ? result?.branch === selected
            : result?.worktrees.some(
                (tree) =>
                  directoryKey(tree.path) === directoryKey(destination) && tree.branch === selected,
              );
        if (!confirmed) throw e;
      }
    }
    if (!result) return;
    if (revision === props.revision && !props.project.development?.view_id)
      emit('discovered', result.worktrees);
    else if (action !== 'status') emit('refresh');
    const keepSelection =
      action === 'status' &&
      repo.value?.branch === result.branch &&
      result.branches.includes(branch.value);
    const initial = !repo.value;
    repo.value = result;
    if (initial && memory?.path) {
      file.value = groups.value.find((group) => group.scope === memory.gitScope)?.rows
        .find((item) => item.path === memory.path);
    }
    if (!keepSelection) branch.value = result.branch;
    if (action === 'worktree' && name.value === selected && path.value === destination) {
      name.value = '';
      path.value = '';
      creating.value = false;
    }
  } catch (e) {
    error.value = problem(e);
    if (e instanceof ApiError && ['PATH_UNAVAILABLE', 'DIRECTORY_CHANGED'].includes(e.code))
      emit('refresh');
  } finally {
    pending.value = false;
    if (revision !== props.revision && !file.value) void load();
  }
}
function refresh() {
  if (props.project.development?.view_id) emit('refresh');
  void load();
}
onMounted(() => load());
watch(
  () => props.revision,
  () => {
    if (!file.value) void load();
  },
);
onActivated(() => {
  // A terminal can initialize a repository after the first status read failed.
  if (!file.value) void load();
});
</script>

<template>
  <GitDiff v-if="file" :project="project" :file="file" @back="back" />
  <section
    v-show="!file"
    class="@container flex h-full min-h-0 flex-col gap-2 text-sm"
    :aria-busy="pending"
  >
    <div class="flex shrink-0 flex-wrap items-center gap-1.5">
      <template v-if="repo">
        <button
          class="mr-auto flex h-8 shrink-0 cursor-pointer items-center gap-1 font-medium transition-colors hover:text-[var(--accent-primary)]"
          :aria-expanded="treesOpen"
          @click="toggleTrees"
        >
          <ChevronRight
            :size="15"
            :stroke-width="1.75"
            class="transition-transform duration-150 ease-[var(--ease-standard)]"
            :class="{ 'rotate-90': treesOpen }"
          />
          {{ tr('工作树') }}<span class="count">{{ repo.worktrees.length }}</span>
        </button>
        <select
          v-model="branch"
          :disabled="pending"
          aria-label="本地分支"
          :title="branch || '分离的 HEAD'"
          class="curio-select h-8 min-w-0 flex-1 truncate @max-[300px]:order-last @max-[300px]:basis-full max-[500px]:order-last max-[500px]:basis-full pl-2.5 text-[13px] font-medium"
        >
          <option v-if="!repo.branch" disabled value="">
            分离的 HEAD · {{ repo.head.slice(0, 7) }}
          </option>
          <option v-if="repo.branch && !repo.branches.includes(repo.branch)" :value="repo.branch">
            {{ repo.branch }}
          </option>
          <option v-for="item in repo.branches" :key="item">{{ item }}</option>
        </select>
        <Button
          v-if="treesOpen"
          size="iconSm"
          variant="ghost"
          title="新建工作树"
          aria-label="新建工作树"
          :aria-expanded="creating"
          :disabled="pending || !repo.head"
          @click="toggleCreate"
        >
          <Plus
            :size="16"
            :stroke-width="1.75"
            class="transition-transform duration-150 ease-[var(--ease-standard)]"
            :class="{ 'rotate-45': creating }"
          />
        </Button>
      </template>
      <span v-else class="flex-1">工作树</span>
      <Button
        size="iconSm"
        variant="ghost"
        :disabled="pending"
        title="刷新 Git 状态"
        aria-label="刷新 Git 状态"
        @click="refresh"
      >
        <PulseDots v-if="pending" /><RefreshCw v-else :size="15" :stroke-width="1.75" />
      </Button>
    </div>
    <ContentSkeleton v-if="pending && !repo" />
    <ActionNotice :notice="error" />
    <template v-if="repo">
      <div v-if="branch !== repo.branch" class="flex items-center justify-between gap-2 text-xs">
        <span class="truncate" :title="repo.branch || repo.head">
          当前 {{ repo.branch || repo.head.slice(0, 7) }}
        </span>
        <Button size="xs" variant="outline" :disabled="dirty || pending" @click="load('switch')">
          切换分支
        </Button>
      </div>
      <p v-if="dirty" class="text-xs text-[var(--text-secondary)]">
        请先保存编辑器里的改动，再切换 Git 分支。
      </p>
      <div
        ref="overview"
        class="min-h-0 flex-1 divide-y divide-[var(--border-default)] overflow-y-auto"
      >
        <section v-if="treesOpen" class="space-y-2 pb-2">
          <div
            v-if="!repo.head || repo.branch"
            class="flex items-center gap-2 text-xs text-[var(--text-muted)]"
          >
            <span v-if="!repo.head">尚无提交</span>
            <span v-else-if="!repo.upstream">未设置上游分支</span>
            <span
              v-else
              class="flex min-w-0 items-center gap-1.5"
              role="img"
              :title="repo.upstream"
              :aria-label="'上游分支 ' + repo.upstream"
            >
              <Cloud :size="14" class="shrink-0" />
              <span class="truncate">{{ upstreamLabel }}</span>
            </span>
            <div
              v-if="repo.upstream && repo.ahead !== null && repo.behind !== null"
              class="flex shrink-0 items-center gap-2 tabular-nums"
            >
              <span class="flex items-center" :title="'落后 ' + repo.behind + ' 个提交'">
                <ArrowDown :size="13" /><span class="sr-only">落后</span>{{ repo.behind }}
              </span>
              <span class="flex items-center" :title="'领先 ' + repo.ahead + ' 个提交'">
                <ArrowUp :size="13" /><span class="sr-only">领先</span>{{ repo.ahead }}
              </span>
            </div>
          </div>
          <div
            v-if="
              currentTree &&
              directoryKey(currentTree.path) !== directoryKey(project.development?.path ?? '')
            "
            class="flex items-center gap-2 text-xs text-[var(--text-secondary)]"
          >
            <span class="min-w-0 flex-1 break-all">工作树根目录 {{ currentTree.path }}</span>
            <Button
              size="xs"
              variant="secondary"
              :disabled="pending"
              @click="emit('worktree', currentTree.path)"
              >查看</Button
            >
          </div>
          <form v-if="creating" class="space-y-2" @submit.prevent="load('worktree')">
            <input
              ref="branchName"
              v-model="name"
              aria-label="新分支名"
              placeholder="新分支名"
              class="curio-input h-9 w-full px-2.5 text-sm"
              required
            />
            <input
              v-model="path"
              aria-label="新工作树绝对路径"
              placeholder="新工作树绝对路径"
              class="curio-input h-9 w-full px-2.5 text-sm"
              required
            />
            <p class="text-xs text-[var(--text-secondary)]">从当前提交创建，不含未提交的修改。</p>
            <Button type="submit" size="sm" :disabled="pending || !repo.head || !name || !path"
              >从 HEAD 创建工作树</Button
            >
          </form>
          <article
            v-for="tree in otherTrees"
            :key="tree.path"
            class="flex items-center gap-2 rounded-lg bg-[var(--bg-surface)] px-2.5 py-2"
          >
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5">
                <GitBranch :size="14" class="shrink-0" />
                <span class="truncate text-[13px] font-medium" :title="tree.branch || tree.head">{{
                  tree.branch || tree.head.slice(0, 7) || '分离的 HEAD'
                }}</span>
              </div>
              <p class="mt-1 font-mono text-xs break-all text-[var(--text-muted)]">
                {{ tree.path }}
              </p>
            </div>
            <Button
              size="xs"
              variant="secondary"
              :disabled="pending || !tree.view_id"
              @click="emit('worktree', tree.path)"
              >{{ tree.view_id ? '查看' : '不可用' }}</Button
            >
          </article>
        </section>
        <p v-if="repo.truncated" class="py-2 text-xs text-[var(--status-warning)]">
          仅显示部分文件，完整状态请在终端查看。
        </p>
        <p
          v-else-if="!groups.length"
          class="flex items-center gap-2 py-5 text-[var(--text-secondary)]"
        >
          <Check :size="16" class="text-[var(--status-success)]" />工作区没有更改
        </p>
        <section v-for="group in groups" :key="group.scope">
          <button
            class="heading"
            :aria-expanded="!folded.has(group.scope)"
            @click="toggle(group.scope)"
          >
            <ChevronRight
              :size="15"
              :stroke-width="1.75"
              class="transition-transform duration-150 ease-[var(--ease-standard)]"
              :class="{ 'rotate-90': !folded.has(group.scope) }"
            />
            {{ tr(group.title) }}<span class="count">{{ group.rows.length }}</span>
          </button>
          <GitRows
            v-if="!folded.has(group.scope)"
            v-slot="{ row }"
            class="mb-2 max-h-[46dvh]"
            role="group"
            :aria-label="group.title"
            :rows="group.rows"
            :height="34"
          >
            <button
              class="flex h-[34px] w-full cursor-pointer items-center gap-2 rounded-[var(--radius-sm)] px-2 text-left transition-colors hover:bg-[var(--bg-subtle)]"
              :title="row.original ? row.original + ' → ' + row.path : row.path"
              :aria-label="row.label + ' ' + row.path"
              @click="openFile(row, $event)"
            >
              <AttachmentTypeIcon :extension="row.name.split('.').at(-1)!" />
              <span class="truncate text-[13px]">{{ row.name }}</span>
              <span class="min-w-0 flex-1 truncate text-xs text-[var(--text-muted)]" dir="rtl">
                <bdi dir="ltr">{{ row.original ? '原 ' + row.original : row.directory }}</bdi>
              </span>
              <span class="code" :class="colors[row.code]" :title="row.label">{{ row.code }}</span>
            </button>
          </GitRows>
        </section>
        <GitHistory :project="project" :head="repo.head" />
      </div>
    </template>
  </section>
</template>

<style scoped>
.heading {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 40px;
  font-weight: 500;
  cursor: pointer;
  transition: color var(--duration-fast) var(--ease-standard);
}
.heading:hover {
  color: var(--accent-primary);
}
.count {
  margin-left: auto;
  border-radius: 1rem;
  padding: 1px 8px;
  background: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.code {
  flex: none;
  font: 600 12px var(--font-mono);
  color: var(--text-secondary);
}
.danger {
  color: var(--status-danger);
}
.success {
  color: var(--status-success);
}
.warning {
  color: var(--status-warning);
}
</style>
