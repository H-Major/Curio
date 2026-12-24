<script setup lang="ts">
import { computed, nextTick, onActivated, onMounted, ref, shallowRef } from 'vue';
import {
  GitBranch,
  RefreshCw,
  FolderGit2,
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
import type { Project } from '@/types/api';
import { useLatestRead } from '@/composables/useLatestRead';
import { interruptedRead } from '@/lib/readRecovery';
import ContentSkeleton from '@/components/ui/ContentSkeleton.vue';
import PulseDots from '@/components/ui/PulseDots.vue';
import ActionNotice from './ActionNotice.vue';
import { files, problem, type Notice, type Repository } from '@/lib/development';

const props = defineProps<{ project: Project; dirty: boolean }>();
const emit = defineEmits<{ worktree: [path: string] }>();
const repo = shallowRef<Repository>();
const groups = computed(() => groupChanges(repo.value?.changes ?? []));
const folded = ref(new Set<GitScope>());
const treesOpen = ref(false);
const creating = ref(false);
const file = shallowRef<GitFile>();
let lastFile: HTMLElement | null = null;
function openFile(item: GitFile, event: MouseEvent) {
  lastFile = event.currentTarget as HTMLElement;
  file.value = item;
}
function back() {
  file.value = undefined;
  void nextTick(() => lastFile?.focus({ preventScroll: true }));
}
function toggle(scope: GitScope) {
  if (folded.value.has(scope)) folded.value.delete(scope);
  else folded.value.add(scope);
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
                (tree) => tree.path === destination && tree.branch === selected,
              );
        if (!confirmed) throw e;
      }
    }
    if (!result) return;
    const keepSelection =
      action === 'status' &&
      repo.value?.branch === result.branch &&
      result.branches.includes(branch.value);
    repo.value = result;
    if (!keepSelection) branch.value = result.branch;
    if (action === 'worktree' && name.value === selected && path.value === destination) {
      name.value = '';
      path.value = '';
      creating.value = false;
    }
  } catch (e) {
    error.value = problem(e);
  } finally {
    pending.value = false;
  }
}
onMounted(() => load());
onActivated(() => {
  if (repo.value && !file.value) void load();
});
</script>

<template>
  <GitDiff v-if="file" :project="project" :file="file" @back="back" />
  <section v-show="!file" class="flex h-full min-h-0 flex-col gap-2 text-sm" :aria-busy="pending">
    <div class="flex items-center gap-2">
      <GitBranch :size="17" class="shrink-0 text-[var(--text-secondary)]" />
      <select
        v-if="repo"
        v-model="branch"
        :disabled="pending"
        aria-label="本地分支"
        :title="branch || '分离的 HEAD'"
        class="h-8 min-w-0 flex-1 truncate rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] px-2 text-[13px] font-medium"
      >
        <option v-if="!repo.branch" disabled value="">
          分离的 HEAD · {{ repo.head.slice(0, 7) }}
        </option>
        <option v-if="repo.branch && !repo.branches.includes(repo.branch)" :value="repo.branch">
          {{ repo.branch }}
        </option>
        <option v-for="item in repo.branches" :key="item">{{ item }}</option>
      </select>
      <span v-else class="flex-1">Git</span>
      <Button
        v-if="repo && branch && branch !== repo.branch"
        size="sm"
        variant="outline"
        :disabled="dirty || pending"
        @click="load('switch')"
        >切换分支</Button
      >
      <Button
        size="iconSm"
        variant="ghost"
        :disabled="pending"
        title="刷新 Git 状态"
        aria-label="刷新 Git 状态"
        @click="load()"
      >
        <PulseDots v-if="pending" /><RefreshCw v-else :size="15" />
      </Button>
    </div>
    <ContentSkeleton v-if="pending && !repo" />
    <ActionNotice :notice="error" />
    <template v-if="repo">
      <div class="flex items-center gap-3 text-xs text-[var(--text-muted)]">
        <span v-if="branch !== repo.branch" class="truncate"
          >当前 {{ repo.branch || repo.head.slice(0, 7) }}</span
        >
        <span class="truncate" :title="repo.upstream">{{
          !repo.head
            ? '尚无提交'
            : repo.upstream || (repo.branch ? '未设置上游分支' : '分离的 HEAD')
        }}</span>
        <div
          v-if="repo.upstream && repo.ahead !== null && repo.behind !== null"
          class="ml-auto flex items-center gap-2 tabular-nums"
        >
          <span class="flex items-center" :title="'落后 ' + repo.behind + ' 个提交'">
            <ArrowDown :size="13" /><span class="sr-only">落后</span>{{ repo.behind }}
          </span>
          <span class="flex items-center" :title="'领先 ' + repo.ahead + ' 个提交'">
            <ArrowUp :size="13" /><span class="sr-only">领先</span>{{ repo.ahead }}
          </span>
        </div>
      </div>
      <p v-if="dirty" class="text-xs text-[var(--text-secondary)]">
        请先保存编辑器里的改动，再切换分支或目录。
      </p>
      <div
        class="min-h-0 flex-1 divide-y divide-[var(--border-default)] overflow-y-auto border-t border-[var(--border-default)]"
      >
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
            <ChevronRight :size="15" :class="{ 'rotate-90': !folded.has(group.scope) }" />
            {{ group.title }}<span class="count">{{ group.rows.length }}</span>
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
              class="flex h-[34px] w-full items-center gap-2 rounded-md px-2 text-left hover:bg-[var(--bg-subtle)]"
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
        <section>
          <button class="heading" :aria-expanded="treesOpen" @click="treesOpen = !treesOpen">
            <ChevronRight :size="15" :class="{ 'rotate-90': treesOpen }" />
            <FolderGit2 :size="16" />工作树<span class="count">{{ repo.worktrees.length }}</span>
          </button>
          <div v-if="treesOpen" class="space-y-2 pb-3">
            <article
              v-for="tree in repo.worktrees"
              :key="tree.path"
              class="space-y-1 rounded-lg border border-[var(--border-default)] bg-[var(--bg-surface)] p-2.5"
            >
              <div class="flex items-center gap-1.5">
                <GitBranch :size="14" class="shrink-0" />
                <span class="flex-1 truncate text-[13px] font-medium" :title="tree.branch">{{
                  tree.branch || tree.head.slice(0, 7) || '分离的 HEAD'
                }}</span>
                <span
                  v-if="tree.path === project.development?.path"
                  class="text-xs text-[var(--accent-primary)]"
                  >当前目录</span
                >
                <Button
                  v-else
                  size="xs"
                  variant="secondary"
                  :disabled="dirty || pending"
                  @click="emit('worktree', tree.path)"
                  >设为项目目录</Button
                >
              </div>
              <p class="font-mono text-xs break-all text-[var(--text-muted)]">{{ tree.path }}</p>
            </article>
            <Button
              variant="ghost"
              size="sm"
              :aria-expanded="creating"
              :disabled="pending || !repo.head"
              @click="creating = !creating"
            >
              <Plus :size="14" :class="{ 'rotate-45': creating }" />{{
                creating ? '收起表单' : '新建工作树'
              }}
            </Button>
            <form v-if="creating" class="space-y-2" @submit.prevent="load('worktree')">
              <input v-model="name" aria-label="新分支名" placeholder="新分支名" required />
              <input
                v-model="path"
                aria-label="新工作树绝对路径"
                placeholder="新工作树绝对路径"
                required
              />
              <p class="text-xs text-[var(--text-secondary)]">从当前提交创建，不含未提交的修改。</p>
              <Button type="submit" size="sm" :disabled="pending || !repo.head || !name || !path"
                >从 HEAD 创建工作树</Button
              >
            </form>
          </div>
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
  color: var(--accent-primary);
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
input {
  width: 100%;
  border-radius: 6px;
  padding: 6px 8px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface);
}
</style>
