<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ChevronLeft, FileCode2, Save, RefreshCw } from 'lucide-vue-next';
import { files, problem, type Source } from '@/api/development';
import { ApiError } from '@/api/errors';
import type { Project } from '@/types/api';
import Button from '@/components/ui/Button.vue';
import FileTree from './FileTree.vue';

const props = defineProps<{ project: Project }>();
const emit = defineEmits<{ dirty: [dirty: boolean] }>();
const path = ref('');
const source = ref<Source>();
const draft = ref('');
const showingTree = ref(true);
const dirty = computed(() => !!source.value && draft.value !== source.value.text);
watch(dirty, (v) => emit('dirty', v), { flush: 'sync' });
const error = ref('');
const busy = ref(false);
const version = ref(0);
const conflict = ref<Source>();
async function open(name: string) {
  if (busy.value || (dirty.value && !window.confirm('放弃当前文件尚未保存的修改？'))) return;
  busy.value = true;
  error.value = '';
  try {
    const result = await files<Source>(props.project, 'read', { path: name });
    path.value = name;
    draft.value = result.text;
    source.value = result;
    conflict.value = undefined;
    showingTree.value = false;
  } catch (e) {
    error.value = problem(e);
  } finally {
    busy.value = false;
  }
}
async function save() {
  if (!dirty.value || !source.value || busy.value) return;
  busy.value = true;
  error.value = '';
  const text = draft.value;
  try {
    const result = await files<{ revision: string }>(props.project, 'save', {
      path: path.value,
      text,
      revision: source.value.revision,
    });
    source.value = { text, revision: result.revision };
    conflict.value = undefined;
  } catch (e) {
    error.value = problem(e);
    if (e instanceof ApiError && e.code === 'SOURCE_CHANGED') {
      try {
        conflict.value = await files<Source>(props.project, 'read', { path: path.value });
      } catch (failure) {
        error.value = problem(failure);
      }
    }
  } finally {
    busy.value = false;
  }
}
function reconcile(load: boolean) {
  if (!conflict.value) return;
  if (load) draft.value = conflict.value.text;
  source.value = conflict.value;
  conflict.value = undefined;
  error.value = '';
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <p v-if="error" role="alert" class="mb-2 text-xs text-[var(--status-danger)]">{{ error }}</p>
    <div class="flex min-h-0 flex-1 gap-3">
      <div
        :class="{ 'max-sm:hidden': !showingTree }"
        class="w-full shrink-0 overflow-auto sm:w-56 sm:border-r sm:border-[var(--border-default)] sm:pr-2"
      >
        <div class="mb-2 flex items-center justify-between">
          <span class="text-xs text-[var(--text-secondary)]">项目文件</span>
          <Button variant="ghost" size="iconSm" title="刷新文件树" @click="version++"
            ><RefreshCw :size="14"
          /></Button>
        </div>
        <FileTree :key="version" :project="project" path="" :current="path" @select="open" />
        <Button
          v-if="source"
          size="sm"
          variant="outline"
          class="mt-3 sm:hidden"
          @click="showingTree = false"
          >返回编辑器</Button
        >
      </div>
      <div :class="{ 'max-sm:hidden': showingTree }" class="flex min-w-0 flex-1 flex-col">
        <template v-if="source">
          <div class="mb-2 flex items-center gap-2">
            <button class="sm:hidden" aria-label="文件树" @click="showingTree = true">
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
              ><Save :size="14" />保存</Button
            >
          </div>
          <div v-if="conflict" class="mb-2 text-xs">
            <p>磁盘上的最新内容</p>
            <pre class="my-1 max-h-36 overflow-auto bg-[var(--bg-subtle)] p-2">{{
              conflict.text
            }}</pre>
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
            wrap="off"
            class="min-h-0 w-full flex-1 resize-none rounded-lg bg-[var(--bg-canvas)] p-3 font-mono text-base leading-6 outline-none focus:ring-1 focus:ring-[var(--accent-primary)] sm:text-sm"
            @keydown.ctrl.s.prevent="save"
            @keydown.meta.s.prevent="save"
          />
        </template>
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
