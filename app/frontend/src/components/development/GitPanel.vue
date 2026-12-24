<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { GitBranch, RefreshCw, FolderGit2 } from 'lucide-vue-next';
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
const repo = ref<Repository>();
const pending = ref(false),
  error = ref<Notice>(),
  branch = ref(''),
  name = ref(''),
  path = ref('');
const diff = ref<string>();
const { read } = useLatestRead();
function status() {
  return read((signal) => files<Repository>(props.project, 'status', {}, signal));
}
async function load(action: 'status' | 'diff' | 'switch' | 'worktree' = 'status') {
  if (pending.value) return;
  pending.value = true;
  error.value = undefined;
  try {
    if (action === 'diff') {
      const page = await read((signal) =>
        files<{ text: string; truncated: boolean }>(props.project, 'diff', {}, signal),
      );
      if (!page) return;
      diff.value = page.text + (page.truncated ? '\n… 已截断' : '');
      return;
    }
    const selected = action === 'switch' ? branch.value : name.value;
    const destination = path.value;
    let result: Repository | undefined;
    if (action === 'status') result = await status();
    else {
      try {
        result = await files<Repository>(props.project, action, {
          branch: selected,
          ...(action === 'worktree' && { path: destination }),
        });
      } catch (e) {
        if (!interruptedRead(e)) throw e;
        result = await status();
        const confirmed =
          action === 'switch'
            ? result?.branch === selected
            : result?.worktrees.includes(destination);
        if (!confirmed) throw e;
      }
    }
    if (!result) return;
    repo.value = result;
    branch.value = result.branch;
    diff.value = undefined;
    if (action === 'worktree' && name.value === selected && path.value === destination) {
      name.value = '';
      path.value = '';
    }
  } catch (e) {
    error.value = problem(e);
  } finally {
    pending.value = false;
  }
}
onMounted(() => load());
</script>

<template>
  <section class="h-full space-y-4 overflow-auto text-sm" :aria-busy="pending">
    <div class="flex flex-wrap items-center gap-2">
      <GitBranch :size="16" />
      <select
        v-if="repo"
        v-model="branch"
        :disabled="pending"
        aria-label="本地分支"
        class="max-w-60 flex-1 rounded-md border border-[var(--border-default)] bg-[var(--bg-surface)] p-2"
      >
        <option v-if="!repo.branch" disabled value="">分离的 HEAD</option>
        <option v-for="item in repo.branches" :key="item">{{ item }}</option>
      </select>
      <Button
        v-if="repo"
        size="sm"
        variant="outline"
        :disabled="dirty || pending || !branch || branch === repo.branch"
        @click="load('switch')"
        >切换分支</Button
      >
      <Button
        size="iconSm"
        variant="ghost"
        :disabled="pending"
        title="刷新 Git 状态"
        @click="load()"
        ><PulseDots v-if="pending" /><RefreshCw v-else :size="15"
      /></Button>
    </div>
    <ContentSkeleton v-if="pending && !repo" />
    <ActionNotice :notice="error" />
    <template v-if="repo">
      <p v-if="dirty" class="text-xs">请先保存编辑器里的改动，再切换分支或目录。</p>
      <pre class="overflow-auto rounded-lg bg-[var(--bg-canvas)] p-3 text-xs leading-relaxed">{{
        repo.status
      }}</pre>
      <div>
        <Button
          size="sm"
          variant="secondary"
          @click="diff === undefined ? load('diff') : (diff = undefined)"
          >{{ diff === undefined ? '查看工作区差异' : '收起差异' }}</Button
        >
        <pre
          v-if="diff !== undefined"
          class="mt-2 overflow-auto rounded-lg bg-[var(--bg-canvas)] p-3 text-xs leading-relaxed"
        ><template v-if="!diff">已跟踪文件无修改</template><span v-for="(line,index) of diff.split('\n')" :key="index" class="block min-h-4" :class="line.startsWith('+')?'text-emerald-600':line.startsWith('-')?'text-[var(--status-danger)]':''">{{line}}</span></pre>
      </div>
      <h3 class="flex items-center gap-2 font-medium"><FolderGit2 :size="17" />工作树</h3>
      <div class="space-y-2">
        <div
          v-for="worktree in repo.worktrees"
          :key="worktree"
          class="flex flex-wrap items-center justify-between gap-1"
        >
          <code class="break-all text-xs">{{ worktree }}</code>
          <span
            v-if="worktree === project.development?.path"
            class="text-xs text-[var(--text-muted)]"
            >当前目录</span
          >
          <Button
            v-else
            size="xs"
            variant="outline"
            :disabled="dirty || pending"
            @click="emit('worktree', worktree)"
            >设为项目目录</Button
          >
        </div>
      </div>
      <form class="flex flex-wrap gap-2 text-base sm:text-sm" @submit.prevent="load('worktree')">
        <input
          v-model="name"
          aria-label="新分支名"
          placeholder="新分支名"
          class="min-w-0 flex-1 basis-36 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1.5"
          required
        />
        <input
          v-model="path"
          aria-label="新工作树绝对路径"
          placeholder="新工作树绝对路径"
          class="min-w-0 flex-1 basis-56 rounded-md border border-[var(--border-default)] bg-transparent px-2 py-1.5"
          required
        />
        <Button type="submit" size="sm" :disabled="pending || !name || !path"
          >从 HEAD 创建工作树</Button
        >
      </form>
      <p class="text-xs text-[var(--text-secondary)]">
        新工作树不含未提交的修改。可另建项目绑定它，与当前项目并行开发。
      </p>
    </template>
  </section>
</template>
